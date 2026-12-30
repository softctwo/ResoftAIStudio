"""Read-only snapshot controls and exact-value checks for reporting chain tests."""

from __future__ import annotations

from collections import defaultdict
from contextlib import closing
from decimal import Decimal
import hashlib
from pathlib import Path
import re
import sqlite3
import tempfile

from . import (
    dbx_connector as cx,
    mart_history,
    mart_plan,
    mart_query,
    quality_core,
    mart_books,
)

STAGES = {
    "source": "源系统质量",
    "mart": "集市质量",
    "etl": "源到集市",
    "report": "报表质量",
    "metric": "指标复算",
    "wire": "报文质量",
    "detail": "集市到报文",
    "pastReport": "历史报表核对",
    "pastWire": "历史报文核对",
}
PAST = {"report": "pastReport", "wire": "pastWire"}
ADVICE = {
    "source": "核对源系统业务登记和接口快照，再查同步、补录与日切时间。",
    "mart": "核对集市字段定义、码表、必填条件及 ETL 覆盖范围。",
    "etl": "先核对同批源快照、业务键和单位，再查 Mapping 分支、过滤与关联。涉及手工台账时核实补录范围。",
    "report": "核对报表指标字典、币种、金额精度和已发布的填报规则。",
    "metric": "核对报表取数脚本、指标筛选条件、单位和报送前调整记录。",
    "wire": "核对采集规范的字段类型、码值、必填、唯一性和文件生成规则。",
    "detail": "核对报文生成时的过滤、代码转换、舍入与发布前补录。",
    "pastReport": "调取历史报表签批件、调整底稿和当期口径，核实历史错报、口径变更或当前加工差错。",
    "pastWire": "调取历史报文与回执，核对漏报、重复、手工调整或台账未入系统的证据。",
}
MAX_FINDINGS = 50000
MAX_EVIDENCE = 14_000_000
MAX_TRACE = 18_000_000


def text(v):
    if v is None:
        return "NULL"
    return mart_query.money(v) if isinstance(v, Decimal) else str(v)


def key_label(key):
    return " / ".join(text(k) if k != "" else "（空）" for k in key)


def identity(row):
    return tuple(row[k] for k in ("org", "key", "second", "currency") if k in row)


def key_ok(key):
    return all(v and v.strip() == v for v in key)


class Audit:
    def __init__(self, cfg):
        self.cfg = cfg
        self.stages = {
            k: dict(id=k, title=v, rows=0, checked=0, skipped=0, issues=0, blockers=0)
            for k, v in STAGES.items()
        }
        self.inputs = []
        self.issues = []
        self.counts = []
        self.metrics = []
        self.traces = {}
        self.events = []
        self.size = 0
        self.packs = 0
        self.overflow = False
        self.extra = 0
        self.omitted_traces = 0
        self.labels = mart_plan.TITLES | {
            f"x{i + 1}": s for i, s in enumerate(cfg["options"]["extra"])
        }

    def record(self, stage, rows, checked, skipped=0):
        obj = self.stages[stage]
        obj["rows"] += rows
        obj["checked"] += checked
        obj["skipped"] += skipped

    def issue(
        self,
        stage,
        check,
        key,
        field,
        reason,
        expected="",
        actual="",
        *,
        ref="",
        level="阻断",
        delta="",
        advice="",
    ):
        item = dict(
            stage=stage,
            check=check,
            level=level,
            key=key_label(key),
            group=track_id(stage, key)
            if key and key_ok(key)
            else cx.digest([stage, check, list(key), field]),
            field=field,
            reason=reason,
            expected=text(expected),
            actual=text(actual),
            delta=text(delta),
            ref=ref,
            advice=advice or ADVICE[stage],
        )
        # Preserve component boundaries and nulls for re-tests, even if display labels collide.
        item["signature"] = cx.digest([stage, check, list(key), field])
        added = sum(len(v) for v in item.values())
        self.stages[stage]["issues"] += 1
        self.stages[stage]["blockers"] += int(level == "阻断")
        if (
            self.overflow
            or len(self.issues) >= MAX_FINDINGS
            or self.size + added > MAX_EVIDENCE
        ):
            self.overflow = True
            self.extra += 1
            return
        self.size += added
        self.issues.append(item)
        bucket = self.traces.setdefault(
            item["group"], dict(key=item["key"], stages=[], hits=0, rows=[])
        )
        bucket["hits"] += 1
        if stage not in bucket["stages"]:
            bucket["stages"].append(stage)

    def finish(self):
        stages = [
            s
            for s in self.stages.values()
            if s["rows"] or s["issues"] or s["checked"] or s["skipped"]
        ]
        for s in stages:
            s["state"] = (
                "阻断"
                if s["blockers"]
                else "待复核"
                if s["issues"] or s["skipped"] or not s["checked"]
                else "未检出"
            )
        cfg = self.cfg
        if not any(v["layer"] == "source" for v in cfg["bindings"]):
            self.events.append("未连接源系统，无法独立核验 ETL。")
        if cfg["mode"] == "first":
            self.events.append("新系统首次报送，未读取历史材料，未执行历史比对。")
        if cfg["mode"] == "mart":
            self.events.append("本次仅检查集市及选定上游，未验证报表和报文输出。")
        if not self.packs:
            self.events.append("未引用已发布制度规则，结论仅覆盖内置与本次自定义检查。")
        self.events.append(
            "跨连接按同批快照取数并复读核对，不能替代数据库间的一致性事务。"
        )
        overflow = None
        if self.overflow:
            orgs = list(self.cfg["scope"]["orgs"])
            splits = [[org] for org in orgs] if len(orgs) > 1 else []
            overflow = dict(
                saved=len(self.issues),
                extra=self.extra,
                traces=self.omitted_traces,
                limit=MAX_FINDINGS,
                orgs=orgs,
                splits=splits,
            )
            self.events.append(
                f"异常证据超过上限，已保存 {len(self.issues)} 项抽样和各阶段计数，另有 {self.extra} 项未写入明细。本轮不能作为完整联测结论。"
            )
            if self.omitted_traces:
                self.events.append(f"另有 {self.omitted_traces} 条沿途取值未写入抽样底稿。")
            if splits:
                self.events.append("请按机构拆分后续跑：" + "、".join(orgs) + "。")
            else:
                self.events.append("当前仅一家机构，请缩小规则或批次后重跑。")
        return dict(
            stages=stages,
            inputs=self.inputs,
            counts=self.counts,
            metrics=self.metrics,
            events=self.events,
            issues=self.issues,
            traces=self.traces,
            blockers=sum(s["blockers"] for s in stages),
            books=self.packs,
            fingerprint=cx.digest(self.inputs),
            overflow=overflow,
        )


def snapshot(rows):
    # Order-independent, duplicate-sensitive receipt for a set of database rows.
    signatures = sorted(bytes.fromhex(cx.digest(r)) for r in rows)
    return hashlib.sha256(b"".join(signatures)).hexdigest()


def _rules(audit, spec, rows, normalized):
    stage = spec["layer"]
    for i, group in enumerate(spec["checks"]):
        binding = group.get("columnMap", {})
        headers = list(binding) if binding else spec["columns"]
        if group["book"] and group["book"]["manual"]:
            audit.events.append(
                f"{spec['label']} · {group['title']} 另有 {len(group['book']['manual'])} 项需人工核实，未计入自动检查。"
            )
        plan = group["plan"]
        audit.packs += int(bool(group["book"]))
        with tempfile.TemporaryDirectory(prefix="rp-mart-") as tmp:
            path = Path(tmp) / "rules.db"
            records = (
                (
                    n,
                    [
                        obj[c] if obj[c] is not None else ""
                        for c in (binding.values() if binding else headers)
                    ],
                )
                for n, obj in enumerate(rows, 1)
            )
            result = quality_core.execute(
                path,
                headers,
                records,
                plan,
                lambda *_: None,
                day=audit.cfg["scope"]["day"],
            )
            audit.record(stage, 0, result["evaluated"], result["unchecked"])
            rules = {r["id"]: r for r in plan["rules"]}
            prefix = f"{spec['id']}.{i}."
            for stats in result["counts"]:
                rule = rules[stats["id"]]
                code = prefix + stats["id"]
                audit.counts.append(
                    dict(
                        **stats,
                        stage=stage,
                        view=spec["label"],
                        group=group["title"],
                        code=code,
                        field=binding.get(rule["field"], rule["field"]),
                        logical=rule["field"],
                        citation=mart_books.trace(group["book"], rule["id"]),
                        message=rule["message"],
                        level=rule["level"],
                        check=rule["check"],
                        arg=rule["arg"],
                    )
                )
                if not stats["checked"]:
                    audit.issue(
                        stage,
                        code,
                        (),
                        binding.get(rule["field"], rule["field"]),
                        "本次范围未触发，需确认适用性",
                        level="提示",
                        ref=spec["label"],
                    )
            with closing(sqlite3.connect(path)) as db:
                for rid, line, actual, reason in db.execute(
                    "SELECT rule,line,actual,reason FROM hits ORDER BY line,rule"
                ):
                    rule = rules[rid]
                    row = normalized[line - 1]
                    audit.issue(
                        stage,
                        prefix + rid,
                        identity(row),
                        binding.get(rule["field"], rule["field"]),
                        reason,
                        rule["message"] or rule["check"],
                        actual,
                        ref=row["ref"],
                        level=rule["level"],
                    )


def _normalize(audit, spec, raw, ref, stage):
    cfg = audit.cfg
    opts = cfg["options"]
    past = stage in PAST.values()
    cols = spec.get("scope", {}) | spec["fields"]
    row = {k: raw[c] for k, c in cols.items()}
    row["ref"] = ref
    row["source"] = spec.get("id", stage)
    key = identity(row)
    if sum(len(s or "") for s in key) > 768:
        raise ValueError("组合业务键过长，请核实键列")
    if past:
        day = row["day"] or ""
        if (
            day not in (cfg["scope"]["day"], cfg["scope"]["day"].replace("-", ""))
            or row["org"] not in cfg["scope"]["orgs"]
        ):
            raise ValueError(
                f"{ref} · 历史记录不属于所选报告日和机构，请拆分同范围材料"
            )
    for k in ("org", "key", "second", "currency"):
        if k in row and (not row[k] or row[k].strip() != row[k]):
            audit.issue(
                stage,
                "KEY." + k,
                key,
                cols[k],
                "业务键有空值或首尾空白，禁止自动对齐",
                "原始非空键",
                row[k],
                ref=ref,
            )
    if row["key"] and stage in ("wire", "pastWire"):
        if len(row["key"].encode(opts["encoding"])) > opts["keyBytes"]:
            audit.issue(
                stage,
                "KEY.BYTES",
                key,
                cols["key"],
                "业务键超出采集字节数",
                f"{opts['encoding']} ≤ {opts['keyBytes']} 字节",
                row["key"],
                ref=ref,
            )
    count = stage in ("report", "pastReport") and any(
        m["code"] == row["key"] and m["method"] == "count" for m in cfg["metrics"]
    )
    value = row["value"]
    try:
        number = mart_query.amount(value)
        if count and not re.fullmatch(r"[0-9]+", value):
            raise ValueError()
        if len(value.partition(".")[2]) > mart_plan.SCALES[spec["unit"]]:
            raise ValueError()
        row["value"] = number if count else number * Decimal(cx.UNITS[spec["unit"]])
        if not opts["allowNegative"] and number < 0:
            audit.issue(
                stage,
                "VALUE.NEG",
                key,
                cols["value"],
                "本次口径不允许负数",
                "≥ 0",
                value,
                ref=ref,
            )
    except ValueError:
        audit.issue(
            stage,
            "VALUE.INVALID",
            key,
            cols["value"],
            "数值无法按配置精度无损换算",
            "非负整数笔数" if count else "有效十进制数",
            value,
            ref=ref,
        )
        row["value"] = None
    return row


def load(audit, service, profile, progress):
    layers = defaultdict(list)
    bounds = audit.cfg["scope"]
    for spec in audit.cfg["bindings"]:
        progress("读取并检查 · " + spec["label"])
        view = cx.find(profile, spec["id"])
        rows = cx.read(profile, view, bounds)
        stage = spec["layer"]
        # Numbering is stable only inside the current snapshot.
        rows.sort(key=cx.digest)
        audit.inputs.append(
            dict(
                id=spec["id"],
                label=spec["label"],
                layer=stage,
                rows=len(rows),
                digest=snapshot(rows),
            )
        )
        audit.record(stage, len(rows), 0)
        if not rows:
            audit.issue(
                stage,
                "SCOPE.EMPTY",
                (),
                spec["label"],
                "指定批次无记录，无法验证数据质量",
                ref=spec["label"],
            )
            continue
        normalized = [
            _normalize(audit, spec, r, f"{spec['label']} · 快照 {i}", stage)
            for i, r in enumerate(rows, 1)
        ]
        if stage != "source":
            _org_coverage(audit, stage, normalized, spec["label"])
        _rules(audit, spec, rows, normalized)
        layers[stage].extend(normalized)
    for layer, binding in audit.cfg["history"].items():
        progress("核实并导入 · 历史" + cx.LAYERS[layer])
        stage = PAST[layer]
        rows = mart_history.read(service, profile, bounds, layer, binding)
        audit.inputs.append(
            dict(
                id=stage,
                label=binding["name"],
                layer=stage,
                rows=len(rows),
                digest=binding["sha"],
            )
        )
        for line, cells in rows:
            data = dict(zip(binding["headers"], cells, strict=True))
            layers[stage].append(
                _normalize(audit, binding, data, f"{binding['name']} · {line}", stage)
            )
        _org_coverage(audit, stage, layers[stage], binding["name"])
    return layers


def _org_coverage(audit, stage, rows, name):
    for org in sorted(set(audit.cfg["scope"]["orgs"]) - {r["org"] for r in rows}):
        audit.issue(
            stage,
            "SCOPE.ORG",
            (org,),
            name,
            "该机构无记录，需确认报送范围或零申报",
            ref=name,
        )


def verify(audit, profile, progress):
    checks = [i for i in audit.inputs if i["layer"] in cx.LAYERS]
    for item in reversed(checks):
        progress("复读批次指纹 · " + item["label"])
        v = cx.find(profile, item["id"])
        if snapshot(cx.read(profile, v, audit.cfg["scope"])) != item["digest"]:
            raise ValueError(
                "联测期间数据库记录已变化，已放弃本轮结果，请使用冻结批次重跑"
            )
    if (
        cx.digest(cx.inspect(profile, [cx.find(profile, i["id"]) for i in checks]))
        != audit.cfg["schemaDigest"]
    ):
        raise ValueError("联测期间数据库结构已变化，请重新核对列")


def track_id(stage, key):
    kind = "indicator" if stage in ("metric", "report", "pastReport") else "detail"
    return cx.digest([kind, list(key)])


def trace(audit, layers):
    """Keep only aligned evidence for affected business keys, never entire input snapshots."""
    priority = (
        "source",
        "etl",
        "mart",
        "metric",
        "report",
        "detail",
        "wire",
        "pastReport",
        "pastWire",
    )
    for group in audit.traces.values():
        earliest = next(k for k in priority if k in group["stages"])
        group.update(first=earliest, advice=ADVICE[earliest], additional=0)
        if earliest in PAST.values():
            group["advice"] = (
                "当前已检环节未在这个键检出同类问题，仍须业务复核。" + group["advice"]
            )
    for layer in ("source", "mart", "wire", "pastWire", "report", "pastReport"):
        for row in layers[layer]:
            key = identity(row)
            group = audit.traces.get(track_id(layer, key))
            if group is None or not key_ok(key):
                continue
            if len(group["rows"]) >= 16:
                group["additional"] += 1
                continue
            values = {
                audit.labels[k]: text(v)
                for k, v in row.items()
                if k
                not in (
                    "org",
                    "key",
                    "currency",
                    "second",
                    "ref",
                    "source",
                    "batch",
                    "day",
                    "value",
                )
            }
            added = sum(len(v) for v in values.values())
            if audit.size + added > MAX_TRACE:
                audit.overflow = True
                audit.omitted_traces += 1
                group["additional"] += 1
                continue
            audit.size += added
            group["rows"].append(
                dict(
                    layer=layer, ref=row["ref"], value=text(row["value"]), fields=values
                )
            )
    for m in audit.metrics:
        group = audit.traces.get(
            track_id("metric", (m["org"], m["code"], m["currency"]))
        )
        if group:
            group["rows"].insert(
                0,
                dict(
                    layer="metric",
                    ref=f"集市复算 · {m['rows']} 笔",
                    value=m["expected"],
                    fields={"指标": m["name"]},
                ),
            )

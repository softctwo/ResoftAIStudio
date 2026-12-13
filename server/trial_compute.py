"""Run immutable business examples with the actual ETL compiler and SQLite validator."""

from __future__ import annotations
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from decimal import Decimal
import json
from pathlib import Path
import re
import sqlite3
import tempfile
from . import etl_design, etl_runtime, meta_lineage, trial_sheet as sheet


def design_for(db, project, book, impact, day):
    if not impact["summary"]["ready"]:
        raise ValueError("请先确认访谈缺口，预检通过后再用独立样例验算")
    workbook = etl_design.Workbook(book, impact["version"], etl_design.date_text(day))
    meta_lineage.attach(db, project, workbook)
    return workbook.scene(impact["scene"]).require()


def same(field, expected, actual):
    """A key identifies a record. Never strip zeroes or normalize blanks on a key."""
    if expected is None or actual is None:
        return expected is actual
    if not field.key and field.target_type.family in ("int", "decimal"):
        if not all(re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", v) for v in (expected, actual)):
            return False
        return Decimal(expected) == Decimal(actual)
    return expected == actual


def lineage(field, source, decision):
    cols = []
    for name, key in ((field.origin, field.source), (field.related, field.fallback)):
        if name and key:
            i = next(i for i, s in enumerate(source) if s["key"] == name.casefold())
            j = next(j for j, v in enumerate(source[i]["fields"]) if v.casefold() == key.casefold())
            cols.append([i, j])
    return dict(
        field=field.target,
        refs=decision["refs"],
        note=decision["note"],
        rule=decision["after"][3],
        address=field.row,
        source=cols,
        kind=field.target_type.family,
        key=field.key,
    )


def execute(root, design, data):
    bindings = []
    lookup = {}
    for i, (s, rows) in enumerate(zip(design.sources, data["inputs"], strict=True)):
        ids = sheet.CASES if not i else sheet.LOOKUP
        bindings.append(dict(name=s["table"], columns={v: v for v in s["fields"]}))
        lookup[s["table"]] = (s["fields"], [(ids.index(row["id"]) + 1, row["values"]) for row in rows])

    @contextmanager
    def read(binding):
        yield lookup[binding["name"]]

    with tempfile.TemporaryDirectory(dir=root, prefix=".trial-") as folder:
        proof = Path(folder) / "evidence.db"
        summary = etl_runtime.run(
            read, design, bindings, proof, Path(folder) / "projected.csv", lambda *_: None
        )
        rows = {}
        faults = defaultdict(list)
        global_errors = []
        with closing(sqlite3.connect(proof)) as db:
            for line, refs, payload, applied in db.execute(
                "SELECT line,refs,payload,applied FROM records ORDER BY n"
            ):
                found = json.loads(refs)
                rows[line] = dict(
                    values=json.loads(payload),
                    joins=[sheet.LOOKUP[v - 1] if v else "" for v in found[1:]],
                    fallback=[int(a.split(":")[0]) for a in (applied or "").split(",") if a],
                )
            for (
                n,
                origin,
                line,
                field,
                reason,
                base,
            ) in db.execute("""SELECT i.n,i.origin,i.line,i.field,i.reason,r.line
                 FROM issues i LEFT JOIN records r ON r.n=i.n ORDER BY i.rowid"""):
                if n:
                    faults[base].append(dict(field=field, reason=reason))
                else:
                    group = next((i for i, s in enumerate(design.sources) if s["table"] == origin), 0)
                    pos = (sheet.LOOKUP if group else sheet.CASES)[line - 1] if line else ""
                    global_errors.append(dict(table=origin, field=field, id=pos, reason=reason))
    return rows, faults, global_errors, summary


def evaluate(root, design, impact, data):
    fields = design.plan.fields
    links = {d["field"]: d for d in impact["decisions"]}
    lines = [lineage(f, design.sources, links[f.target]) for f in fields]
    results, faults, errors, summary = execute(root, design, data)
    blocked = any(e["id"] for e in errors)
    items = []
    checked = diffs = 0
    covered = Counter()
    for scenario in data["cases"]:
        line = sheet.CASES.index(scenario["id"]) + 1
        row = results.get(line)
        problems = faults.get(line, [])
        expect = scenario["expect"]
        actual = "未执行" if blocked else "排除" if not row else "拦截" if problems else "纳入"
        issue = ""
        wrong = []
        if actual == "未执行":
            issue = "来源关联键未通过，未进行投影"
        elif expect != actual:
            issue = f"应{expect}，实为{actual}"
        elif expect == "拦截":
            if problems != [dict(field=scenario["field"], reason=scenario["reason"])]:
                issue = "拦截字段、原因或异常数量与预期不符"
        if expect == "纳入" and row:
            for i, (f, predicted, value) in enumerate(
                zip(fields, scenario["values"], row["values"], strict=True)
            ):
                checked += 1
                if not same(f, predicted, value):
                    wrong.append(i)
                    diffs += 1
                elif predicted is not None and predicted != "":
                    covered[i] += 1
            if wrong and not issue:
                issue = f"{len(wrong)} 个字段取值不符"
        items.append(
            dict(
                id=scenario["id"],
                actual=actual,
                issue=issue,
                wrong=wrong,
                issues=problems,
                **(row or dict(values=[], joins=[], fallback=[])),
            )
        )
    mismatch = sum(bool(v["issue"]) for v in items)
    counts = Counter(c["expect"] for c in data["cases"])
    gaps = []
    if design.where and not counts["排除"]:
        gaps.append("存在筛选条件，请至少提供一条应排除的反例。")
    status = "未通过" if mismatch or errors else "待补例" if gaps else "通过"
    stats = dict(
        status=status,
        total=len(items),
        failed=mismatch,
        passed=len(items) - mismatch,
        checked=checked,
        changed=diffs,
        fields=len(lines),
        covered=len(covered),
        included=counts["纳入"],
        excluded=counts["排除"],
        rejected=counts["拦截"],
        projected=summary["rows"],
        issues=summary["issues"],
    )
    advice = guide(design, data, stats, summary, errors, items, covered)
    return dict(
        stats=stats,
        items=items,
        problems=errors,
        gaps=gaps,
        guide=advice,
        links=lines,
        sql=design.sql,
        sources=summary["sources"],
        substitutions=summary["substitutions"],
        filter=design.info["filter"],
    )


def guide(design, data, stats, summary, errors, items, covered):
    """Prioritise missing evidence and observed mismatches, without inventing expected outputs."""
    found = []

    def add(kind, title, text, keys=()):
        found.append(dict(kind=kind, title=title, text=text, keys=list(keys)[:30]))

    if any(e["id"] for e in errors):
        add(
            "来源",
            "检查关联键和筛选范围",
            "先处理无法执行的输入。关联表按完整键唯一，不能通过删掉重复行来掩盖一对多关系。",
        )
    if any(not e["id"] for e in errors):
        add("范围", "没有记录通过筛选", "请核实样例日期、主表业务类别和排除条件是否误伤全部数据。")
    differing = Counter(i for x in items for i in x["wrong"])
    for i, n in differing.most_common(8):
        f = design.plan.fields[i]
        action = {
            "CENTS": "用 1 分、0 和正负边界复算，核实报表单位和分转元是否重复。",
            "DICT": "对照码表版本，补充未识别代码及空值的处置样例。",
            "COALESCE": "分别验证主值有效、主值缺失与关联未命中的取值优先级。",
            "UPPER": "复核大写要求及字符范围，避免修改业务标识。",
            "TRIM": "用可见空格核对原始值，区分普通空格和其他空白。",
            "DATE8": "复核原始日期格式、非法日和月末边界。",
        }.get(f.op, "请回查原话、来源、单位和业务复算底稿，确认后再调整取数。")
        add(
            "字段",
            f"{f.target} · {n} 条差异",
            action,
            [items[j]["id"] for j in range(len(items)) if i in items[j]["wrong"]],
        )
    missing = [v["id"] for v, c in zip(items, data["cases"]) if v["actual"] != c["expect"]]
    if missing:
        add(
            "范围",
            "复核纳入、排除与异常策略",
            "从主表输入核对时点、业务类别和过滤条件。意外拦截时先查字段校验原因。",
            missing,
        )
    if design.where and not stats["excluded"]:
        add("反例", "补充范围外样例", "根据业务确认的排除条件独立提供反例，避免只校验应报记录。")
    if (
        design.where
        and ":date" in design.info["filter"].lower()
        and not any(c["focus"] == "跨期" and c["expect"] == "排除" for c in data["cases"])
    ):
        add("时点", "增加跨期对照", "保留同一笔业务，仅将时点移到报告日前后，向业务人员确认是否应报。")
    if stats["covered"] < stats["fields"]:
        blank = [f.target for i, f in enumerate(design.plan.fields) if not covered[i]]
        add(
            "取值",
            f"{len(blank)} 个字段缺少一致的非空样例",
            "先核实业务允许的空值范围，再补一个有值的有效样本。",
            blank,
        )
    if not stats["rejected"]:
        add("异常", "缺少应拦截样例", "可核实主键缺失或必填值缺失的预期处理方式，再回填具体字段和原因。")
    for src in summary["sources"][1:]:
        if not src["matched"] or not (src["missingKey"] or src["noMatch"]):
            add(
                "关联",
                src["table"] + " · 关联路径未覆盖齐全",
                "请同时核实键命中与未命中，关注同名字段、跨机构重号和缺失关联。",
            )
    unused = [
        u["target"]
        for u in summary["substitutions"]
        if not sum(u[k] for k in ("unmatched", "unknown", "empty"))
    ]
    if unused:
        add(
            "备用",
            "备用或默认取值尚未触发",
            "可请业务方分别提供缺值、码表无对应值或关联未命中的预期。",
            unused,
        )
    return found

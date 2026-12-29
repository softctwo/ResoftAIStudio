"""Bind a reporting population to a rule edition or test series.

The standard input reader and the execution engine share these exact decisions.
Out-of-scope rows never reach uniqueness checks. Missing or malformed fields cannot
be treated as routine exclusions. Only line references and reason masks are retained.
"""

from __future__ import annotations

from collections import Counter
import datetime as dt
from functools import lru_cache
from hashlib import sha256
from . import materials, quality_wire, quality_roster as roster
from .etl_runtime import dump

LIMIT = 5000
MODES = {"strict": "整份核对", "select": "按范围取数"}
FORMATS = {"date": "YYYY-MM-DD", "date8": "YYYYMMDD"}


def date(value, style):
    if not isinstance(value, str):
        return ""
    s = (
        value
        if style == "date"
        else value[:4] + "-" + value[4:6] + "-" + value[6:]
        if len(value) == 8
        else ""
    )
    try:
        if len(s) == 10 and dt.date.fromisoformat(s).isoformat() == s:
            return s
    except ValueError:
        pass
    return ""


def normalize(raw, headers):
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) - {"mode", "field", "format", "asOf", "groups", "roster"}:
        raise ValueError("请核实数据范围配置")
    mode = raw.get("mode")
    field = raw.get("field", "")
    fmt = raw.get("format", "date8")
    day = raw.get("asOf", "")
    groups = raw.get("groups", [])
    if mode not in ("strict", "select") or fmt not in ("date", "date8"):
        raise ValueError("请选择范围核对方式和日期格式")
    if not isinstance(day, str) or day and (not field or not date(day, "date")):
        raise ValueError("请核实报告日和日期列")
    if not isinstance(field, str) or field and field not in headers:
        raise ValueError("材料缺少指定的报告日字段")
    if "roster" in raw:
        if groups != []:
            raise ValueError("应报组合已包含范围代码，请选择逐列覆盖或按组合核对")
        spec = roster.normalize(raw["roster"], headers, field, day)
        return dict(mode=mode, field=field, format=fmt, asOf=day, groups=[], roster=spec)
    if not isinstance(groups, list) or len(groups) > 3 or (not groups and not field):
        raise ValueError("请指定报告日字段或范围代码，代码字段最多三个")
    clean = []
    fields = {field}
    for g in groups:
        if not isinstance(g, dict) or set(g) - {"field", "codes", "requireAll"}:
            raise ValueError("范围代码配置无效")
        k = g.get("field")
        values = g.get("codes")
        full = g.get("requireAll", True)
        if not isinstance(k, str) or k not in headers or k in fields:
            raise ValueError("范围字段不存在或重复，请核实材料表头")
        fields.add(k)
        if type(full) is not bool or not isinstance(values, list) or not 1 <= len(values) <= LIMIT:
            raise ValueError(f"{k} 需要 1 至 {LIMIT} 个范围代码并明确覆盖要求")
        if any(not roster.valid_code(x) for x in values):
            raise ValueError(f"{k} 代码限 64 字纯文本，不可含首尾空格，数字代码请保留前导零")
        if len(set(values)) != len(values):
            raise ValueError(f"{k} 代码重复，请去重")
        clean.append(dict(field=k, codes=values, requireAll=full))
    return dict(mode=mode, field=field, format=fmt, asOf=day, groups=clean)


def effective(rule, day):
    if not rule["field"]:
        return ""
    fixed = rule["asOf"]
    if day and fixed:
        raise ValueError("发文规则使用启动时的报告日，不能另选固定日期")
    if not date(fixed or day, "date"):
        raise ValueError("请指定核对的报告日")
    return fixed or day


def describe(rule, day=""):
    lines = [("材料范围", MODES[rule["mode"]])]
    if rule["field"]:
        lines.append(
            (
                "报告日字段",
                f"{rule['field']} · {FORMATS[rule['format']]} · {rule['asOf'] or day or '随执行报告日'}",
            )
        )
    for g in rule["groups"]:
        policy = "须逐码覆盖" if g["requireAll"] else "允许缺码"
        for i in range(0, len(g["codes"]), 24):
            lines.append((f"{g['field']} · {policy}", "、".join(g["codes"][i : i + 24])))
    if rule.get("roster"):
        lines.extend(roster.describe(rule["roster"]))
    return lines


def reasons(rule):
    return [rule["field"] + " 与报告日不同", *[g["field"] + " 不在范围内" for g in rule["groups"]]]


def decode(rule, mask):
    parts = [v for i, v in enumerate(reasons(rule)) if mask & (1 << i)]
    if mask & roster.OUTSIDE:
        parts.append("不在应报组合清单")
    return "、".join(parts)


class Population:
    def __init__(self, headers, rule, day=""):
        self.rule = rule
        self.expected = effective(rule, day)
        self.when = headers.index(rule["field"]) if self.expected else None
        self.parse = lru_cache(maxsize=128)(lambda v: date(v, rule["format"]))
        self.groups = [(headers.index(g["field"]), set(g["codes"]), Counter()) for g in rule["groups"]]
        self.roster = roster.Roster(headers, rule["roster"]) if rule.get("roster") else None
        self.total = self.included = self.outside = self.invalid = 0
        self.examples = {"outside": [], "invalid": []}
        self.conditions = Counter()
        self.last_error = ""
        self.pending = []

    def stash(self, conn):
        if self.pending:
            conn.executemany("INSERT OR IGNORE INTO excluded VALUES(?,?)", self.pending)
            self.pending.clear()

    def check(self, line, cells):
        self.total += 1
        mask = 0
        error = ""
        if self.when is not None:
            actual = self.parse(cells[self.when])
            if not actual:
                error = self.rule["field"] + " 为空或日期格式无效"
            elif actual != self.expected:
                mask = 1
        for n, (idx, valid, _) in enumerate(self.groups, 1):
            value = cells[idx]
            if not roster.valid_code(value):
                if not error:
                    error = self.rule["groups"][n - 1]["field"] + " 为空、过长或含首尾空格等异常字符"
            elif value not in valid:
                mask |= 1 << n
        if self.roster and not error:
            outside, error = self.roster.check(cells, mask == 0)
            mask |= outside
        if error:
            self.last_error = error
            self.invalid += 1
            if len(self.examples["invalid"]) < 12:
                self.examples["invalid"].append(dict(line=line, reason=error))
            return -1
        if mask:
            self.outside += 1
            self.conditions[mask] += 1
            if len(self.examples["outside"]) < 12:
                self.examples["outside"].append(dict(line=line, reason=decode(self.rule, mask)))
            return mask
        self.included += 1
        for idx, _, counts in self.groups:
            counts[cells[idx]] += 1
        return 0

    def summary(self):
        blocks = []
        if not self.included:
            blocks.append("没有可纳入本次检查的记录")
        if self.invalid:
            blocks.append(f"{self.invalid} 行日期或代码无法判定，请先修正源材料")
        if self.rule["mode"] == "strict" and self.outside:
            blocks.append(f"要求整份材料一致，发现 {self.outside} 行不在指定范围")
        groups = []
        for g, (_, _, counts) in zip(self.rule["groups"], self.groups, strict=True):
            missing = [code for code in g["codes"] if not counts[code]]
            if g["requireAll"] and missing:
                blocks.append(f"{g['field']} 有 {len(missing)} 个必需代码在参检记录中未出现")
            groups.append(
                dict(
                    field=g["field"],
                    missing=missing,
                    requireAll=g["requireAll"],
                    counts=[dict(code=code, rows=counts[code]) for code in g["codes"]],
                )
            )
        roster_stats = self.roster.report(blocks) if self.roster else None
        return dict(
            **({"roster": roster_stats} if roster_stats else {}),
            mode=self.rule["mode"],
            day=self.expected,
            total=self.total,
            included=self.included,
            outside=self.outside,
            invalid=self.invalid,
            groups=groups,
            blocks=blocks,
            reasons=[
                dict(mask=k, reason=decode(self.rule, k), rows=v) for k, v in sorted(self.conditions.items())
            ],
            examples=self.examples,
        )

    def rows(self, records, conn, progress, resume_until=0, on_line=None):
        conn.execute("CREATE TABLE IF NOT EXISTS excluded(line INTEGER PRIMARY KEY,mask INTEGER NOT NULL)")
        if resume_until:
            conn.execute("DELETE FROM excluded WHERE line>?", (resume_until,))
        for line, cells in records:
            result = self.check(line, cells)
            if on_line:
                on_line(line)
            if resume_until and line <= resume_until:
                continue
            if result == 0:
                yield line, cells
            elif result > 0:
                self.pending.append((line, result))
                if len(self.pending) >= 4000:
                    self.stash(conn)
            if self.total % 8000 == 0:
                progress("执行范围核对", self.total)
        self.stash(conn)
        blockers = self.summary()["blocks"]
        if blockers:
            raise ValueError("送测范围未通过 · " + "；".join(blockers))


def proof(stats):
    return sha256(dump(stats).encode()).hexdigest()


def inspect(service, project, cfg, *, profile=None):
    rule = cfg["plan"].get("population")
    if not rule and profile is None:
        return None
    with service.db() as db:
        doc = materials.get(db, project, cfg["source"]["id"])
    with quality_wire.table(service, project, doc, cfg, profile=profile) as (headers, rows):
        if doc["sha"] != cfg["sha"] or headers != cfg["headers"]:
            raise ValueError("材料版本或表头已变化，请重新预检")
        if not rule:
            for _ in rows:
                pass
            return None
        counter = Population(headers, rule, cfg.get("book", {}).get("day", ""))
        for line, cells in rows:
            counter.check(line, cells)
    return counter.summary()

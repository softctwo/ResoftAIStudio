"""Synthetic source values and probes derived from a reviewed draft. No customer rows or target results."""

from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
import re

from . import mapping_engine as engine, predicate_audit as audit, trial_sheet


@dataclass(frozen=True)
class Probe:
    focus: str
    title: str
    note: str
    field: str = ""
    at: tuple[str, str] | None = None
    value: str | None = None
    relation: str = ""
    kind: str = "edit"
    filters: tuple = ()
    anchor: int = 0


def join_key(s):
    left, right = s["join"]
    return [(a.casefold(), b.casefold()) for a, b in engine.key_pairs(left, right)]


def slot(table, name):
    return table.casefold(), name.casefold()


def safe(value):
    return value is None or (
        isinstance(value, str)
        and 0 < len(value) <= 512
        and value not in (trial_sheet.NULL, trial_sheet.EMPTY)
        and value.isprintable()
        and (not value.lstrip().startswith(("=", "+", "-", "@")) or re.fullmatch(r"-\d+(?:\.\d+)?", value))
    )


def date_shift(d):
    day = date.fromisoformat(d)
    return (day + timedelta(days=1 if day == date.min else -1)).isoformat()


class Inputs:
    def __init__(self, design, schema, day):
        self.d = design
        self.day = day
        self.main = design.sources[0]["key"]
        self.tables = {v["key"]: v for v in design.sources}
        self.keys = set()
        self.bound = set()
        self.meta = {}
        self.order = {}
        self.maps = defaultdict(list)
        self.filter = audit.Filter(design.info["filter"], design.sources[0]["table"])
        self.terms = {key: self.filter.express(key, day) for key in self.filter.terms}
        self.restriction = {}
        self.warnings = []
        for src, item in zip(design.sources, schema["sources"], strict=True):
            for name, label, typ, pk in item["fields"]:
                addr = slot(src["key"], name)
                self.order[addr] = len(self.order)
                self.meta[addr] = (name, label, engine._parse_type(typ) or engine._Type("text"))
                if pk == "Y":
                    self.bound.add(addr)
            if src["join"]:
                for a, b in join_key(src):
                    self.bound.update(((self.main, a), (src["key"], b)))
        for f in design.plan.fields:
            if f.source:
                addr = slot(f.origin, f.source)
                self.maps[addr].append(f)
                if f.key:
                    self.keys.add(addr)
            if f.fallback:
                table = f.origin if f.op == "CONCAT" else f.related
                self.maps[slot(table, f.fallback)].append(f)
        self.bound.update(self.keys)
        for key, terms in self.terms.items():
            addr = (self.main, key)
            choices = {x for op, values in terms for x in values}
            values = sorted(choices) + [self.value(addr, 1), "SAMPLE", "A", "0", "1", None]
            # An empty source cell becomes SQL NULL, not empty text.
            valid = [v for v in values if safe(v) and audit.accepted(terms, v)]
            if not valid:
                for i in range(2, 128):
                    token = str(i)
                    if audit.accepted(terms, token):
                        valid.append(token)
                        break
            if not valid:
                raise ValueError(
                    "当前报告日无法为 " + self.meta[addr][0] + " 准备合规的样例输入。请先核实日期和范围条件。"
                )
            self.restriction[key] = valid[0]
        if not self.keys:
            self.warnings.append("主键不依赖可变源字段，多样例可能得到重复键，请核实取数粒度。")

    def value(self, addr, i):
        name, label, typ = self.meta[addr]
        mapped = self.maps[addr]
        ident = (name + " " + label + " " + " ".join(f.target for f in mapped)).upper()
        size = typ.size or 32
        seq = self.order[addr]
        serial = seq * trial_sheet.N + i
        if typ.family == "text":
            size = min(
                [
                    size,
                    *[
                        f.target_type.size
                        for f in mapped
                        if f.target_type.family == "text"
                        and f.target_type.size
                        and f.op in ("COPY", "TRIM", "UPPER", "LOWER", "COALESCE")
                    ],
                ]
            )
        for f in mapped:
            if f.op == "DICT":
                known = next((v for v in sorted(f.codes) if safe(v)), None)
                if known is not None:
                    return known
        if any(f.op == "DATE8" for f in mapped):
            return self.day.replace("-", "")
        if any(f.op == "CENTS" for f in mapped):
            return str(101 + seq * 7)[-max(1, size) :]
        if typ.family == "date":
            return self.day
        if typ.family == "datetime":
            return self.day + " 10:15:30"
        if typ.family == "bool":
            return str((i + seq) % 2)
        if typ.family == "int":
            return str(serial)[-max(1, size) :]
        if typ.family == "decimal":
            digits = max(0, size - (typ.scale or 0))
            base = str(serial)[-digits:] if digits else "0"
            return base + (".1" if typ.scale else "")
        if "币种" in ident or re.search(r"\b(CCY|CURR|CURRENCY|CURRENCY_CODE)\b", ident):
            return "CNY"[:size]
        if addr in self.bound:
            if size == 1:
                return "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"[(i + seq) % 36]
            return str(serial if size >= 3 else i + seq).zfill(min(size, 6))[-size:]
        if "DATE" in ident or "日期" in ident:
            return self.day.replace("-", "") if size == 8 else self.day[:size]
        # Distinguish the preferred and fallback values without using any actual personal data.
        prefix = "M" if addr[0] == self.main else "B"
        if any(f.op == "UPPER" for f in mapped):
            prefix = prefix.lower()
        if size == 1:
            return "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[(seq + i) % 26]
        return prefix + str(serial).zfill(min(3, size - 1))[-(size - 1) :]

    def input(self, table, i):
        row = {k.casefold(): self.value((table, k.casefold()), i) for k in self.tables[table]["fields"]}
        if table == self.main:
            row.update(self.restriction)
        return row

    def differences(self, analysis):
        from . import meeting_boundary

        # Only conditions that can be rechecked on the actual reporting day and the supplied columns.
        items = list(meeting_boundary.statements(analysis))
        if len(items) > 10:
            self.warnings.append("范围依据较多，仅试取前九条和最后一条。")
            items = items[:9] + items[-1:]
        aligned = False
        for item in items:
            text = item["text"]
            if text == self.filter.raw:
                aligned = True
                continue
            try:
                before = audit.Filter(
                    "" if text in meeting_boundary.UNFILTERED else text, self.d.sources[0]["table"]
                )
                result = audit.audit(before, self.filter, self.day)
            except ValueError:
                self.warnings.append(item["label"] + " 暂无法用于构造范围反例，请人工核实。")
                continue
            if not aligned:
                # Keep one positive control accepted by both the stated and pending filters.
                # A widened IN-list cannot make every source record an outside-scope record.
                shared = {}
                for k in sorted(before.names.keys() | self.filter.names.keys()):
                    if (self.main, k) not in self.meta:
                        break
                    left, right = before.express(k, self.day), self.filter.express(k, self.day)
                    choices = sorted({v for op, vals in left + right for v in vals})
                    options = [
                        self.restriction.get(k, self.value((self.main, k), 1)),
                        *choices,
                        "OTHER",
                        "0",
                        None,
                    ]
                    valid = [
                        v for v in options if safe(v) and audit.accepted(left, v) and audit.accepted(right, v)
                    ]
                    if not valid:
                        break
                    shared[k] = valid[0]
                else:
                    self.restriction.update(shared)
                    aligned = True
            for x in result["examples"]:
                if x["day"] != self.day:
                    self.warnings.append(item["label"] + " 与取数定义在其他日期可能有差异，请核实适用期。")
                    continue
                values = tuple((v["field"].casefold(), v["value"]) for v in x["values"])
                if any((self.main, k) not in self.meta or not safe(v) for k, v in values):
                    self.warnings.append(
                        item["label"] + " 包含当前源清单未覆盖或不能直接填入的条件值，请另行补例。"
                    )
                    continue
                yield Probe(
                    "例外",
                    item["label"] + " · 范围不一致",
                    "该输入在原依据和当前设计下的筛选结果不同。根据生效要求独立确认本笔。",
                    kind="driftIn" if x["now"] else "driftOut",
                    filters=values,
                    anchor=item["line"],
                )

    def exclusions(self):
        for col, terms in self.terms.items():
            name = self.meta[(self.main, col)][0]
            values = {v for op, vs in terms for v in vs}
            period = any(t == "period" for _, xs in self.filter.terms[col] for t, _ in xs)
            previous = date_shift(self.day)
            choices = (
                ([previous if self.day in values else previous.replace("-", "")] if period else [])
                + sorted(values)
                + ["OTHER", "0", "X", None]
            )
            for v in choices:
                if safe(v) and not audit.accepted(terms, v):
                    yield Probe(
                        "跨期" if period else "例外",
                        name + " 改变范围",
                        "只改变范围列 " + name + " 的条件取值，核实是否应保留该笔并说明业务边界。",
                        at=(self.main, col),
                        value=v,
                        kind="exclude",
                    )
                    break

    def associations(self):
        for s in self.d.sources[1:]:
            name = s["table"]
            fields = self.d.plan.fields
            fallback = next(
                (f for f in fields if f.related.casefold() == s["key"] and f.op == "COALESCE"), None
            )
            target = next((f.target for f in fields if f.origin.casefold() == s["key"]), "")
            address = None
            if fallback:
                target = fallback.target
                address = slot(fallback.origin, fallback.source)
                yield Probe(
                    "关联",
                    "主值为空，存在备用值",
                    "主值为空，按完整关联键找到备用记录。核对取值优先顺序和来源。",
                    target,
                    address,
                    relation=s["key"],
                )
            if len(join_key(s)) > 1:
                yield Probe(
                    "关联",
                    name + " 的部分键相同",
                    "与 A01 共享联合键的部分分量，完整键不同。核实关联是否会串取其他记录。",
                    target,
                    relation=s["key"],
                    kind="cross",
                )
            yield Probe(
                "关联",
                name + " 未命中",
                "本笔没有对应的关联行。核实主记录留存、备用值和空值处置。",
                target,
                address,
                relation=s["key"],
                kind="miss",
            )

    def field_probes(self, f):
        if not f.source:
            return
        at = slot(f.origin, f.source)
        name = f.target
        if at in self.bound or (at[0] == self.main and at[1] in self.terms):
            return
        typ = self.meta[at][2]

        def change(focus, title, text, val):
            return Probe(focus, name + " · " + title, text, name, at, val)

        if f.op == "CENTS":
            yield change("换算", "负一分", "核实负值符号、小数位和分转元是否恰好执行一次。", "-1")
            yield change("换算", "零分", "零金额与来源空值分开确认。", "0")
            if not typ.size or typ.size >= 16:
                yield change(
                    "边界", "大额分值", "核实 16 位分值末位精度，避免表格浮点舍入。", "9007199254740993"
                )
            yield change("换算", "一分", "核实最小正金额和报送单位。", "1")
        if f.op == "DICT":
            sample = self.value(at, 1)
            known = next((c for c in sorted(f.codes) if c != sample and safe(c)), None)
            if known:
                yield change("码值", "第二个有效代码", "对照独立码表版本核对该代码及生效日。", known)
            unknown = next(
                (
                    v
                    for v in ["?", "X", "9", "NA", "UNK", "ZZZ", "999"]
                    if v not in f.codes and len(v) <= (typ.size or 128)
                ),
                None,
            )
            if unknown:
                yield change("码值", "未配置代码", "核实未知代码应拦截、补表还是按已确认规则处理。", unknown)
        if f.op == "DATE8":
            yield change("边界", "闰日", "核实有效闰日的格式转换。", "20240229")
            yield change("边界", "无效日期", "核实无效公历日期应如何处理。", "20250229")
        if f.op == "TRIM" and (not typ.size or typ.size >= 3):
            yield change("边界", "两侧空格", "核实是否只去首尾半角空格，保留原始编码。", " A ")
        if f.op in ("UPPER", "LOWER"):
            old = self.value(at, 1)
            value = old.lower() if f.op == "UPPER" else old.upper()
            if value == old:
                value = ("xY" if f.op == "UPPER" else "Xy")[: typ.size or 2]
            yield change("边界", "大小写", "核实英文大小写标准化和编码是否区分大小写。", value)
        if f.op == "COPY" and typ.family == "decimal" and (typ.scale or 0) >= 1:
            yield change(
                "边界",
                "最小负数位",
                "按源表精度填写最小负单位，核实符号和舍入位置。",
                "-0." + "0" * (min(typ.scale, 30) - 1) + "1",
            )
        if f.op != "COALESCE":
            manual = any(v in self.meta[at][1] for v in ("手工", "线下", "台账", "台帐", "补录"))
            title = (
                "补录值为空"
                if manual
                else "来源为空，核对默认值"
                if engine.uses_default(f)
                else "缺少必填来源"
                if f.required
                else "来源为空"
            )
            yield change(
                "补录" if manual else "空值", title, "核实空值是否允许、是否使用替代值及异常归属。", None
            )

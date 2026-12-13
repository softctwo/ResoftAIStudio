"""Single, controlled changes to a compiled Mapping. Probes never take SQL or fields from the request."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace

from . import etl_runtime, mapping_engine as engine, meeting_boundary, trial_seed_data


@dataclass(frozen=True)
class Variant:
    group: str
    title: str
    subject: str
    detail: str
    action: str
    refs: list
    target: str = ""
    field: int = -1
    changes: dict | None = None
    join: str = ""
    pair: tuple = ()
    where: str | None = None

    def apply(self, base):
        # Replace only the changed immutable inputs to select_sql. Keep row attribution and
        # the source-key uniqueness preflight consistent with a weakened join.
        design = replace(
            base, plan=replace(base.plan, fields=base.plan.fields[:], joins=base.plan.joins.copy())
        )
        if self.where is not None:
            design.where = self.where
        if self.join:
            design.plan.joins[self.join] = self.pair
            design.sources = [
                s | dict(join=list(self.pair)) if s["key"] == self.join else s for s in base.sources
            ]
        if self.field >= 0:
            f = base.plan.fields[self.field]
            design.plan.fields[self.field] = replace(f, **self.changes)
        design.sql = engine.select_sql(design.plan, where=design.where)
        return design


def population(design, day, analysis):
    chunks = []
    raw = design.info["filter"]
    sql, keys = etl_runtime.predicate(raw, design.sources[0]["table"], day, rendered_clauses=chunks)
    if sql != design.where:
        raise ValueError("本次取数范围与验算依据不一致，请重新核实")
    lines = sorted({s["line"] for s in meeting_boundary.statements(analysis) if s["fromText"]})[:10]
    for i, key in enumerate(keys):
        yield Variant(
            "范围",
            "漏掉一项过滤",
            key,
            chunks[i],
            f"保留其他条件，单独改变 {key}，提供一笔由这条条件排除的记录。核对独立的纳入范围。",
            lines,
            where=" AND ".join(chunks[:i] + chunks[i + 1 :]),
        )


def relations(design, impact):
    citations = {j["origin"]["table"].casefold(): j.get("refs", []) for j in impact.get("joins", [])}
    for s in design.sources[1:]:
        table = s["key"]
        refs = citations.get(table, [])
        left, right = design.plan.joins[table]
        main, child = left.split(","), right.split(",")
        if len(main) < 2:
            continue

        def change(label, a, b, hint):
            pair = (",".join(a), ",".join(b))
            return Variant(
                "关联",
                label,
                s["table"],
                engine.join_label((left, right)) + " → " + engine.join_label(pair),
                hint,
                refs,
                join=table,
                pair=pair,
            )

        wrong = [child[1], child[0], *child[2:]]
        yield change(
            "错接前两列关联键",
            main,
            wrong,
            "用取值不同的两个键分量，保证能命中正确的关联行。核实目标字段和备用值。",
        )
        for i, col in enumerate(main):
            yield change(
                "漏掉 " + col,
                main[:i] + main[i + 1 :],
                child[:i] + child[i + 1 :],
                f"准备两条主记录，其余关联分量相同，仅 {col} 不同。只让一条命中关联表，核实另一条是否误取该行。",
            )


CONVERSIONS = {
    "CENTS": ("漏做分转元", "用 1 分、负金额和非整元金额独立复算，核实精度与单位。"),
    "TRIM": ("保留两端空格", "补一个两侧有半角空格、内部有有效字符的值。"),
    "DATE8": ("漏做日期转换", "用有效闰日和非法日期核对格式及拦截原因。"),
    "UPPER": ("漏转大写", "补一笔包含小写英文字母的有效代码。"),
    "LOWER": ("漏转小写", "补一笔包含大写英文字母的有效代码。"),
    "COALESCE": ("不用备用字段", "主值设为空，保留能唯一关联的备用值。核对优先级和未命中时的处理。"),
}


def field_changes(design, impact, day):
    links = {d["field"]: d["refs"] for d in impact["decisions"]}
    groups = defaultdict(dict)
    for f in design.plan.fields:
        if f.source:
            groups[f.origin.casefold(), f.source_type.family][f.source.casefold()] = f.source
    weak = []
    for i, f in enumerate(design.plan.fields):

        def change(group, label, detail, hint, **kwargs):
            return Variant(group, label, f.target, detail, hint, links[f.target], f.target, i, kwargs)

        addr = f.origin + "." + f.source
        if f.op in CONVERSIONS:
            label, note = CONVERSIONS[f.op]
            yield change("加工", label, addr + " → 直接取值", note, op="COPY")
        if f.op == "COALESCE":
            to = f.related + "." + f.fallback
            yield change(
                "加工",
                "始终取备用字段",
                addr + " → " + to,
                "让主值与备用值都有效且明显不同。核对来源优先级。",
                op="COPY",
                origin=f.related,
                source=f.fallback,
                alias=f.related_alias,
                related="",
                fallback="",
            )
        if f.op == "PERIOD":
            previous = trial_seed_data.date_shift(day).replace("-", "")
            yield change(
                "时点",
                "错用相邻报告日",
                str(f.constant) + " → " + previous,
                "对照合同、账务日期和本轮应报日，按业务要求核实日期。",
                constant=previous,
            )
        if f.op == "DICT":
            codes = sorted(f.codes)
            a = codes[0]
            b = next((k for k in codes if f.codes[k] != f.codes[a]), None)
            if b:
                swapped = f.codes | {a: f.codes[b], b: f.codes[a]}
                yield change(
                    "码值",
                    "对调两个代码的含义",
                    a + " ↔ " + b,
                    "补齐两个有效代码，对照适用期内独立的业务码表复算。",
                    codes=swapped,
                )
            else:
                yield change(
                    "码值",
                    "直接使用源代码",
                    addr + " → 直接取值",
                    "用有效代码及未知代码分别测试转换和未匹配时的处置。",
                    op="COPY",
                    constant=None,
                )
        if engine.uses_default(f) or f.op == "DICT" and f.constant is not None:
            yield change(
                "空值",
                "漏用默认值",
                addr + " → 取消默认值",
                "补一笔来源为空的数据。码表还应核对未知代码的处理方式。",
                constant=None,
            )
        if f.required and f.source and not f.key:
            weak.append(
                change(
                    "校验",
                    "漏掉必填检查",
                    f.target + " → 允许空值",
                    f"只将 {addr} 设为空，保留其他必填值。核实默认值和备用值生效后是否仍会缺值，明确拦截字段与原因。",
                    required=False,
                )
            )
        if f.source and f.op == "COPY":
            cols = groups[f.origin.casefold(), f.source_type.family]
            alt = next((v for k, v in cols.items() if k != f.source.casefold()), None)
            if alt:
                yield change(
                    "来源",
                    "错取同表同类字段",
                    addr + " → " + f.origin + "." + alt,
                    "让两列的值可区分，特别留意业务编号前导零、主键和口径相近的金额。",
                    source=alt,
                )
            elif not f.required and not engine.uses_default(f):
                yield change(
                    "来源",
                    "漏取可空字段",
                    addr + " → 空值",
                    "补一笔独立确认该字段有值的应报记录。",
                    op="NULL",
                )
    yield from weak

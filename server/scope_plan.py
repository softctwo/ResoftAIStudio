"""Period-specific report scope. Import never carries signatures or evidence."""

from __future__ import annotations

from collections import Counter
from datetime import date
import re
import unicodedata
from . import mapping_excel
from .dossier_sources import signature
from .reconciliation import required
from .workbench import checked

NAME = "报表范围"
LIMIT = 2000
STAGES = {
    "policy": "监管要求",
    "dictionary": "客户字典",
    "meeting": "需求访谈",
    "mapping": "取数设计",
    "rulebook": "质量规则",
    "extract": "源表联调",
    "test": "数据测试",
    "batch": "历史比对",
    "compliance": "合规校验",
    "cross": "跨表勾稽",
}
FIELDS = {
    "regime": ("制度", 40),
    "code": ("报表或接口编号", 60),
    "title": ("报表或接口名称", 120),
    "unit": ("机构或口径", 90),
    "owner": ("负责人", 40),
    "due": ("计划完成日", 10),
}
HEAD = [*(label for label, _ in FIELDS.values()), *STAGES.values(), "不适用说明"]
WIDTHS = [18, 21, 31, 26, 16, 17, *([14] * len(STAGES)), 50]


def day(value):
    raw = checked(value, 10)
    if len(raw) == 8 and raw.isascii() and raw.isdigit():
        raw = f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
    try:
        actual = date.fromisoformat(raw)
    except ValueError:
        raise ValueError("请填写有效的日期 YYYY-MM-DD") from None
    if actual.isoformat() != raw or not 1900 <= actual.year <= 2200:
        raise ValueError("请填写有效的日期 YYYY-MM-DD")
    return raw


def keytext(value):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value)).strip().casefold()


def validate(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= LIMIT:
        raise ValueError(f"每个报告日可登记 1 至 {LIMIT} 行，请核对范围")
    seen = {}
    result = []
    for index, row in enumerate(rows, 1):
        try:
            if not isinstance(row, dict):
                raise ValueError("请使用报表清单")
            record = {}
            for k, (label, size) in FIELDS.items():
                v = required(row.get(k, ""), size, "请填写" + label)
                if not v.isprintable() or v.startswith(("=", "@", "+")):
                    raise ValueError(label + " 含控制字符或公式前缀，请使用纯文本")
                record[k] = day(v) if k == "due" else v
            stages = row.get("stages")
            if (
                not isinstance(stages, list)
                or not stages
                or any(not isinstance(k, str) or k not in STAGES for k in stages)
                or len(stages) != len(set(stages))
            ):
                raise ValueError("每行至少选择一个适用环节，且不能重复")
            record["stages"] = [k for k in STAGES if k in stages]
            note = checked(row.get("note", ""), 320)
            if len(stages) < len(STAGES) and not note:
                raise ValueError("有不适用环节，请填写不适用说明")
            if note.startswith(("=", "@", "+")):
                raise ValueError("说明需为纯文本")
            record["note"] = note
            ident = signature([keytext(record[k]) for k in ["regime", "code", "unit"]])[:32]
            if ident in seen:
                raise ValueError(f"与第 {seen[ident]} 行的制度、编号和口径重复")
            seen[ident] = index
            record["id"] = ident
            result.append(record)
        except ValueError as exc:
            raise ValueError(f"清单第 {index} 行 · {exc}") from None
    return result


def body(row):
    return {k: row[k] for k in (*FIELDS, "stages", "note", "id")}


def basis(row):
    # Owner/date adjustments do not invalidate technical scope. Removed reports
    # get a new lineage on re-entry so a retired signature never carries over.
    return signature([row[k] for k in ["regime", "code", "title", "unit", "stages", "note", "since"]])


def compare(previous, rows):
    normalized = validate(rows)
    old = {r["id"]: r for r in previous["rows"]}
    before = previous["version"]
    changes = []
    for row in normalized:
        prev = old.pop(row["id"], None)
        row["since"] = prev["since"] if prev else before + 1
        if not prev:
            category = "新增"
        elif body(prev) == body(row):
            continue
        elif basis(prev) == basis(row):
            category = "排期调整"
        else:
            # Revising and then restoring the original text still needs a fresh review.
            row["since"] = before + 1
            category = "口径调整"
        fields = []
        if prev:
            labels = {k: label for k, (label, _) in FIELDS.items()} | {
                "note": "不适用说明",
                "stages": "适用环节",
            }
            fields = [v for k, v in labels.items() if row[k] != prev[k]]
        changes.append(dict(kind=category, row=body(row), before=body(prev) if prev else None, fields=fields))
    for row in old.values():
        changes.append(dict(kind="移出", row=body(row), before=body(row), fields=[]))
    digest = signature([previous.get("date"), before, normalized])
    return dict(
        rows=normalized,
        digest=digest,
        version=before,
        changes=changes,
        summary=dict(Counter(r["kind"] for r in changes)),
    )


def shift(items, old, new):
    span = date.fromisoformat(day(new)) - date.fromisoformat(day(old))
    result = []
    for row in items:
        due = date.fromisoformat(row["due"]) + span
        result.append(body(row) | dict(due=due.isoformat()))
    return validate(result)


def columns(row):
    return [
        *(row[k] for k in FIELDS),
        *("适用" if k in row["stages"] else "不适用" for k in STAGES),
        row["note"],
    ]


def parse(source):
    if not isinstance(source, dict):
        raise ValueError("请选择报表范围 Excel 或 CSV")
    name = checked(source.get("name"), 200)
    raw = (
        mapping_excel.read_csv_sheets([source])
        if name.lower().endswith(".csv")
        else mapping_excel.read_workbook(name, source.get("encoded"), visible_only=True)
    )
    if any(i in raw["warnings"] for i in [mapping_excel._WARNING_FORMULAS, mapping_excel._WARNING_LINKS]):
        raise ValueError("请将公式转换为值并移除外部链接")
    sheets = [s for s in raw["sheets"] if not s.get("hidden")]
    sheet = next((s for s in sheets if s["name"] == NAME), sheets[0] if len(sheets) == 1 else None)
    if not sheet:
        raise ValueError("请保留可见工作表「报表范围」")
    if any(s.get("hidden") for s in raw["sheets"]):
        raise ValueError("请移除隐藏工作表后核实范围")
    rows = sheet["rows"]
    first = next(
        (
            i
            for i, r in enumerate(rows[:6])
            if [v.strip() for v in r[: len(HEAD)]] == HEAD and not any(r[len(HEAD) :])
        ),
        None,
    )
    if first is None:
        raise ValueError("未找到报表范围表头，请使用工作台模板")
    if any(end >= first + 1 for _, _, end, _ in mapping_excel._merge_ranges(sheet.get("merges", []))):
        raise ValueError("请取消表头及数据区域中的单元格合并，逐行明确适用范围")
    parsed = []
    for i, row in enumerate(rows[first + 1 :], first + 2):
        if not any(v.strip() for v in row):
            continue
        if any(v.strip() for v in row[len(HEAD) :]):
            raise ValueError(f"Excel 第 {i} 行含额外列，请核对模板")
        values = [v.strip() for v in row] + [""] * len(HEAD)
        item = dict(zip(FIELDS, values))
        item["stages"] = []
        for j, (key, label) in enumerate(STAGES.items(), len(FIELDS)):
            flag = values[j].upper()
            if flag in ("适用", "是", "Y", "必做"):
                item["stages"].append(key)
            elif flag not in ("不适用", "否", "N"):
                raise ValueError(f"Excel 第 {i} 行「{label}」请明确填写适用或不适用")
        item["note"] = values[len(HEAD) - 1]
        parsed.append(item)
    return validate(parsed)


def sheet(rows):
    return dict(
        name=NAME,
        headerRow=2,
        freeze="D3",
        widths=WIDTHS,
        merges=["A1:Q1"],
        rows=[["监管报送实施 · 一行对应一个制度、报表编号和机构口径"], HEAD, *(columns(row) for row in rows)],
    )


def template():
    return mapping_excel.write_workbook(
        [
            sheet([]),
            dict(
                name="填写说明",
                freeze="B2",
                headerRow=1,
                widths=[22, 94],
                rows=[
                    ["填写项", "处理规则"],
                    ["报告日", "在工作台选择报告日。一个报告日为一个版本系列，导入全量清单。"],
                    [
                        "行标识",
                        "制度、报表或接口编号、机构或口径共同定位一行。口径变化按新行处理，旧版记录保留。",
                    ],
                    ["日期", "计划完成日用 YYYY-MM-DD 纯文本，调整日期或责任人可保留已核验成果。"],
                    [
                        "环节",
                        "逐列填适用或不适用，不得留空。至少选择一项。不适用时说明原因，项目组自行确认适用范围。",
                    ],
                    ["替换", "再次导入前先导出本期清单。未保留的行会在差异预览中列为移出，需要显式确认。"],
                    [
                        "证据",
                        "只导入清单。绑定、签认与回查在项目内完成。禁止在表格中填写业务明细、密码和访问凭证。",
                    ],
                ],
            ),
            dict(
                name="合成示例",
                freeze="D2",
                headerRow=1,
                widths=WIDTHS,
                rows=[
                    HEAD,
                    [
                        "示例制度",
                        "A01",
                        "资产统计示例",
                        "全行汇总",
                        "实施甲",
                        "2026-12-10",
                        *(["适用"] * len(STAGES)),
                        "",
                    ],
                    [
                        "示例制度",
                        "A02",
                        "贷款明细示例",
                        "法人本部",
                        "实施乙",
                        "2026-12-12",
                        *(["适用"] * (len(STAGES) - 1)),
                        "不适用",
                        "本次仅开展本制度内部核对。",
                    ],
                ],
            ),
        ]
    )

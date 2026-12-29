"""从项目材料中的合成机构表读取范围代码。

作者：张彦龙
只读取当前项目已登记材料，按报告日筛选后去重。不连接外部名录。
"""

from __future__ import annotations

from . import materials, quality_population as population, quality_roster as roster
from .workbench import checked

LIMIT = population.LIMIT


def _source(service, project, raw):
    if not isinstance(raw, dict):
        raise ValueError("请选择机构表材料")
    with service.db() as db:
        doc = materials.get(db, project, raw.get("id"))
    sheet = raw.get("sheet", "")
    if doc["format"] == "xlsx" and not sheet:
        sheets = doc.get("sheets") or []
        if len(sheets) != 1:
            raise ValueError("请选择机构表的工作表")
        sheet = sheets[0]["name"]
    spec = materials.select(
        doc,
        dict(
            id=doc["id"],
            header=raw.get("header", 1),
            sheet=sheet,
            delimiter=raw.get("delimiter", doc.get("delimiter", ",")),
        ),
    )
    return doc, spec


def headers(service, project, body):
    doc, spec = _source(service, project, body.get("source"))
    with materials.table(service, project, doc, spec) as (names, _rows):
        return dict(name=doc["name"], headers=list(names), sheet=spec["sheet"], limit=LIMIT)


def codes(service, project, body):
    doc, spec = _source(service, project, body.get("source"))
    field = checked(body.get("field", ""), 128)
    date_field = checked(body.get("dateField", ""), 128)
    fmt = body.get("format", "date8")
    day = body.get("asOf", "")
    if fmt not in population.FORMATS:
        raise ValueError("请选择日期格式")
    if not isinstance(day, str):
        raise ValueError("请核实报告日")
    if date_field and not population.date(day, "date"):
        raise ValueError("从机构表按报告日取码时，请填写本次报告日")
    if day and not date_field and not population.date(day, "date"):
        raise ValueError("请核实报告日")
    seen = []
    found = set()
    kept = 0
    with materials.table(service, project, doc, spec) as (names, rows):
        if field not in names:
            raise ValueError("机构表缺少指定的代码列")
        if date_field and date_field not in names:
            raise ValueError("机构表缺少指定的报告日列")
        if date_field and date_field == field:
            raise ValueError("代码列和报告日列不能是同一列")
        index = names.index(field)
        day_at = names.index(date_field) if date_field else -1
        for line, values in rows:
            if date_field and population.date(values[day_at], fmt) != day:
                continue
            kept += 1
            code = values[index]
            if not roster.valid_code(code):
                raise ValueError(f"机构表第 {line} 行代码无效，须保留前导零且不能含首尾空格")
            if code in found:
                continue
            found.add(code)
            seen.append(code)
            if len(seen) > LIMIT:
                raise ValueError(f"范围代码超过 {LIMIT} 个，请按报告日或机构范围拆分后再导入")
    if not seen:
        raise ValueError("机构表在该报告日没有可用代码" if date_field else "机构表没有可用代码")
    return dict(
        codes=seen,
        count=len(seen),
        rows=kept,
        asOf=day,
        field=field,
        dateField=date_field,
        name=doc["name"],
        limit=LIMIT,
    )

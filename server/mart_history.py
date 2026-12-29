"""Historical submissions must be independent, same-period, immutable project materials."""

from __future__ import annotations

from . import (
    dbx_connector as cx,
    grid_sheet,
    mart_agent,
    mart_fixture,
    materials,
    volume_limits,
    wire_formats,
)
from .workbench import checked


def _cells(service, project, doc, source):
    data = grid_sheet.load(service, project, doc, source)
    layout, cells, top = grid_sheet.extract(
        data, dict(kind="pins", pins=source.get("pins"))
    )
    markers = grid_sheet.markers(data, top)

    def pick(key):
        item = markers.get(key)
        if not item or item["multiple"]:
            raise ValueError("矩阵报表须在取值区上方标明唯一报告日、机构代码和金额单位")
        return item["value"]

    day, org, unit = map(pick, ("date", "org", "unit"))
    values = data["rows"]
    rows = []
    for (code, currency), (r, c, _, _) in cells.items():
        if "currency" in markers and (
            markers["currency"]["multiple"] or markers["currency"]["value"] != currency
        ):
            raise ValueError("逐格指定的币种与报表表头不一致")
        rows.append(
            (grid_sheet.ref(r, c), [day, org, code, currency, values[r - 1][c - 1]])
        )
    spec = dict(
        id=doc["id"], sheet=source["sheet"], method="cells", pins=layout["pins"]
    )
    return spec, ["报告日", "机构", "指标代码", "币种", "指标值"], rows, unit


def peek(service, profile, bounds, layer, source):
    if layer not in ("report", "wire") or not isinstance(source, dict):
        raise ValueError("请分别选择历史报表和报文")
    project = profile["project"]
    unit = ""
    if source.get("example") is True:
        if not profile["demo"] or bounds["day"] != mart_fixture.DAY:
            raise ValueError("演练历史仅可用于配套的演练库与报告日")
        headers, rows = mart_fixture.historical(layer, mart_fixture.ORGS)
        spec = dict(example=True)
        name = "演练 · 历史" + cx.LAYERS[layer]
        sha = cx.digest([headers, rows])
        unit = "元"
    else:
        if profile["demo"]:
            raise ValueError(
                "演练库仅可使用配套演练历史，请选择真实授权的数据源后导入项目材料"
            )
        with service.db() as db:
            doc = materials.get(db, project, source.get("id"))
            if materials.is_exercise(db, project, doc["sha"]):
                raise ValueError("不允许将项目演练材料用于正式联测")
            materials.require_current(db, project, source, bounds["day"])
        name, sha = doc["name"], doc["sha"]
        if source.get("method") == "cells" and layer == "report":
            spec, headers, _, unit = _cells(service, project, doc, source)
        else:
            result = wire_formats.peek(
                service, project, doc, source, date=bounds["day"]
            )
            spec, headers = result["source"], result["headers"]
    if len(headers) > volume_limits.material_cols():
        raise ValueError("历史材料字段过多")
    hints = mart_agent.hints(dict(layer=layer, columns=headers))
    return dict(name=name, sha=sha, headers=headers, source=spec, unit=unit, **hints)


def read(service, profile, bounds, layer, binding):
    project = profile["project"]
    source = binding["source"]
    if source.get("example"):
        if not profile["demo"]:
            raise ValueError("禁止混用演练历史")
        return mart_fixture.historical(layer, bounds["orgs"])[1]
    with service.db() as db:
        doc = materials.get(db, project, source["id"])
        materials.require_current(db, project, source, bounds["day"])
    if doc["sha"] != binding["sha"]:
        raise ValueError("历史材料已变更，请重新预检")
    if source["method"] == "cells":
        return _cells(service, project, doc, source)[2]
    output = []
    size = 0
    with wire_formats.table(service, project, doc, source, date=bounds["day"]) as (
        headers,
        records,
    ):
        if headers != binding["headers"]:
            raise ValueError("历史文件的物理列已变化")
        for line, row in records:
            size += sum(len(s.encode()) + 8 for s in row)
            if len(output) >= profile["limit"] or size > cx.MAX_BYTES:
                raise ValueError("历史文件超过本次单表限制，请按机构、报告日拆分")
            if any("\0" in v for v in row):
                raise ValueError(f"历史材料第 {line} 行含非法空字符")
            output.append((line, row))
    return output


def validate(service, profile, bounds, layer, raw, expected):
    if not isinstance(raw, dict):
        raise ValueError("存量报送请先上传同一报告日的历史" + cx.LAYERS[layer])
    info = peek(service, profile, bounds, layer, raw.get("source"))
    fields = raw.get("fields")
    if raw.get("sha") != info["sha"]:
        raise ValueError("历史文件有变化，请重新识别列名")
    unit = checked(raw.get("unit"), 6)
    if unit not in cx.UNITS or info["unit"] and info["unit"] != unit:
        raise ValueError("历史报表金额单位不符")
    if (
        not isinstance(fields, dict)
        or set(fields) != expected | {"day", "org"}
        or not all(c in info["headers"] for c in fields.values())
        or len(set(fields.values())) != len(fields)
    ):
        raise ValueError(
            f"请为历史{cx.LAYERS[layer]}匹配报告日、机构及所有参与核对的列，不能重复使用"
        )
    return dict(
        name=info["name"],
        source=info["source"],
        sha=info["sha"],
        headers=info["headers"],
        fields=fields,
        unit=unit,
        unmapped=[c for c in info["headers"] if c not in fields.values()],
    )

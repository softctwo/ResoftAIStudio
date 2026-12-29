"""一表通与可信区口径样板的项目入口。"""

from __future__ import annotations

import base64
import io

from . import mapping_engine, regime_catalog as catalog, regime_check as check, regime_pack
from .handover import Download
from .workbench import checked

MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def download(data, name, mime=MIME):
    return Download(io.BytesIO(data), len(data), name, mime)


def decode_csv(body, key):
    source = body.get(key)
    if isinstance(source, str):
        return source
    if isinstance(source, dict) and source.get("encoded"):
        return base64.b64decode(source["encoded"]).decode("utf-8-sig")
    return ""


def handle(service, body, person=None):
    project = checked(body.get("project"), 50)
    op = checked(body.get("op"), 20)
    if service.team_enabled and person is None:
        raise ValueError("团队操作需要登录")
    if person:
        from .access import REGIME

        person.require(project, REGIME.get(op, ("", ""))[0])
    with service.db() as db:
        from . import operations

        operations._require_project(db, project)
        adoption = regime_pack.current(db, project)
    catalog_id = body.get("catalog") or "ybt-2.0"
    names = body.get("tables")
    if names is not None and not isinstance(names, list):
        raise ValueError("请按列表选择口径表")
    if op == "index":
        return catalog.index() | dict(adoption=adoption, label=catalog.SAMPLE_LABEL)
    if op == "status":
        return adoption
    if op == "import":
        with service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            from . import operations

            operations._require_project(db, project)
            return regime_pack.import_official(db, project, body)
    if op == "table":
        return catalog.table(catalog_id, body.get("table")) | dict(sampleLabel=catalog.SAMPLE_LABEL)
    if op == "download":
        kind = checked(body.get("kind"), 20)
        meta = catalog.load(catalog_id) if kind in ("standard", "mapping", "interview") else catalog.load("ybt-2.0")
        if kind == "standard":
            result = download(catalog.standard_workbook(catalog_id, names), f"RegPilot-{catalog_id}-standard.xlsx")
        elif kind == "mapping":
            result = download(catalog.mapping_workbook(catalog_id, names), f"RegPilot-{catalog_id}-mapping.xlsx")
        elif kind == "interview":
            result = download(catalog.interview_workbook(catalog_id, names), f"RegPilot-{catalog_id}-interview.xlsx")
        elif kind == "sample":
            pack = check.samples()
            text = check.csv_text(pack["current"])
            result = download(text.encode("utf-8"), "RegPilot-T_1_1-sample.csv", "text/csv; charset=utf-8")
        elif kind == "broken":
            pack = check.samples()
            result = download(check.csv_text(pack["broken"]).encode("utf-8"), "RegPilot-T_1_1-broken.csv", "text/csv; charset=utf-8")
        elif kind == "history":
            pack = check.samples()
            result = download(check.csv_text(pack["history"]).encode("utf-8"), "RegPilot-T_1_1-history.csv", "text/csv; charset=utf-8")
        elif kind == "staff":
            pack = check.samples()
            result = download(check.csv_text(pack["staff"]).encode("utf-8"), "RegPilot-T_1_3-sample.csv", "text/csv; charset=utf-8")
        else:
            raise ValueError("请选择要下载的样板")
        with service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            regime_pack.mark_sample(
                db,
                project,
                meta["id"],
                meta["title"],
                "；".join(meta["sources"]),
                meta["version"],
            )
        return result
    if op == "schedule":
        rows = body.get("rows")
        if not isinstance(rows, list) or not rows:
            raise ValueError("请提供待核对的报送安排")
        return check.schedule_check(rows, body.get("kind") or "全国性银行") | dict(label=catalog.SAMPLE_LABEL)
    if op == "inspect":
        org = decode_csv(body, "org")
        staff = decode_csv(body, "staff")
        used_sample = not org or not staff
        if not org:
            org = check.csv_text(check.samples()["broken"])
        if not staff:
            staff = check.csv_text(check.samples()["staff"])
        result = check.inspect_resource(org, staff) | dict(label=catalog.SAMPLE_LABEL)
        return (result | check.drill_fields()) if used_sample else result
    if op == "reconcile":
        current = decode_csv(body, "current")
        history = decode_csv(body, "history")
        used_sample = not current or not history
        current = current or check.csv_text(check.samples()["current"])
        history = history or check.csv_text(check.samples()["history"])
        result = check.reconcile(current, history) | dict(label=catalog.SAMPLE_LABEL)
        return (result | check.drill_fields()) if used_sample else result
    if op == "journey":
        mapped = mapping_engine.run(check.demo_mapping_rows(), 3)
        inspected = check.inspect_resource(
            check.csv_text(check.samples()["broken"]), check.csv_text(check.samples()["staff"])
        )
        compared = check.reconcile(
            check.csv_text(check.samples()["current"]), check.csv_text(check.samples()["history"])
        )
        return dict(
            mapping=dict(tables=len(mapped.get("tables", [])), issues=mapped.get("issues", 0), rows=mapped.get("rows", [])[:3]),
            inspect=dict(issues=inspected["issues"], findings=inspected["findings"][:8]),
            reconcile=compared,
            path="源表联调 → 资源层规则检查 → 历史差异回查",
            label=catalog.SAMPLE_LABEL,
        ) | check.drill_fields()
    raise ValueError("口径操作无效")

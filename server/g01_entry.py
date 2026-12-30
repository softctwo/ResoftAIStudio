"""G01 演示、报表比对与跨表勾稽的交付标注。作者：张彦龙。"""

from __future__ import annotations

import json
import re

from . import dossier_sources, quality

# 只识别计划名或来源表名称中的独立 G01 记号，不把 G010001 这类编码当成 G01。
TOKEN = re.compile(r"(^|[^A-Za-z0-9])G01([^A-Za-z0-9]|$)", re.I)
PENDING = "G01 一致性尚未核对"
VERIFIED = "G01 一致性已核对"
HINT = (
    "G01 演示应用的试算平衡和报表比对都不能作为依据。"
    "请到「合规校验 → 跨表勾稽」完成覆盖 G01 的勾稽计划，且该计划须能写入正式交付。"
)


def covers_g01(plan):
    if not isinstance(plan, dict):
        return False
    names = [plan.get("name", "")]
    for source in plan.get("sources") or []:
        if isinstance(source, dict):
            names.append(source.get("name", ""))
    return any(isinstance(name, str) and TOKEN.search(name) for name in names)


def _deliverable(service, db, project, item):
    try:
        dossier_sources.check_files(service, db, project, [item])
    except ValueError:
        return False
    return True


def status(service, db, project):
    chosen = None
    for item in dossier_sources.inventory(db, project).values():
        if item["kind"] != "cross" or item["blocks"] or item.get("sample"):
            continue
        row = quality._get(db, project, item["id"])
        plan = json.loads(row["config"]).get("plan")
        if (
            covers_g01(plan)
            and _deliverable(service, db, project, item)
            and (chosen is None or item["updated"] >= chosen["updated"])
        ):
            chosen = item
    if chosen:
        return dict(
            verified=True,
            label=VERIFIED,
            message="覆盖 G01 的勾稽计划已通过，可写入正式交付。",
            run=chosen["id"],
        )
    return dict(verified=False, label=PENDING, message=HINT, run="")

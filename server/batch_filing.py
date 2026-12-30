"""批次报送类型：原报、补报、重报。只记录经办人标记，不代替监管口径认定。作者：张彦龙。"""

from __future__ import annotations

import json

from .workbench import checked

KINDS = ("原报", "补报", "重报")
FIELDS = ("filing", "filingSeq", "origin", "replaces")


def shown(cfg):
    kind = (cfg or {}).get("filing") or "原报"
    return kind if kind in KINDS else "原报"


def caption(cfg):
    kind = shown(cfg)
    if kind == "补报":
        return f"第 {int((cfg or {}).get('filingSeq') or 0)} 次补报"
    if kind == "重报":
        ref = ((cfg or {}).get("replaces") or "")[:8].upper()
        return f"重报 · 替换 {ref}" if ref else "重报"
    return "原报"


def copy_fields(dest, src):
    if not isinstance(src, dict):
        return dest
    for key in FIELDS:
        if key in src:
            dest[key] = src[key]
    return dest


def inherit(cfg, prior):
    cfg["filing"] = shown(prior)
    cfg["filingSeq"] = int(prior.get("filingSeq") or 0)
    if prior.get("origin"):
        cfg["origin"] = prior["origin"]
    else:
        cfg.pop("origin", None)
    if prior.get("replaces"):
        cfg["replaces"] = prior["replaces"]
    else:
        cfg.pop("replaces", None)
    return cfg


def _row(db, project, key):
    return db.execute(
        "SELECT * FROM batch_runs WHERE id=? AND project=?", (checked(key, 40), project)
    ).fetchone()


def _configs(db, project):
    for row in db.execute("SELECT id, family, state, config FROM batch_runs WHERE project=?", (project,)):
        yield row, json.loads(row["config"])


def guard_retest(db, project, prior):
    ids = {
        row["id"]
        for row in db.execute(
            "SELECT id FROM batch_runs WHERE project=? AND family=?", (project, prior["family"])
        )
    }
    for row, cfg in _configs(db, project):
        if row["state"] in ("failed", "cancelled"):
            continue
        if shown(cfg) == "重报" and cfg.get("replaces") in ids:
            raise ValueError("该批次已被重报替换，原报验收结论保持不变，请打开重报批次继续核对")


def attach(db, project, cfg):
    kind = cfg.get("filing") or "原报"
    if kind not in KINDS:
        raise ValueError("请标记原报、补报或重报")
    origin = cfg.get("origin") or ""
    replaces = cfg.get("replaces") or ""
    cfg["filing"] = kind
    cfg["filingSeq"] = 0
    cfg.pop("origin", None)
    cfg.pop("replaces", None)
    if kind == "原报":
        return cfg
    if kind == "补报":
        origin = checked(origin, 40) if origin else ""
        if not origin:
            raise ValueError("补报须引用原报批次")
        row = _row(db, project, origin)
        if not row or shown(json.loads(row["config"])) != "原报":
            raise ValueError("补报须引用本项目原报批次")
        families = {
            item["family"]
            for item, other in _configs(db, project)
            if shown(other) == "补报"
            and other.get("origin") == origin
            and item["state"] not in ("failed", "cancelled")
        }
        cfg["origin"] = origin
        cfg["filingSeq"] = len(families) + 1
        return cfg
    replaces = checked(replaces, 40) if replaces else ""
    if not replaces:
        raise ValueError("重报须引用被替换批次")
    row = _row(db, project, replaces)
    if not row:
        raise ValueError("重报须引用本项目已完成批次")
    if row["state"] != "ready":
        raise ValueError("被替换批次尚未完成，不能登记重报")
    for item, other in _configs(db, project):
        if (
            shown(other) == "重报"
            and other.get("replaces") == replaces
            and item["state"] not in ("failed", "cancelled")
        ):
            raise ValueError("该批次已有重报，请引用最近一次重报批次")
    cfg["replaces"] = replaces
    return cfg

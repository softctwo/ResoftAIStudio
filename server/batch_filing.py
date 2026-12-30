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


def _family_ids(db, project, family):
    return {
        row["id"]
        for row in db.execute(
            "SELECT id FROM batch_runs WHERE project=? AND family=?", (project, family)
        )
    }


def _configs(db, project):
    for row in db.execute("SELECT id, family, state, config FROM batch_runs WHERE project=?", (project,)):
        yield row, json.loads(row["config"])


def _active(row):
    return row["state"] not in ("failed", "cancelled")


def guard_retest(db, project, prior):
    ids = _family_ids(db, project, prior["family"])
    for row, cfg in _configs(db, project):
        if not _active(row):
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
        origin_ids = _family_ids(db, project, row["family"])
        seqs = [
            int(other.get("filingSeq") or 0)
            for item, other in _configs(db, project)
            if shown(other) == "补报" and other.get("origin") in origin_ids
        ]
        cfg["origin"] = origin
        cfg["filingSeq"] = max(seqs, default=0) + 1
        return cfg
    replaces = checked(replaces, 40) if replaces else ""
    if not replaces:
        raise ValueError("重报须引用被替换批次")
    row = _row(db, project, replaces)
    if not row:
        raise ValueError("重报须引用本项目已完成批次")
    if row["state"] != "ready":
        raise ValueError("被替换批次尚未完成，不能登记重报")
    replaced_ids = _family_ids(db, project, row["family"])
    for item, other in _configs(db, project):
        if shown(other) == "重报" and other.get("replaces") in replaced_ids and _active(item):
            raise ValueError("该批次已有重报，请引用最近一次重报批次")
    cfg["replaces"] = replaces
    return cfg


def reuse(db, project, cfg):
    """更正基准另开批次时沿用已锁定的报送标记，不再重新分配次数或替换关系。"""
    kind = shown(cfg)
    inherit(cfg, cfg)
    if kind == "原报":
        return cfg
    if kind == "补报":
        origin = checked(cfg.get("origin") or "", 40)
        if not origin:
            raise ValueError("补报须引用原报批次")
        row = _row(db, project, origin)
        if not row or shown(json.loads(row["config"])) != "原报":
            raise ValueError("补报须引用本项目原报批次")
        if int(cfg.get("filingSeq") or 0) < 1:
            raise ValueError("补报次数无效，请重新预检")
        cfg["origin"] = origin
        return cfg
    replaces = checked(cfg.get("replaces") or "", 40)
    if not replaces:
        raise ValueError("重报须引用被替换批次")
    if not _row(db, project, replaces):
        raise ValueError("重报须引用本项目已完成批次")
    cfg["replaces"] = replaces
    return cfg

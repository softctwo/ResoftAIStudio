"""Ask a second question about just one selected field in independently versioned interviews."""

from . import brief_consistency as checks, brief_inventory, briefings
from .workbench import checked
from .reconciliation import required


def scope(db, project, body, ids):
    focus = body.get("review")
    if not isinstance(focus, dict) or set(focus) != {"stamp", "token", "topic", "prompt"}:
        raise ValueError("请从答复核查选择单一议题和补访说明")
    prompt = required(focus["prompt"], 320, "请填写补访问题")
    if len(prompt) < 6 or not prompt.isprintable():
        raise ValueError("请用 6 至 320 字单行文字填写补访问题")
    packets = []
    data = brief_inventory.survey(db, project, packets=packets)
    indexed, token = checks.packets(db, data, packets)
    if focus["stamp"] != data.stamp or focus["token"] != token:
        raise ValueError("答复、提纲或工作簿已经变化，请返回答复核查刷新")
    tid = checked(focus["topic"], 24)
    if tid not in data.topics:
        raise ValueError("核查议题无效，请重新选择")
    topic, rows = checks.review(data, tid, indexed)
    choices = [r for r in rows if r.get("key") and r["packet"]["id"] in ids]
    selected = {r["packet"]["id"]: r for r in choices}
    if len(selected) != len(choices):
        raise ValueError("同份提纲有多个同名目标，请先核实字段身份")
    if set(ids) != set(selected):
        raise ValueError("只能补访本议题当前版本的原题，请重新核查发放范围")
    keys = {key: item["key"] for key, item in selected.items()}
    return keys, dict(
        version=data.version,
        token=token,
        topic=tid,
        field=topic["field"],
        name=topic["name"],
        prompt=prompt,
        prior=sum(bool(r.get("answer")) for r in selected.values()),
    )


def received(db, project, dispatch, scope, latest, key):
    """An old answer or unrelated change isn't a reply to this dispatch. The newest edit wins."""
    if latest["revision"] <= scope["revision"]:
        return False
    for version in db.execute(
        """SELECT * FROM brief_versions WHERE project=? AND brief=? AND revision>? AND revision<=?
        ORDER BY revision DESC""",
        (project, scope["brief"], scope["revision"], latest["revision"]),
    ):
        packet = briefings.read(version)
        if packet["tag"] != scope["tag"]:
            return False
        change = packet.get("change", {})
        if key not in change.get("keys", []):
            continue
        return any(
            ref.get("dispatch") == dispatch and ref.get("label") == scope["code"] + "-" + key
            for item in change.get("sources", [])
            if item["key"] == key
            for ref in item["refs"]
        )
    return False

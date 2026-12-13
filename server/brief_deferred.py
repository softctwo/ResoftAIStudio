"""Manage explicit exceptions for mixed *valid* multi-scene role files.

The Excel reader, file integrity and answer validation must succeed for the whole file.
No answer text from an ineligible outline is included in a decision or an export.
"""

from . import mapping_excel, standards
from .reconciliation import required


def request(body, files):
    hashes = body.get("separate", [])
    available = {msg["sha"] for msg, data in files if data is not None}
    if (
        not isinstance(hashes, list)
        or len(hashes) > len(available)
        or any(not isinstance(h, str) or h not in available for h in hashes)
        or len(set(hashes)) != len(hashes)
    ):
        raise ValueError("请按本批文件核对分开回收范围")
    return set(hashes)


def decide(file, items, requested):
    """Default to no entries for the file, even if the same brief is usable in a different file."""
    pauses = file.get("pauses")
    if not pauses:
        return items
    if items and file["sha"] in requested:
        file["separate"] = True
        requested.remove(file["sha"])
        return items
    one = pauses[0]
    lead = f"第 {one['lines'][0]['line']} 行 · {one['code']} {one['reason']}"
    file["error"] = lead + ("，本表暂停，可按场次分开核对" if items else "，已填各场均暂停，请逐场核实")
    return []


def validate(body, review):
    if not review["stats"].get("deferred"):
        return None
    if body.get("confirmDeferred") is not True:
        raise ValueError("请确认暂缓场次和原件行号")
    reason = required(body.get("deferNote"), 220, "请填写暂缓处理依据")
    if len(reason) < 4:
        raise ValueError("请填写暂缓处理依据，至少 4 字")
    return reason


def download(receipt, body):
    r, data = receipt["record"], receipt["detail"]
    if body.get("digest") != r["digest"]:
        raise ValueError("回收记录已变化，请重新打开")
    if not data.get("deferNote"):
        raise ValueError("本次没有分开回收的暂缓题")
    info = [
        ["项目内部 · 访谈回收", "核对内容"],
        ["回收编号", r["id"]],
        ["回收摘要", r["digest"]],
        ["操作人", r["actor"]],
        ["分开处理依据", data["deferNote"]],
        ["暂缓行数", str(data["stats"]["deferred"])],
        [
            "使用说明",
            "保留受访人提交的原件。可按文件 SHA-256、原表行号和场次题号逐项核对。仅列本次分开回收时暂缓的行，不含整表跳过或未勾选的候选。",
        ],
        ["时点", "状态取自本次回收。后续处理请查看分发记录和提纲最新版。原题变化时需重新发放。"],
    ]
    rows = [
        [
            "文件序号",
            "岗位答复行号",
            "场次题号",
            "发放岗位",
            "暂停原因",
            "原题版本",
            "当时版本",
            "访谈标题",
            "分发编号",
            "文件 SHA-256",
            "原提纲版 ID",
            "当时提纲版 ID",
        ]
    ]
    for f in data["files"]:
        if not f.get("separate"):
            continue
        for scope in f["pauses"]:
            for item in scope["lines"]:
                rows.append(
                    [
                        str(f["index"]),
                        str(item["line"]),
                        item["label"],
                        f["role"],
                        scope["reason"],
                        f"R{scope['base']}",
                        f"R{scope['revision']}",
                        scope["title"],
                        f["dispatch"],
                        f["sha"],
                        scope["issued"],
                        scope["id"],
                    ]
                )
    if len(rows) - 1 != data["stats"]["deferred"]:
        raise ValueError("暂缓行数与回收记录不符")
    book = [
        dict(name="说明", rows=info, widths=[24, 96], freeze="B2", headerRow=1),
        dict(
            name="暂缓核实",
            rows=rows,
            widths=[12, 17, 18, 20, 19, 14, 14, 40, 36, 68, 36, 36],
            freeze="D2",
            headerRow=1,
        ),
    ]
    return standards.download(mapping_excel.write_workbook(book), "RegPilot-Deferred-" + r["id"][:10])

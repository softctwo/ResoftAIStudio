"""A narrow, revision-bound questionnaire for the business team.

The return channel imports new attributed statements. It never writes an ETL
field or marks a decision reviewed. A workbook identifier is a correlation key,
not proof of who wrote an answer.
"""

from __future__ import annotations

import hashlib
import re
from . import mapping_excel, meeting_context, meeting_export, standards
from .reconciliation import required

HEADER = ["目标字段", "中文名", "待确认问题", "业务答复", "答复人", "确认日期", "依据编号", "核对标识"]


def questions(packet):
    r = packet["record"]
    rows = {}
    for field, pick in zip(packet["analysis"]["fields"], packet["plan"]["picks"]):
        if pick["action"] != "待追问":
            continue
        tag = r["id"] + "-" + field["id"]
        rows[tag] = [field["field"], field["name"], pick["note"]]
    if not rows:
        raise ValueError("此版本没有待追问字段")
    return rows


def download(packet):
    r = packet["record"]
    items = questions(packet)
    rows = [[*row, "", "", "", "", k] for k, row in items.items()]
    sheets = [
        meeting_export.sheet("业务答复", HEADER, rows, [25, 21, 54, 60, 18, 19, 26, 42], "D2"),
        meeting_export.sheet(
            "填写说明",
            ["事项", "说明"],
            [
                ["访谈编号", r["id"]],
                ["核对摘要", r["digest"]],
                ["目标接口", r["tab"]],
                ["适用范围", "仅限获授权的业务与实施人员。勿填个人信息、客户明细、账号或凭据。"],
                ["填写区域", "仅填业务答复、答复人、确认日期和依据编号。可逐步答复，未处理行四列全部留空。"],
                ["业务答复", "尽量注明物理源表、字段、加工方式及例外。没有结论时明确写待确认。"],
                ["填写举例", "取自 ODS_ACCOUNT.BOOK_FEN，分转元。"],
                ["日期", "按 YYYY-MM-DD 填写确认日期，依据可为内部确认单号或会议编号。"],
                [
                    "回收方式",
                    "保留完整行和核对标识，按纯值保存 XLSX。交回后由实施人员核实身份和依据，再进入新一轮访谈。",
                ],
            ],
            [21, 105],
        ),
    ]
    return standards.download(
        mapping_excel.write_workbook(sheets), f"RegPilot-Questions-{r['series'][:8]}-R{r['revision']}"
    )


def read(packet, body):
    r = packet["record"]
    if r["id"] != packet["history"][0]["id"] or r["state"] == "待复核":
        raise ValueError("请在可编辑的最新修订中回收追问答复")
    base = questions(packet)
    book = mapping_excel.read_workbook(body.get("name"), body.get("encoded"))
    if (
        mapping_excel._WARNING_FORMULAS in book["warnings"]
        or mapping_excel._WARNING_LINKS in book["warnings"]
    ):
        raise ValueError("请去除公式与外部链接，按纯值回收")
    sheets = {s["name"]: s for s in book["sheets"]}
    if set(sheets) != {"业务答复", "填写说明"} or any(
        s.get("hidden") or s.get("merges") for s in sheets.values()
    ):
        raise ValueError("请保留追问表原有的两张工作表和结构")
    intro = sheets["填写说明"]["rows"]
    if len(intro) < 3 or intro[1][:2] != ["访谈编号", r["id"]] or intro[2][:2] != ["核对摘要", r["digest"]]:
        raise ValueError("追问表不属于当前访谈版本，请使用当前修订的文件")
    data = sheets["业务答复"]["rows"]
    if not data or data[0][:8] != HEADER:
        raise ValueError("追问表列名或顺序发生变化")
    seen = set()
    entries = []
    for i, row in enumerate(data[1:], 2):
        if not any(row):
            continue
        line = f"业务答复第 {i} 行 · "
        code = row[7] if len(row) > 7 else ""
        if code not in base or code in seen or row[:3] != base[code] or any(row[8:]):
            raise ValueError(line + "标识重复、原问题发生变化或添加了无关内容")
        seen.add(code)
        values = [x.strip() for x in row[3:7]]
        if not any(values):
            continue
        try:
            answer, author, day, ref = [
                required(v, n, "请填写答复、答复人、日期、依据编号，使用单行文本")
                for v, n in zip(values, [800, 40, 10, 80])
            ]
            if any(not v.isprintable() or v.startswith("=") for v in values):
                raise ValueError("请使用纯文本")
            meeting_context.date(day)
            if day < r["day"]:
                raise ValueError("确认日期不能早于本轮访谈日期")
            if re.search(r"[：:；;。]", author + ref):
                raise ValueError("答复人及依据编号不得带语句分隔符")
        except ValueError as exc:
            raise ValueError(line + str(exc)) from None
        field, label, question = base[code]
        # Question and free-form evidence stay out of the extraction clause.
        # The human still has to decide whether the statement resolves it.
        statement = f"补访答复：{field} {answer}"
        entries.append(
            dict(
                line=i,
                field=field,
                label=label,
                question=question,
                answer=answer,
                author=author,
                day=day,
                ref=ref,
                statement=statement,
            )
        )
    if set(base) != seen:
        raise ValueError("追问表出现缺行，请保留未答复的问题")
    if not entries:
        raise ValueError("文件中尚未填写业务答复")
    digest = hashlib.sha256(mapping_excel._decode_file(body["encoded"], 16 * 1024 * 1024)).hexdigest()
    return dict(answers=entries, digest=digest, id=r["id"], remaining=len(base) - len(entries))

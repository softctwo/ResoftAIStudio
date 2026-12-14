"""Fictional reporting clauses and three linked correction rounds for a conditional prohibition."""

from __future__ import annotations
import csv
import io

TEXT = """第一条 记录号不得为空且唯一。
第二条 客户类别只能为01、02、03。
第三条 业务状态只能为A、B。
第四条 授权标志只能为Y、N。
第五条 当客户类别为“01”或“02”且业务状态为“A”时，机构识别码应为空，但授权标志为“Y”的除外。
第六条 当客户类别为“03”时，机构识别码必填。
第七条 旧标识不得填报。
第八条 备注可不填报。"""
FIELDS = [
    ("记录号", "VARCHAR(12)"),
    ("客户类别", "CHAR(2)"),
    ("业务状态", "CHAR(1)"),
    ("授权标志", "CHAR(1)"),
    ("机构识别码", "VARCHAR(18)"),
    ("旧标识", "VARCHAR(18)"),
    ("备注", "VARCHAR(64)"),
]


def sample(stage):
    if type(stage) is not int or stage not in (1, 2, 3):
        raise ValueError("请选择演练轮次")
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow([k for k, _ in FIELDS])
    rows = [
        ["0001", "01", "A", "N", "", "", ""],
        ["0002", "02", "A", "N", "", "", ""],
        ["0003", "02", "A", "N", "", "", ""],
        ["0004", "01", "A", "N", "", "", ""],
        ["0005", "03", "A", "N", "ORG05", "", ""],
        ["0006", "01", "A", "N", "", "", ""],
        ["0007", "01", "A", "Y", "ORG07", "", "授权样本"],
        ["0008", "01", "B", "N", "ORG08", "", ""],
        ["0009", "02", "A", "N", "", "", "普通样本"],
        ["0010", "03", "A", "N", "ORG10", "", ""],
    ]
    if stage < 3:
        rows[0][4] = "0"
        rows[1][4] = " "
    if stage == 1:
        rows[2][5] = "NULL"
        rows[3][4] = "ORG04"
        rows[4][4] = ""
        rows[5][3] = " Y"
    if stage == 2:
        # Two findings disappear only because the records changed scope.
        rows[0][2] = "B"
        rows[1][3] = "Y"
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")

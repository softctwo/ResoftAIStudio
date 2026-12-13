"""Compare proposed field and operation against hand-labelled, synthetic dialogue. No real interviews."""

from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import meeting_notes, meeting_sample, meetings

BASE = meeting_sample.sample(0, "2026-11-30")
FIELDS = [
    dict(
        rule="",
        aux=False,
        field=k,
        name=name,
        type=t,
        key=key,
        required=req,
        domain="",
        prior=[""] * 11,
        id=str(i),
    )
    for i, (k, name, t, key, req) in enumerate(BASE["table"]["fields"])
]
COLS = [
    dict(field=k, name=name, type=t, key=key, nullable=n, domain="")
    for k, name, t, n, key in BASE["source"]["columns"]
]

# target position, expectation and verbatim dialogue
DIRECT = [
    (0, "NOTE_NO", "直取", "借据编号取自 NOTE_NO，原样报送。"),
    (1, "BRANCH_ID", "去空格", "机构号取自 BRANCH_ID，去掉首尾空格。"),
    (2, "PRIN_FEN", "分转元", "本金余额取自 ODS_LOAN.PRIN_FEN，按分转元。"),
    (3, "CURRENCY", "转大写", "币种取自 CURRENCY，转大写。"),
    (4, "", "当期日期", "数据日期使用报告日。"),
]
PAIRS = [
    (0, "NOTE_NO", "直取", "问：借据编号怎么取？\n答：取 ODS_LOAN.NOTE_NO，原样报送。"),
    (1, "BRANCH_ID", "去空格", "访谈人：机构号对应哪个字段？\n科技部：取自 BRANCH_ID，去首尾空格。"),
    (2, "PRIN_FEN", "分转元", "Q: 本金余额（元）从哪里取数？\nA: PRIN_FEN，源单位是分，报送时除以100。"),
    (3, "CURRENCY", "转大写", "实施：币种的物理来源和处理方式？\n业务确认：用 CURRENCY，统一转为大写。"),
    (4, "", "当期日期", "问：AS_OF 要填什么？\n业务：使用报告日。"),
    (0, "NOTE_NO", "直取", "Q1：LOAN_ID 对应的物理列？\nA1：NOTE_NO，保持原值。"),
    (1, "BRANCH_ID", "去空格", "请问机构号怎么填？\n答复：取 ODS_LOAN.BRANCH_ID，去除两端空格。"),
    (2, "PRIN_FEN", "分转元", "需求组：BALANCE 的取值口径是什么？\n数据组：ODS_LOAN.PRIN_FEN，分转元。"),
    (3, "CURRENCY", "转大写", "问：币种如何加工？ 答：CURRENCY，转大写。"),
    (4, "", "当期日期", "调研：数据日期怎么确定？\n报送岗：使用报告日。"),
    (0, "NOTE_NO", "直取", "问题 3：借据编号应当如何填写？\n回答 3：NOTE_NO 直接报送。"),
    (1, "BRANCH_ID", "去空格", "问：ORG_NO 从哪个字段来？\n答：BRANCH_ID，trim。"),
    (2, "PRIN_FEN", "分转元", "问：本金余额（元）的计量单位和取数依据？\n答：PRIN_FEN 取值后除以 100。"),
    (3, "CURRENCY", "转大写", "业务分析师：CCY 取自哪列？\nIT：从 ODS_LOAN.CURRENCY 取，转为大写。"),
    (4, "", "当期日期", "问：数据日期的取数依据是什么？\n答：取报告日期。"),
]
HOLD = [
    (0, "问：借据编号怎么取？\n答：NOTE_NO，也可能是 BRANCH_ID，直取。"),
    (0, "问：借据编号怎么取？\n答：先取 NOTE_NO，空了就取 CURRENCY，直取。"),
    (0, "问：借据编号怎么取？\n答：NOTE_NO 或另一个字段，直取。"),
    (0, "问：借据编号怎么取？\n答：TMP.NOTE_NO，原样取值。"),
    (0, "问：借据编号怎么取？\n答：NOTE_NO，手工调数后按原样报送。"),
    (0, "问：借据编号怎么取？\n问：机构号呢？\n答：取 BRANCH_ID，直取。"),
    (0, "问：借据编号怎么取？\n答：机构号取自 BRANCH_ID，原样报送。"),
    (0, "Q1：借据编号怎么取？\nA2：NOTE_NO，直取。"),
    (0, "问：借据编号和机构号的对应字段？\n答：都是 NOTE_NO，直取。"),
    (0, "问：借据编号怎么取？\n答：没确定是否要取 NOTE_NO，直取。"),
    (0, "问：借据编号按哪条取？\n答：NOTE_NO，直取。\n答：BRANCH_ID，直取。"),
    (0, "问：借据编号要不要补录？\n答：NOTE_NO，直取。"),
    (0, "问：借据编号怎么取？\n答：NOTE_NO，直取。外币还要另处理。"),
    (0, "问：借据编号怎么取？\n答：NOTE_NO，直取。\n业务：借据编号取 BRANCH_ID，直取。"),
    (1, "问：机构号怎么取？\n答：取错了，撤回 BRANCH_ID，原样报送。"),
    (1, "机构号取自 BRANCH_ID，原样报送，仅适用于本部。"),
    (1, "机构号取自 BRANCH_ID，直取，如果为空就填 000。"),
    (2, "问：本金余额怎么取？\n答：取 PRIN_FEN，除以 1000。"),
    (2, "本金余额取自 PRIN_FEN，除以100.5。"),
    (2, "本金余额取自 PRIN_FEN，除以100后乘以2。"),
    (2, "本金余额取自 PRIN_FEN，除以100，负值改正。"),
    (2, "本金余额取自 PRIN_FEN，除以100。零余额不报。"),
    (2, "本金余额取自 PRIN_FEN，除以100，不足一元时舍去。"),
    (3, "问：币种是系统取数吗？\n答：先照旧，CURRENCY 直取，后续再确认。"),
    (3, "问：币种怎么取？\n答：CURRENCY，转大写，部分人工调整。"),
    (3, "币种取自 CURRENCY 或 OTHER_FIELD，原样报送。"),
    (4, "问：数据日期怎么填？\n答：不能使用报告日。"),
    (5, "问：线下调整额怎么取？\n答：来自手工台帐。MANUAL_AMT 原样报送。"),
]


def draft(lines, i):
    insights = meeting_notes.read_fields(lines.splitlines(), FIELDS, COLS, "ODS_LOAN")[0]
    entry = meetings.opening(
        dict(
            columns=COLS,
            fields=[f | dict(suggestion=s) for f, s in zip(FIELDS, insights)],
            topics={},
            predicate="",
            target=dict(predicate=""),
        )
    )["picks"][i]
    if entry["action"] == "待追问":
        return None
    return entry["field"], entry["rule"]


def main():
    misses = 0
    for name, records in [
        ("单段", DIRECT),
        ("问答", PAIRS),
        ("需追问", [(i, None, None, t) for i, t in HOLD]),
    ]:
        failed = []
        for j, (i, k, r, text) in enumerate(records, 1):
            prediction = draft(text, i)
            if prediction != ((k, r) if r else None):
                failed.append((j, prediction))
        print(name, len(records) - len(failed), "/", len(records), "未符合", failed)
        misses += len(failed)
    return int(misses != 0)


if __name__ == "__main__":
    raise SystemExit(main())

"""Role-specific questionnaires with versioned identities and explicit conflict handling."""

from __future__ import annotations
from hashlib import sha256
from . import (
    brief_questions as questions,
    interviews,
    mapping_excel as xls,
    meeting_context,
    standards,
    standard_spec as spec,
)
from .reconciliation import required

HEADER = [
    "题号",
    "核实对象",
    "核实事项",
    "访谈问题",
    "回复状态",
    "答复原文",
    "答复人",
    "答复日期",
    "依据编号",
    "核对标识",
]
INTRO = "填表说明"
FORM = "会前答复"
GUIDE = "核验提示"
ALL = "全部岗位"
FIELDS = ("status", "answer", "author", "day", "basis")


def parse(raw):
    if not isinstance(raw, dict):
        raise ValueError("答复格式无效")
    v = {
        k: required(raw.get(k), cap, "请填写状态、答复原文、答复人、日期与依据编号")
        for k, cap in zip(FIELDS, [10, 800, 40, 10, 100], strict=True)
    }
    if v["status"] not in ("已答复", "需补证") or any(not x.isprintable() for x in v.values()):
        raise ValueError("回复状态限已答复或需补证，各项请用单行纯文本")
    if len(v["answer"]) < 2 or len(v["basis"]) < 2 or v["answer"].startswith("〔答复记录〕"):
        raise ValueError("答复内容及依据编号至少 2 字，不得使用答复记录标记")
    if meeting_context.date(v["day"]) > interviews._today():
        raise ValueError("答复日期不得晚于今日")
    return v | dict(resolved=v["status"] == "已答复")


def sheets(row, packet, role):
    if role not in (ALL, *questions.ROLES):
        raise ValueError("请选择有效的访谈岗位")
    cards = [c for c in packet["cards"] if c["role"] == role or role == ALL]
    if not cards:
        raise ValueError("该岗位没有访谈问题")
    intro = [
        ["项目内部 · 发放前核实接收范围", "说明"],
        ["发放版本", row["id"]],
        ["版本摘要", row["digest"]],
        ["负责岗位", role],
        ["核实对象", packet["table"] + " · " + packet["name"]],
        ["访谈日", packet["source"]["day"]],
        ["填写范围", "仅填写「会前答复」E 至 I 列。每题五格全填，未处理的整行留空。不要删除行或修改题号。"],
        [
            "答复原文",
            "字段请写明实际来源、正式字段名、加工与例外。筛选条件写单独的表达式，关联关系写清两侧键、唯一性和未命中处理。",
        ],
        [
            "答复日期",
            "请使用 YYYY-MM-DD。依据只写会议记录、业务确认或变更单编号。需补证的内容不会进入可提取原话。",
        ],
        [
            "材料边界",
            "仅用于授权范围内访谈。请勿填写个人信息、明细记录、凭据或未授权数据。保持纯文本，不要添加公式或外部链接。",
        ],
        [
            "回收",
            "每个岗位可以分次答复。重复回收无变化时跳过，已有不同答复时请逐项核实。编号用于定位，不能证明答复人身份。",
        ],
    ]
    form = [HEADER]
    guide = [["题号", "优先级", "负责岗位", "接口字段或关系", "目标类型", "要求", "建议核验样例"]]
    for c in cards:
        key = c["keyId"]
        ident = spec.digest([row["digest"], role, key])
        label = " · ".join([c["kind"], c["label"], *([c["field"]] if c["kind"] == questions.FIELD else [])])
        if c.get("defect"):
            label = f"第 {c['row']} 行 · {c['fieldId']} · {c['label']} · {c['field'] or '未命名'}"
        form.append([key, c["role"], label, c["question"], "", "", "", "", "", ident])
        needs = ("主键 / " if c.get("key") else "") + {"Y": "必填", "C": "条件必填", "N": "可空"}.get(
            c.get("required"), ""
        )
        guide.append(
            [key, c["priority"], c["role"], c["field"] or c["label"], c.get("dtype", ""), needs, c["sample"]]
        )
    return [
        dict(name=INTRO, rows=intro, headerRow=1, widths=[30, 97], freeze="B2"),
        dict(
            name=FORM,
            rows=form,
            headerRow=1,
            entry="brief",
            widths=[11, 17, 32, 65, 16, 57, 16, 17, 25, 42],
            freeze="C2",
        ),
        dict(name=GUIDE, rows=guide, headerRow=1, widths=[12, 13, 19, 35, 22, 21, 61], freeze="B2"),
    ]


def download(row, packet, role):
    return standards.download(
        xls.write_workbook(sheets(row, packet, role)),
        f"RegPilot-Interview-Prep-{row['brief'][:8]}-R{row['revision']}",
    )


def opened(body):
    file = body.get("file")
    if not isinstance(file, dict):
        raise ValueError("请选择会前答复文件")
    book = xls.read_workbook(file.get("name"), file.get("encoded"))
    # Our dropdown list produces the standard formatting warning. Formulas, links and value errors are rejected.
    if set(book["warnings"]) - {xls._WARNING_VALUES}:
        raise ValueError("答复表存在公式、链接或格式异常，请检查后以纯文本回传")
    data = {s["name"]: s["rows"] for s in book["sheets"]}
    if len(data) != len(book["sheets"]) or any(s.get("hidden") or s.get("merges") for s in book["sheets"]):
        raise ValueError("请保留发出的可见工作表和原有结构")
    return data, sha256(xls._decode_file(file["encoded"], 16 * 1024 * 1024)).hexdigest()


def validate(data):
    if set(data) != {INTRO, FORM, GUIDE}:
        raise ValueError("请保留发出的三张可见工作表和原有结构")
    if len(data[INTRO]) < 4 or any(len(row) < 2 for row in data[INTRO][:4]):
        raise ValueError("答复表缺少发放标识")


def load(body):
    data, sha = opened(body)
    validate(data)
    return data, sha


def inspect(sheet, base, packet, latest, sha):
    intro = sheet[INTRO]
    role = intro[3][1]
    expected = sheets(base, packet, role)
    if intro != expected[0]["rows"] or sheet[GUIDE] != expected[2]["rows"]:
        raise ValueError("说明或核验提示发生变化，请确认发放范围及原文件")
    items = entries(sheet[FORM], expected[1]["rows"], FORM)
    for item in items:
        prior = latest.get(item["key"])
        item["status"] = "新增" if not prior else "相同" if prior == item["incoming"] else "需核实"
        item["prior"] = prior
    return dict(
        items=items, sha=sha, role=role, fromRevision=base["revision"], total=len(expected[1]["rows"]) - 1
    )


def entries(rows, original, name):
    if not rows or rows[0] != original[0]:
        raise ValueError(f"{name}的列名或顺序发生变化")
    template = {r[0]: r for r in original[1:]}
    seen = set()
    items = []
    for i, row in enumerate(rows[1:], 2):
        if not any(row):
            continue
        key = row[0]
        line = f"{name}第 {i} 行 · "
        if key in seen or key not in template or row[:4] != template[key][:4] or row[9:] != template[key][9:]:
            raise ValueError(line + "问题、核对标识或原表范围变化")
        seen.add(key)
        if not any(str(v).strip() for v in row[4:9]):
            continue
        try:
            incoming = parse(dict(zip(FIELDS, row[4:9], strict=True)))
        except ValueError as exc:
            raise ValueError(line + str(exc)) from None
        items.append(dict(key=key, line=i, subject=row[2], incoming=incoming))
    if set(template) != seen:
        raise ValueError("请保留全部原问题，未答复行的填报区留空")
    if not items:
        raise ValueError(f"未发现答复内容，请填写「{name}」的五格")
    return items


def chosen(preview, body):
    items = {v["key"]: v for v in preview["items"] if v["status"] != "相同"}
    keys = body.get("selection")
    if (
        not isinstance(keys, list)
        or not keys
        or any(not isinstance(k, str) or k not in items for k in keys)
        or len(set(keys)) != len(keys)
    ):
        raise ValueError("请逐项核实本次回收的新增或更正内容")
    return {k: items[k]["incoming"] for k in keys}

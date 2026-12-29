"""Plan a controlled set of project documents and reusable writing briefs."""

from __future__ import annotations
import datetime as dt
import io
import re

from . import handover, knowledge, local_model, mapping_excel, requirements
from .reconciliation import required
from .workbench import checked

# Order is part of the file naming convention. Do not recycle a code or infer rules from free text.
SPECS = {
    "summary": ("01", "实施交付报告", (), "确认实施范围、尚待解决的问题和签收条件。"),
    "business": (
        "02",
        "业务需求与取数确认书",
        ("policy", "dictionary", "interview", "meeting", "mapping"),
        "结合访谈与客户字典，逐一检查口径依据、取数条件和仍待确认的字段。",
    ),
    "quality": (
        "03",
        "数据质量规则覆盖报告",
        ("policy", "rulebook", "compliance"),
        "复核发文段落、规则适用期、人工核验事项与执行范围。",
    ),
    "extract": (
        "04",
        "数据加工与联调报告",
        ("extract", "pg"),
        "核实取数版本、输入范围、联调异常与工程回执。",
    ),
    "test": (
        "05",
        "报送数据测试与回归报告",
        ("test", "compliance", "cross", "batch"),
        "分别核对测试覆盖、基准独立性和复测后仍有差异的范围。",
    ),
    "remedy": (
        "06",
        "数据差异与整改跟踪报告",
        ("delta", "diagnosis", "ledger"),
        "区分差异线索、复核意见与复测结论，明确补录的适用和退出条件。",
    ),
    "issue": ("07", "遗留问题与处置计划", (), "对未结问题逐项落实责任人、目标日期和验证条件。"),
    "release": ("08", "上线与运维移交单", ("release",), "按批准范围核对部署回执、健康检查与回退安排。"),
}
MACROS = {"交接阶段", "成果数量", "问题总数", "未结数量", "高优先级", "编制日期"}
CELL = re.compile(r"\{\{([^{}]+)\}\}")
SCHEMA = """
CREATE TABLE IF NOT EXISTS folio_drafts(
  project TEXT NOT NULL REFERENCES projects(id), member TEXT NOT NULL, version INTEGER NOT NULL,
  updated INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY(project,member)
);
"""
FORMATS = {"blue": "深蓝", "teal": "青绿", "ink": "公文黑"}
XL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TABS = ("封面设置", "分册编排")
TITLES = ["代码", "文种", "选择", "内部标题", "内部补充", "生成客户版", "客户可见说明"]
META = ["编制单位（内部）", "版次（内部）", "编制日期", "样式", "客户可见项目简称"]


def related(items, code):
    kinds = SPECS[code][2]
    return [i for i in items if i["kind"] in kinds] if kinds else items


def options(items, counts):
    rows = []
    for code, (_, name, kinds, advice) in SPECS.items():
        matches = related(items, code)
        n = len(matches)
        if code == "issue" and not counts["total"]:
            n = 0
        rows.append(
            dict(
                code=code,
                name=name,
                advice=advice,
                kinds=kinds,
                amount=n,
                attention=sum(1 for v in matches if v["blocks"] or v["warnings"])
                if code != "issue"
                else counts["open"],
            )
        )
    return rows


def advise(items, counts, model):
    board = options(items, counts)
    suggested = [v for v in board if v["amount"] and v["code"] != "summary"]
    priority = max(suggested, key=lambda v: v["attention"], default=board[0])
    mode = "按所选成果和遗留情况编排"
    if model and len(suggested) > 1:
        pool = [dict(文种=v["name"], 涉及成果=v["amount"], 待核实=v["attention"]) for v in suggested]
        try:
            key = local_model._generate(
                "为监管报送实施项目编排交付文档。从给定文种中选择最需先核实的一个。重视未决口径、高优先级问题和未验证的差异。",
                dict(候选=pool, 未结=counts["open"], 高优先级=counts["high"]),
                {"priority": {"type": "string", "enum": [v["name"] for v in suggested]}},
                64,
            )["priority"]
            priority = next(x for x in suggested if x["name"] == key)
            mode = local_model.status()["model"] + " · 本地建议"
        except (ValueError, KeyError, StopIteration, OSError, RuntimeError, TypeError):
            mode = "本机模型未返回有效文种，已按现有依据编排"
    return dict(mode=mode, priority=priority["code"], items=board)


def validate_text(s, limit):
    s = checked(s, limit)
    if re.search(r"[\x01-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", s):
        raise ValueError("请移除文稿中的不可打印字符")
    invalid = set(CELL.findall(s)) - MACROS
    rest = CELL.sub("", s)
    if invalid or "{{" in rest or "}}" in rest:
        raise ValueError("可用占位符为 " + "、".join(sorted(MACROS)))
    return s


def profile(src):
    if (
        not isinstance(src, dict)
        or not isinstance(src.get("volumes"), list)
        or not 1 <= len(src["volumes"]) <= len(SPECS)
    ):
        raise ValueError("请选择至少一份文档")
    h = {
        k: checked(src.get(k, ""), limit)
        for k, limit in (("publisher", 80), ("edition", 30), ("day", 10), ("style", 10), ("alias", 60))
    }
    if h["style"] not in FORMATS:
        raise ValueError("请选择文档样式")
    for v in h.values():
        if any(c in v for c in "\t\r\n{}"):
            raise ValueError("封面请使用单行文本，不使用占位符")
        validate_text(v, 80)
    try:
        if dt.date.fromisoformat(h["day"]).isoformat() != h["day"]:
            raise ValueError()
    except ValueError:
        raise ValueError("请填写编制日期") from None
    required(h["edition"], 30, "请标注内部文档版次")
    choices = []
    for v in src["volumes"]:
        if not isinstance(v, dict):
            raise ValueError("请选择有效的分册")
        code = checked(v.get("code"), 20)
        if code not in SPECS or any(r["code"] == code for r in choices) or type(v.get("share")) is not bool:
            raise ValueError("请检查分册编号、重复项和对外范围")
        title = validate_text(v.get("title", ""), 80) or SPECS[code][1]
        if any(c in title for c in "\t\r\n{}"):
            raise ValueError("内部标题请使用单行文本")
        choices.append(
            dict(
                code=code,
                title=title,
                share=v["share"],
                note=validate_text(v.get("note", ""), 1600),
                outward=validate_text(v.get("outward", ""), 500),
            )
        )
    return dict(**h, volumes=choices)


def check_scope(db, info, config, source=None):
    items = info["items"] if source is None else source
    available = {v["code"] for v in options(items, info["counts"]) if v["amount"]}
    for v in config["volumes"]:
        if v["code"] not in available:
            raise ValueError(SPECS[v["code"]][1] + "缺少相关成果，请补选材料或移除此分册")
        if v["share"]:
            if info["scope"] != "client":
                raise ValueError("内部移交不生成客户分册，请取消对外选项或将交接用途改为客户摘要")
            knowledge.screen(db, config["alias"] + "\n" + v["outward"])


def text(s, info, n, day):
    counts = info["counts"]
    vals = {
        "交接阶段": info["stage"],
        "成果数量": n,
        "问题总数": counts["total"],
        "未结数量": counts["open"],
        "高优先级": counts["high"],
        "编制日期": day,
    }
    return CELL.sub(lambda x: str(vals[x[1]]), s)


def new():
    return dict(
        publisher="",
        edition="V1.0",
        day=requirements.today(),
        style="blue",
        alias="",
        volumes=[dict(code="summary", share=False, note="", outward="", title=SPECS["summary"][1])],
    )


def excel(src):
    profile_ = profile(src) if src is not None else new()
    opts = {v["code"]: v for v in profile_["volumes"]}
    values = [
        profile_["publisher"],
        profile_["edition"],
        profile_["day"],
        FORMATS[profile_["style"]],
        profile_["alias"],
    ]
    notes = [
        "仅内部页眉，留空时使用项目名称",
        "同一批文档共用一个版次",
        "YYYY-MM-DD，文本格式",
        "、".join(FORMATS.values()),
        "仅在勾选客户分册后显示，须脱敏",
    ]
    head = handover._sheet(
        TABS[0],
        ["设置项", "值", "填写说明"],
        [[a, b, c] for a, b, c in zip(META, values, notes)],
        [32, 42, 70],
    )
    rows = []
    for code, (_, title, _, _) in SPECS.items():
        x = opts.get(code, {})
        rows.append(
            [
                code,
                title,
                "是" if x else "否",
                x.get("title", title),
                x.get("note", ""),
                "是" if x.get("share") else "否",
                x.get("outward", ""),
            ]
        )
    plan = dict(
        name=TABS[1], headerRow=1, freeze="C2", rows=[TITLES, *rows], widths=[20, 36, 12, 35, 65, 20, 65]
    )
    help_ = handover._sheet(
        "编制说明",
        ["项目", "说明"],
        [
            [
                "用途",
                "仅含标题、编排和手写文本，请按项目内部材料保管。所选证据、正文表格与审批均由系统重新核实。",
            ],
            ["可选占位符", "、".join("{{" + m + "}}" for m in sorted(MACROS))],
            ["客户分册", "只在客户摘要模式生成，请核实简称和每份说明。导入模板后需在界面重新勾选客户分册。"],
            ["填写方式", "选择是或否，勿改代码和文种。选择为否的行不导入。内部标题和补充只进入内部版本。"],
        ],
        [21, 99],
    )
    raw = mapping_excel.write_workbook([head, plan, help_])
    return handover.Download(io.BytesIO(raw), len(raw), "RegPilot-Document-Plan.xlsx", XL)


def parse_excel(filename, payload):
    tabs = mapping_excel.read_workbook(filename, payload)["sheets"]
    if len(tabs) != 3 or [x["name"] for x in tabs] != [*TABS, "编制说明"]:
        raise ValueError("请选择从成套文档下载的编排模板")
    meta, vol = [s["rows"] for s in tabs[:2]]
    if len(meta) != 6 or any(len(r) < 1 for r in meta) or [r[0] for r in meta[1:]] != META:
        raise ValueError("请保留原始封面设置项")
    if len(vol) != len(SPECS) + 1 or vol[0][:7] != TITLES:
        raise ValueError("分册编排工作表格式不匹配")
    pub, ed, day, style, alias = [r[1] if len(r) > 1 else "" for r in meta[1:]]
    choices = []
    seen = set()
    reset = 0
    for row in vol[1:]:
        code, name, take, title, note, share, out = (row + [""] * 7)[:7]
        if (
            code not in SPECS
            or code in seen
            or name != SPECS[code][1]
            or take not in ("是", "否")
            or share not in ("是", "否")
        ):
            raise ValueError("请保留所有原始代码和文种，选择项填是或否")
        seen.add(code)
        if take == "是":
            choices.append(dict(code=code, title=title, note=note, share=False, outward=out))
            reset += int(share == "是")
    c = profile(
        dict(
            publisher=pub,
            edition=ed,
            day=day,
            style=next((k for k, v in FORMATS.items() if v == style), ""),
            alias=alias,
            volumes=choices,
        )
    )
    return dict(profile=c, reset=reset)

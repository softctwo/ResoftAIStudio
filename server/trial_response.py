"""Round-trip business interviews tied to an immutable, project-specific source trial."""

from __future__ import annotations
import base64
from . import (
    materials,
    mapping_excel,
    delta_scan,
    standard_spec as spec,
    source_trial_sheet as forms,
    standards,
)
from .meeting_export import sheet
from .reconciliation import required

QUESTIONS = "补访答复"
TITLE = "补访任务"
OPS = {"trialIntake", "trialQuestions", "trialRemoveReply", "trialReviewSheet"}


def short(options, g, c, r):
    ref = r["stamp"]
    col = g.get("alias", "")
    scope = [
        ["核实编号", ref],
        ["使用范围", "合成练习，仅供演练" if options["demo"] else "仅供本项目授权业务、实施和审核人员使用"],
        ["报告日", options["date"]],
        ["建议岗位", g["owner"]],
        ["场景", g["name"] + " · " + g["scene"]],
        [
            "定位",
            f"Mapping V{options['version']} · 字段映射第 {g['line']} 行 · {g['target']}（{g['label']}）",
        ],
        [
            "拟核实来源",
            g["system"]
            + " / "
            + g["table"]
            + (" · " + col + " · 组成第 " + str(g["part"]) + " 行" if col else ""),
        ],
        ["当前约定", g["rule"] + " · " + (g["where"] or "无单独筛选")],
        [
            "答复方式",
            "先独立说明业务定义，再核实原列、备选取法与反例。只填写「补访答复」的 C 至 E 列，每题说明答复、可核实的凭据位置和答复人。",
        ],
        [
            "资料范围",
            "请引用项目内凭据位置，勿填写客户姓名、证件、账号等明细。末行只填写给出的处理意见之一。",
        ],
        ["回收", "保持原表结构与核实编号，使用文本单元格，以 XLSX 返回。业务答复还需实施和复核人员核查。"],
    ]
    return [
        sheet(TITLE, ["事项", "核实说明"], scope, [19, 90]),
        sheet(
            QUESTIONS,
            ["事项", "核实内容", "业务答复", "凭据位置", "答复人", "核实标识"],
            [[k, q, "", "", "", ref] for k, q in forms.questions(g, c)],
            [19, 56, 50, 35, 18, 21],
            "C2",
        ),
    ]


def freeze(tabs):
    return spec.digest([[v["name"], v["rows"]] for v in tabs])


def parse(path):
    book = mapping_excel.read_workbook(
        "补访答复.xlsx", base64.b64encode(path.read_bytes()).decode(), visible_only=True, text_only=True
    )
    if set(book["warnings"]) - {mapping_excel._WARNING_VALUES}:
        raise ValueError("补访工作簿含公式、链接或不支持的内容，请按原表填写文本")
    pages = book["sheets"]
    if len(pages) not in (2, 4, 6) or any(p["hidden"] or p.get("merges") for p in pages):
        raise ValueError("请保持补访表的工作表数量与布局，不要隐藏、合并或另加工作表")
    if pages[1]["name"] != QUESTIONS or len(pages[1]["rows"]) != 7:
        raise ValueError("请使用原补访答复页，保留六项提问")
    answers = []
    for line, row in enumerate(pages[1]["rows"][1:], 2):
        if len(row) != 6:
            raise ValueError("请保留补访答复的六列，不要增加单元格")
        labels = ("答复", "凭据位置", "答复人")
        for v, key, size in zip(row[2:5], labels, (600, 240, 48), strict=True):
            if v.lstrip().startswith("="):
                raise ValueError(f"补访答复第 {line} 行不可使用公式")
            required(v, size, f"请填写第 {line} 行的{key}")
        answers.append(
            dict(
                line=line,
                item=row[0],
                question=row[1],
                answer=row[2].strip(),
                receipt=row[3].strip(),
                sender=row[4].strip(),
            )
        )
        row[2:5] = ["", "", ""]
    return dict(short=len(pages) == 2, template=freeze(pages), answers=answers)


def read(service, db, project, ref):
    if not isinstance(ref, dict):
        raise ValueError("缺少补访答复材料")
    doc = materials.get(db, project, ref.get("id"))
    if doc["sha"] != ref.get("sha") or not doc["name"].lower().endswith(".xlsx"):
        raise ValueError("请重新核实补访工作簿与内容摘要")
    if doc["size"] > 16 * 1024 * 1024:
        raise ValueError("补访工作簿不能超过 16 MiB")

    def verify():
        return materials.verify(service, project, doc)

    key = spec.digest(["trial-response-1", project, doc["sha"]])
    values = delta_scan.get(service, key, lambda: parse(verify()), verify)
    return values | dict(id=doc["id"], name=doc["name"], sha=doc["sha"])


def responses(reply):
    return [row[k] for row in reply["answers"] for k in ("answer", "receipt", "sender")]


def barriers(t, decision):
    change = "变更方向" if t.get("component", {}).get("action") == "direction" else "采用候选"
    if decision != change:
        return ["补访意见为「" + decision + "」，不直接变更工作簿"]
    c = t["counts"]
    part = t.get("component", {})
    from .agent_discover import unit
    from .agent_blend import NON_ADDITIVE

    source_unit = part.get("unit") or ("分" if t["rule"] == "分转元" else t["unit"])
    declared = unit(t["config"]["candidate"], t["candidate"])
    challenges = [
        (declared and declared != source_unit, "候选列标示的单位与试算取法有冲突"),
        (
            not part and NON_ADDITIVE.search(t["config"]["candidate"] + "_" + t["candidate"]),
            "候选列疑似比率、笔数或其他非金额，请人工核查",
        ),
        (not c["fixed"], "未消除已核实的偏离"),
        (c["regressed"], "试算引入新的偏离"),
        (c["still"], "仍有偏离未消除"),
        (c["outsideChanged"], "选外业务键金额有变化"),
        (c["verified"] != len(t["rows"]) or t["skipped"], "缺少独立核实或存在未覆盖的调查项"),
        (part.get("offsetGroups"), "存在原行正负变动抵消"),
        (part.get("otherMembersChanged"), "其他来源原行的贡献有变化"),
    ]
    return [why for bad, why in challenges if bad]


def link(facts, t, reply, inputs):
    options, g, c, r = inputs
    expected = short(options, g, c, r) if reply["short"] else forms.pages(facts, options, g, c, r)
    if reply["template"] != freeze(expected):
        raise ValueError(
            "补访模板、原问题、核实标识或明细已变化，请使用本次试算的原表，仅填写答复页 C 至 E 列"
        )
    decision = reply["answers"][-1]["answer"]
    choices = (["变更方向", "保留方向"] if c.get("action") == "direction" else ["采用候选", "保留原列"]) + [
        "分场景处理",
        "仍待核实",
    ]
    if decision not in choices:
        raise ValueError("请在处理意见中填写一项，限 " + "、".join(choices))
    return reply | dict(decision=decision, blockers=barriers(t, decision), result=t["config"]["result"])


def download(service, db, project, facts, proof, op):
    from . import source_trial

    if not proof.get("trialTrace"):
        raise ValueError("请将一次试算纳入调查后再发起补访")
    options, g, c, r = source_trial.rebuild(service, db, project, facts, proof, proof["form"]["trialRef"])
    if op == "trialReviewSheet":
        return forms.export(facts, options, g, c, r)
    return standards.download(
        mapping_excel.write_workbook(short(options, g, c, r)), "RegPilot-Interview-" + r["stamp"][:12]
    )


def summary(t):
    route = "、".join(t["blockers"]) or "已收齐答复，仍需调查复核和实施人员核实适用范围"
    return f"业务意见为「{t['decision']}」。" + route + "。"


def exhibits(t):
    return [
        sheet(
            "取数补访",
            [
                "来源行",
                "事项",
                "核实内容",
                "业务答复",
                "凭据位置",
                "答复人",
                "核实标识",
                "答复原件",
                "原件 SHA-256",
            ],
            [
                [
                    str(a["line"]),
                    a["item"],
                    a["question"],
                    a["answer"],
                    a["receipt"],
                    a["sender"],
                    t["result"],
                    t["name"],
                    t["sha"],
                ]
                for a in t["answers"]
            ],
            [11, 19, 47, 48, 34, 19, 23, 30, 32],
            "C2",
        )
    ]


def narrative(t):
    return [
        ("section", "取数补访答复"),
        ("p", summary(t)),
        ("meta", t["name"] + "　" + t["sha"]),
        *[
            ("item", v["item"] + "　" + v["answer"] + "　" + v["sender"] + " · " + v["receipt"])
            for v in t["answers"]
        ],
    ]

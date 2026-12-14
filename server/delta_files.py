"""Project-only Excel round trips and verification briefs for a fixed set of findings."""

from __future__ import annotations
import base64
import io

from . import delta_math, handover, mapping_excel, report, standards, standard_spec
from .meeting_export import sheet, WORD

INPUT = [
    "核查编号",
    "业务键或指标",
    "币种",
    "现象",
    "本次",
    "基准",
    "原差额",
    "独立复算底数",
    "账外应计净额",
    "口径增减",
    "历史调前值",
    "复算凭证",
    "逐笔说明",
    "原始标记",
]
COLUMNS = [*delta_math.VALUES, "receipt", "note"]


def keys(r):
    key = " / ".join(r["key"])[:1200]
    if "leftAddr" in r or "rightAddr" in r:
        key += f"  |  本次 {r.get('leftAddr', '缺失')}  /  基准 {r.get('rightAddr', '缺失')}  |  {r.get('leftTitle') or r.get('rightTitle', '')}"
    return key


def roundtrip(facts, body):
    values = delta_math.compare(facts["items"], body.get("answers", {}))["items"]
    data = {}
    for r, v in zip(facts["items"], values, strict=True):
        prefix = [
            r["ref"],
            keys(r),
            r["currency"],
            r["reason"],
            r["lv"] or "",
            r["rv"] or "",
            r["delta"] or "",
        ]
        cells = [v[k] for k in COLUMNS]
        data[r["ref"]] = prefix + cells + [standard_spec.digest([facts["stamp"], prefix, cells])]
    return data


def template(facts, body):
    run = facts["run"]
    expected = roundtrip(facts, body)
    note = [
        ["用途", "仅限项目内部回收独立复算与凭据。请勿改变左侧比对事实或用于提交报送。"],
        ["来源", f"{run['name']} · V{run['revision']} · {run['date']} · {run['grain']}"],
        ["金额口径", "统一填写对应币种的元值。分、万元等须先转换到元。不要用千分号、公式或科学计数法。"],
        ["填写范围", "只填写 H 至 M 列，可以按整行排序。不能增加、删除核查行或改变前七列及原始标记。"],
        ["空白", "空白保留原有输入。若需清除已填单元格，请在相应位置填写【清空】。"],
        [
            "独立复算底数",
            "独立来源的已入账金额，不含本表另列的台账净额和口径增减。无系统金额且有凭据时明确填 0。",
        ],
        ["账外应计净额", "已核实且未计入底数的手工台账项目净额。缺失记录不能直接当作 0。"],
        ["口径增减", "为了还原同一时点及口径而有凭据的加减项，扣减项填负数。"],
        ["历史调前值", "如有调整，填当期提交前的未调整数。缺少调前资料时留空，不从差额反推。"],
        ["凭据", "填复算凭证编号、底稿位置及核实说明。超长数值请按文本输入，避免 Excel 自动舍入。"],
        ["范围摘要", facts["stamp"]],
    ]
    if any(r.get("amountBlocked") for r in facts["items"]):
        note.insert(
            3,
            [
                "不可比报文",
                "无主金额、币种不符、键或金额无效的行请保留 H 到 K 列为空，仅补充 L、M 凭据和说明。",
            ],
        )
    tabs = [
        sheet(
            "逐笔核实",
            INPUT,
            list(expected.values()),
            [25, 34, 12, 18, 19, 19, 19, 21, 20, 16, 18, 38, 48, 22],
            "C2",
        ),
        sheet("填写说明", ["项目", "要求"], note, [24, 94]),
    ]
    return standards.download(mapping_excel.write_workbook(tabs), "RegPilot-Inquiry-" + facts["stamp"][:10])


def parse(facts, body):
    data = roundtrip(facts, body)
    book = mapping_excel.read_workbook("核实.xlsx", body.get("data"))
    if book["warnings"]:
        raise ValueError("回填表含公式、外部链接或不支持的内容，请保留原模板并仅填写实际值")
    sheets = {s["name"]: s for s in book["sheets"]}
    if set(sheets) != {"逐笔核实", "填写说明"} or any(s["hidden"] for s in sheets.values()):
        raise ValueError("核查模板工作表缺失或存在额外、隐藏的工作表")
    tab = sheets["逐笔核实"]
    rows = tab["rows"]
    if not rows or rows[0] != INPUT or tab.get("merges"):
        raise ValueError("逐笔核实表头或合并区域有变化，请使用原模板")
    answers = {}
    changed = []
    for n, r in enumerate(rows[1:], 2):
        if not any(r):
            continue
        ref = r[0]
        if ref not in data or ref in answers:
            raise ValueError(f"第 {n} 行编号不属于本次调查或出现重复")
        expected = data[ref]
        if r[:7] != expected[:7] or r[-1] != expected[-1]:
            raise ValueError(f"第 {n} 行原始记录或当前输入已变动，请重新下载模板")
        v = {}
        for j, k in enumerate(COLUMNS, 7):
            v[k] = "" if r[j].strip() == "【清空】" else r[j].strip() or expected[j]
            if v[k] != expected[j]:
                changed.append(dict(ref=ref, label=INPUT[j], old=expected[j], value=v[k], line=n))
        answers[ref] = v
    if set(data) != set(answers):
        raise ValueError("回填遗漏了原调查行，请逐项保留")
    delta_math.compare(facts["items"], answers)
    return dict(answers=answers, changed=changed)


def decisions(d):
    """Only include decisions for the selected submission, up to the requested revision."""
    current = []
    for h in d["history"]:
        if h["revision"] > d["revision"]:
            continue
        if h["op"] in {"submit", "save"}:
            break
        title = {
            "approve": "复核记录",
            "verify": "验证记录",
            "reject": "退回意见",
            "void": "作废记录",
            "withdraw": "撤回记录",
        }.get(h["op"])
        if title:
            current.append(
                [
                    title,
                    f"R{h['revision']}　" + "　".join(filter(None, (h["actor"], h["note"], h["receipt"]))),
                ]
            )
    return current[::-1]


def overview(name, d):
    run = d["facts"]["run"]
    form = d["proof"]["form"]
    event = next(v for v in d["history"] if v["revision"] == d["revision"])
    return [
        ["所属项目", name],
        ["使用范围", "项目内部 · 含客户核实依据" + (" · 合成演练" if run["demo"] else "")],
        ["调查主题", form["title"]],
        ["核对批次", run["name"] + f" · V{run['revision']} · {run['date']}"],
        ["类型", run["scheme"] + " · " + run["grain"]],
        ["调查状态", f"第 {event['revision']} 版 · {event['state']}"],
        ["本版经办", event["actor"] + " · " + handover._when(event["created"])],
        ["归因", " / ".join(form["causes"]) or "证据待补"],
        ["编制时调整核查", form["risk"]],
        ["责任与计划", form["owner"] + "　" + form["due"]],
        ["核实结论与影响", form["finding"]],
        ["调整说明", form["adjustment"]],
        ["审批凭据", form["approval"]],
        ["编制时待核线索", form["riskNote"]],
        ["处置措施", form["action"]],
        ["补录与防重", form["control"]],
        ["验证路径", form["route"]],
        ["复测条件", form["retest"]],
        ["调查版本 SHA-256", event["digest"]],
        ["批次 SHA-256", run["sha"]],
        ["本次材料", run["docs"]["left"]["name"] + " / " + run["docs"]["left"]["sha"]],
        ["基准材料", run["docs"]["right"]["name"] + " / " + run["docs"]["right"]["sha"]],
        [
            "报告说明",
            "表样以原格为准，多个指标可能重叠，不跨格加总。不能仅凭差异判断历史错误或人为动机。"
            if run.get("matrix")
            else "数值按本次减基准计算，按币种分别合计，不能由差额直接推断历史错误、人为动机或授权情况。",
        ],
    ]


def grouped(d):
    return [
        [
            g["currency"] or "未标注",
            g["counts"]["rows"],
            g["counts"]["matched"],
            g["counts"]["balanced"],
            *[g["totals"][k] for k in ("net", "gross", "covered", "current", "past", "manual")],
        ]
        for g in d["proof"]["math"]["groups"]
    ]


def workbook(name, d):
    proof = d["proof"]
    later = d.get("verification", {}).get("later")
    rows = []
    for r, v in zip(d["facts"]["items"], proof["math"]["items"], strict=True):
        rows.append(
            [
                r["ref"],
                keys(r),
                r["currency"],
                r["reason"],
                " / ".join(r["tags"]),
                r["lc"],
                r["rc"],
                r.get("leftAddr", r["ll"]),
                r.get("rightAddr", r["rl"]),
                r["lv"],
                r["rv"],
                r["delta"],
                *(
                    v[k]
                    for k in (
                        "base",
                        "ledger",
                        "scope",
                        "before",
                        "expected",
                        "current",
                        "past",
                        "manual",
                        "residual",
                    )
                ),
                "已分解" if v["balanced"] else "待核实",
                v["receipt"],
                v["note"],
                " / ".join(v["signals"]),
            ]
        )
    tabs = [
        handover._sheet("调查说明", ["项目", "内容"], overview(name, d) + decisions(d), [27, 100]),
        handover._sheet(
            "分币种复算",
            [
                "币种",
                "记录",
                "可比",
                "已分解",
                "净差额",
                "绝对差额合计",
                "已分解差额",
                "本次偏离",
                "基准偏离",
                "调整影响",
            ],
            grouped(d),
            [16, 12, 12, 12] + [22] * 6,
        ),
        handover._sheet(
            "逐笔依据",
            [
                "编号",
                "业务键或指标",
                "币种",
                "现象",
                "标签",
                "本次笔数",
                "基准笔数",
                "本次原格" if d["facts"]["run"].get("matrix") else "本次首行",
                "基准原格" if d["facts"]["run"].get("matrix") else "基准首行",
                "本次",
                "基准",
                "原差额",
                "底数",
                "账外净额",
                "口径增减",
                "调前",
                "独立复算",
                "本次偏离",
                "基准偏离",
                "调整影响",
                "尚未分解",
                "分解状态",
                "复算凭证",
                "说明",
                "排查信号",
            ],
            rows,
            [24, 36, 12, 18, 40] + [19] * 17 + [38, 42, 58],
        ),
        handover._sheet(
            "证据索引",
            ["类别", "凭证号或位置", "说明", "材料", "SHA-256"],
            [
                [v["kind"], v["reference"], v["note"], v.get("name", ""), v.get("sha", "")]
                for v in proof["form"]["references"]
            ],
            [18, 40, 50, 40, 75],
        ),
        handover._sheet(
            "调查过程",
            ["版本", "日期", "处理人", "状态", "意见", "凭据", "版本摘要"],
            [
                [
                    v["revision"],
                    handover._when(v["created"]),
                    v["actor"],
                    v["state"],
                    v["note"],
                    v["receipt"],
                    v["digest"],
                ]
                for v in d["history"]
                if v["revision"] <= d["revision"]
            ],
            [10, 24, 18, 18, 60, 48, 75],
        ),
        handover._sheet(
            "关联工单",
            ["编号", "现象", "关联项数"],
            [[v["id"], v["reason"], v["count"]] for v in d["facts"]["links"]],
            [42, 32, 14],
        ),
    ]
    if "quality" in d["facts"]["run"]:
        from .delta_quality_files import exhibits as quality_exhibits

        tabs.extend(quality_exhibits(d["facts"], later))
    if later and later["items"]:
        tabs.append(
            handover._sheet(
                "验证时复测",
                ["版本", "调查项", "状态", "现象", "本次", "基准", "差额", "复测摘要"],
                [
                    [
                        later["revision"],
                        v["ref"],
                        v["state"],
                        v["reason"],
                        v["lv"],
                        v["rv"],
                        v["delta"],
                        later["sha"],
                    ]
                    for v in later["items"]
                ],
                [9, 24, 18, 18, 21, 21, 21, 75],
            )
        )
    if "coverage" in proof:
        from .delta_parts_files import exhibits

        tabs.extend(exhibits(d["facts"], proof))
    if proof.get("matches"):
        from .delta_lookup_files import exhibits as source_exhibits

        tabs.extend(source_exhibits(d["facts"], proof["matches"]))
    if proof.get("trialTrace"):
        from .source_trial_sheet import exhibits as trial_exhibits

        tabs.extend(trial_exhibits(proof["trialTrace"]))
    if proof.get("replyTrace"):
        from . import trial_response

        tabs.extend(trial_response.exhibits(proof["replyTrace"]))
    if d.get("trialApproval") or d.get("trialEdition"):
        from . import trial_transfer

        tabs.append(handover._sheet("补访转版", ["事项", "核实记录"], trial_transfer.trail(d), [24, 91]))
    if proof.get("mapTrace"):
        from .delta_mapping_files import exhibits as mapping_exhibits

        tabs.extend(mapping_exhibits(proof["mapTrace"]))
    if proof.get("replayTrace"):
        from .delta_replay_files import exhibits as replay_exhibits

        tabs.extend(replay_exhibits(proof["replayTrace"]))
    if proof.get("fieldTrace"):
        from .delta_field_files import exhibits as field_exhibits

        tabs.extend(field_exhibits(d["facts"], proof["fieldTrace"], later))
    return mapping_excel.write_workbook(tabs)


def document(name, d):
    summary = overview(name, d)
    proof = d["proof"]
    forms = proof["form"]
    blocks = [
        ("title", "报送差异调查与整改说明"),
        ("meta", f"{name}    /    {summary[5][1]}    /    {summary[1][1]}"),
        ("p", summary[2][1]),
        ("table", (["核查事项", "说明"], summary[3:10] + decisions(d), [1900, 7700])),
        ("section", "差异范围与独立复算"),
        (
            "p",
            "表样逐指标比对，本次减基准，金额以元计。多项可能包含小计与合计，禁止跨格加总。原工作表与坐标见核实表。"
            if d["facts"]["run"].get("matrix")
            else "按本次减基准统一方向，同币种以元计。绝对差额仅合计可比项。独立复算为底数加账外净额及口径增减，调前值缺失时不单列调整影响。",
        ),
    ]

    if "coverage" in proof:
        blocks.append(("meta", summary[22][1]))

    def cell(t):
        return "—" if t is None else str(t)

    for currency, n, matched, balanced, net, gross, covered, current, past, manual in grouped(d):
        blocks.extend(
            [
                ("meta", f"{currency} · 共 {n} 项　金额可比 {matched} 项　已分解 {balanced} 项"),
                ("p", f"净差额 {cell(net)}　绝对差额合计 {cell(gross)}　已分解差额 {cell(covered)}"),
                (
                    "p",
                    f"已分解部分　　本次偏离 {cell(current)}　基准偏离 {cell(past)}　调整影响 {cell(manual)}",
                ),
            ]
        )
    if "coverage" in proof:
        from .delta_parts_files import explanation

        blocks.extend(explanation(proof))
    blocks.append(("section", "排查结果、整改与验证"))
    for k, v in summary[10:18]:
        if v:
            blocks.extend([("keep-meta", k), ("p", v)])
    if proof["missing"]:
        blocks.append(("meta", "未完成核实 · " + "、".join(proof["missing"][:12])))
    if proof["alerts"]:
        blocks.append(("keep-meta", "编制时核查提示"))
        for t in proof["alerts"]:
            blocks.append(("item", t))
    if proof.get("matches"):
        from .delta_lookup_files import explanation as source_explanation

        blocks.extend(source_explanation(proof["matches"]))
    if proof.get("trialTrace"):
        from .source_trial_sheet import narrative as trial_narrative

        blocks.extend(trial_narrative(proof["trialTrace"]))
    if proof.get("replyTrace"):
        from . import trial_response

        blocks.extend(trial_response.narrative(proof["replyTrace"]))
    if d.get("trialApproval") or d.get("trialEdition"):
        from . import trial_transfer

        blocks.append(("section", "补访转版与联调"))
        blocks.extend(("item", k + "　" + v) for k, v in trial_transfer.trail(d))
    if proof.get("mapTrace"):
        from .delta_mapping_files import narrative

        blocks.extend(narrative(proof["mapTrace"]))
    if proof.get("replayTrace"):
        from .delta_replay_files import narrative as replay_narrative

        blocks.extend(replay_narrative(proof["replayTrace"]))
    if proof.get("fieldTrace"):
        from .delta_field_files import explanation as field_explanation

        blocks.extend(field_explanation(proof["fieldTrace"]))
    if "quality" in d["facts"]["run"]:
        from .delta_quality_files import narrative as quality_narrative

        blocks.extend(quality_narrative(d["facts"], d.get("verification", {}).get("later")))
    blocks.append(("section", "引用的凭据与关联问题"))
    for ref in forms["references"]:
        if any(all(ref.get(k) == v for k, v in p["pointer"].items()) for p in proof.get("matches", [])):
            blocks.append(("meta", ref["kind"] + "　" + ref["note"] + "　" + ref["sha"]))
            continue
        blocks.append(
            (
                "item",
                "　".join(
                    filter(
                        None, (ref["kind"], ref["reference"], ref["note"], ref.get("name"), ref.get("sha"))
                    )
                ),
            )
        )
    for ticket in d["facts"]["links"]:
        blocks.append(("item", f"{ticket['reason']}　{ticket['count']} 项　工单 {ticket['id']}"))
    blocks.append(("section", "处理记录"))
    brief_from = d["revision"] - len(decisions(d))
    for h in reversed(d["history"]):
        if h["revision"] <= d["revision"]:
            if h["revision"] > brief_from or not h["receipt"] and not h["note"]:
                blocks.append(
                    ("meta", f"R{h['revision']}　{handover._when(h['created'])}　{h['actor']}　{h['state']}")
                )
                continue
            blocks.append(
                (
                    "p",
                    "　".join(
                        filter(
                            None,
                            (handover._when(h["created"]), h["actor"], h["state"], h["note"], h["receipt"]),
                        )
                    ),
                )
            )
    if later := d.get("verification", {}).get("later"):
        blocks.append(("meta", f"验证时复测 V{later['revision']} · {later['sha']}"))
    if "coverage" in proof:
        from .delta_parts_files import assignment_rows

        blocks.extend(assignment_rows(d["facts"], proof))
        blocks.extend(
            [
                ("section", "复核材料与摘要"),
                ("table", (["材料", "归档位置与 SHA-256"], summary[18:22], [2200, 7500])),
            ]
        )
    else:
        blocks.extend([("meta", k + "　" + v) for k, v in summary[18:]])
    clean = []
    for style, v in blocks:
        if style == "table":
            hdr, rows, widths = v
            clean.append((style, (hdr, [[report._text(c) for c in row] for row in rows], widths)))
        else:
            clean.append((style, report._text(v)))
    return base64.b64decode(report._docx(clean, "RegPilot    /    差异调查    /    项目内部"))


def export(name, d, op):
    title = "RegPilot-Investigation-" + d["record"]["id"][:8] + "-R" + str(d["revision"])
    if op == "excel":
        return standards.download(workbook(name, d), title)
    data = document(name, d)
    return handover.Download(io.BytesIO(data), len(data), title + ".docx", WORD)

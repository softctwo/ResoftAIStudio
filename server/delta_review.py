"""Evidence requirements, classification and independent challenge for an observed discrepancy."""

from __future__ import annotations
import re

from . import delta_math, delta_parts, materials, requirements, standard_spec
from .reconciliation import required
from .workbench import checked

CAUSES = {
    "历史报送差错": (
        "报送管理",
        "调取历史报送回执、当期制度和经核实源账。确认是否需要按授权流程更正，保留历史提交原件。",
        ["历史报送", "独立复算"],
    ),
    "系统加工逻辑": (
        "实施与研发",
        "沿 IT-Mapping 检查关联、过滤、单位和取数批次。按相同输入重放修复前后的程序。",
        ["加工依据", "独立复算"],
    ),
    "人工调整": (
        "业务与合规",
        "核对调前底稿、报送值、调整事由及审批凭据。对授权不明或考核相关线索由独立人员核查。",
        ["调整记录", "历史报送"],
    ),
    "手工台账缺口": (
        "业务数据维护",
        "核对系统覆盖边界、台账归属与单据。按业务键设计受控补录，重复录入与已入账记录须分开处理。",
        ["手工台账", "加工依据"],
    ),
    "源数据质量": (
        "源系统数据治理",
        "核查源字段、数据字典与业务事件，明确责任部门和源头修复日期。",
        ["源账或明细"],
    ),
    "统计口径差异": (
        "报送业务",
        "对照两份制度的主体、适用范围、指标定义与豁免。跨制度差异可按原口径分别复核。",
        ["制度口径"],
    ),
    "日期或版本差异": (
        "数据运维",
        "比对快照日期、抽取窗口、更新批次、汇率及版本，留存重跑回执。",
        ["加工依据"],
    ),
    "身份与维度映射": (
        "业务与实施",
        "核实业务键、机构、币种与映射版本，排除错误配对、漏关联及重复关联。",
        ["加工依据", "源账或明细"],
    ),
}
TYPES = [
    "独立复算",
    "历史报送",
    "加工依据",
    "调整记录",
    "手工台账",
    "源账或明细",
    "制度口径",
    "审批凭证",
    "核查材料",
]
ROUTES = ("同批复测", "历史更正回执", "核实例外", "更正基准复测")
RISKS = ["未涉及", "审批可核对", "审批待核实", "考核相关线索", "其他待核线索"]
SIZES = {
    "title": 120,
    "owner": 40,
    "finding": 1600,
    "action": 1400,
    "retest": 800,
    "control": 800,
    "adjustment": 800,
    "approval": 240,
    "riskNote": 600,
}
RISK = re.compile(
    r"为.{0,12}(?:满足|通过|达成|完成|达到).{0,12}(?:考核|指标)|考核压力|故意调|规避监管|人为调节|未经审批|未获授权|考核相关|倒挤|压降指标"
)


def guide():
    return dict(
        causes=[
            dict(name=name, team=team, guide=how, requires=needs)
            for name, (team, how, needs) in CAUSES.items()
        ],
        types=TYPES,
        risks=RISKS,
        routes=ROUTES,
    )


def tip(facts, math):
    marks = set()
    for row in facts["items"]:
        marks.update([row["reason"], *row["tags"]])
    result = {}

    def add(names, why):
        for name in names:
            result.setdefault(name, []).append(why)

    if facts["run"].get("quality"):
        from .delta_quality import suggest

        suggest(facts, add)
    if marks & {"主键重复", "维度差异", "主键缺失", "属性差异", "笔数差异", "分组缺失"}:
        add(["身份与维度映射", "源数据质量"], "键、属性、维度或笔数不一致，先排除错误配对")
    if "本次缺失" in marks:
        add(
            ["手工台账缺口", "系统加工逻辑", "日期或版本差异"],
            "基准有记录，本次没有。核实漏采、手工来源和取数范围",
        )
    if marks & {"疑似单位偏差", "符号相反"}:
        add(["系统加工逻辑", "统计口径差异"], "存在固定倍数或相反方向，核对转换和符号定义")
    if marks & {"金额无效", "规则未通过"}:
        add(["源数据质量", "系统加工逻辑"], "有无效金额或规则命中，复核明细和数据标准")
    if facts["run"]["sameSource"]:
        add(["日期或版本差异"], "两份输入来自同一材料与工作表，不能证明来源独立")
    if facts["run"]["scheme"] == "跨制度":
        add(["统计口径差异"], "参与两套口径的主体范围、币种和时点需要分别确认")
    elif facts["run"]["scheme"] == "历史报送" and marks & {"金额差异", "基准缺失"}:
        add(["历史报送差错", "系统加工逻辑"], "尚需取回报送回执，对同一时点独立重算，两侧均可能有误")
    for x in math["items"]:
        if x["manual"] not in (None, "0"):
            add(["人工调整"], "有调前与报送值差额，数值不能说明调整原因、审批情况或动机")
        if x["ledger"] not in ("", "0"):
            add(["手工台账缺口"], "已填账外净额，需验证其属于本期且未重复入账")
        if x["balanced"] and x["current"] != "0":
            add(["系统加工逻辑", "源数据质量"], "本次金额与填写的独立复算不一致")
        if x["balanced"] and x["past"] != "0" and facts["run"]["scheme"] == "历史报送":
            add(["历史报送差错"], "复算与基准或调前金额不一致")
    return [dict(name=n, reasons=list(dict.fromkeys(rs))) for n, rs in result.items()]


def references(service, db, project, raw, verify):
    if not isinstance(raw, list) or len(raw) > 20:
        raise ValueError("每次调查最多引用 20 份依据")
    rows = []
    for item in raw:
        if not isinstance(item, dict) or item.get("kind") not in TYPES:
            raise ValueError("无效的凭据类型")
        label = required(item.get("reference"), 200, "请填写凭证号或可供复核的文件定位")
        note = checked(item.get("note", ""), 480)
        mid = checked(item.get("material", ""), 40)
        meta = {}
        if mid:
            doc = materials.get(db, project, mid)
            if verify:
                materials.verify(service, project, doc)
            meta = {k: doc[k] for k in ("name", "sha")}
        rows.append(dict(kind=item["kind"], reference=label, note=note, material=mid, **meta))
    return rows


def inspect(service, db, project, facts, raw, *, verify=False, prior_alert=False):
    if not isinstance(raw, dict):
        raise ValueError("请提供调查内容")
    form = {k: checked(raw.get(k, ""), size) for k, size in SIZES.items()}
    form["due"] = requirements.due(raw.get("due", ""))
    causes = raw.get("causes", [])
    if (
        not isinstance(causes, list)
        or any(not isinstance(c, str) or c not in CAUSES for c in causes)
        or len(set(causes)) != len(causes)
    ):
        raise ValueError("请核实归因选择")
    route = raw.get("route", ROUTES[0])
    if route not in ROUTES:
        raise ValueError("选择有效的验证方式")
    risk = raw.get("risk", "未涉及")
    if risk not in RISKS:
        raise ValueError("请确认调整风险分类")
    if risk != "未涉及" and "人工调整" not in causes:
        raise ValueError("涉及调整核查时，请同时勾选人工调整")
    if "人工调整" not in causes and (form["adjustment"] or form["approval"] or form["riskNote"]):
        raise ValueError("存在调整信息，请标注人工调整或清理未使用的信息")
    refs = references(service, db, project, raw.get("references", []), verify)
    math = delta_math.compare(facts["items"], raw.get("answers", {}))
    counts = math["counts"]
    lines = delta_parts.normalize(facts, raw["allocations"], CAUSES) if "allocations" in raw else None
    notes = [v for rows in (lines or {}).values() for line in rows for v in (line["note"], line["receipt"])]
    lineage = None
    if "mappingRef" in raw:
        from . import delta_mapping

        lineage, selected = delta_mapping.validate(db, project, facts, raw["mappingRef"])
        notes.append(lineage["basis"])
    replay = None
    if "replayRef" in raw:
        from . import delta_replay

        replay, ref = delta_replay.validate(service, db, project, facts, lineage, raw["replayRef"])
        notes.append(ref["basis"])
    trace = None
    if "fieldProof" in raw:
        from . import delta_fields

        trace, record = delta_fields.validate(service, db, project, facts, raw["fieldProof"])
        notes.extend(s["config"]["basis"] for s in trace["sources"])
    if "trialRef" in raw:
        from . import source_trial

        notes.append(source_trial.pin(raw["trialRef"])["basis"])
    reply = None
    if "trialReply" in raw:
        if "trialRef" not in raw:
            raise ValueError("补访答复必须关联对应的试算")
        from . import trial_response

        reply = trial_response.read(service, db, project, raw["trialReply"])
        notes.extend(trial_response.responses(reply))
    assigned = {
        "owner": "整改责任人",
        "due": "计划完成日期",
        "finding": "核实结论与影响",
        "action": "处置措施",
        "retest": "复测条件",
        "title": "调查标题",
    }
    missing = ["请填写" + v for k, v in assigned.items() if not form[k]]
    if not causes:
        missing.append("原因尚未明确，请先记录现有证据并保存草稿")
    alerts = []
    if "quality" in facts["run"]:
        from . import delta_quality

        delta_quality.assess(facts, math, causes, route, missing, alerts)
    required_types = {v for cause in causes for v in CAUSES[cause][2]}
    if counts["numbers"]:
        required_types.add("独立复算")
    if counts["ledger"]:
        required_types.add("手工台账")
    if any(x["scope"] not in ("", "0") for x in math["items"]):
        required_types.add("制度口径")
    if counts["manual"] and "人工调整" not in causes:
        missing.append("存在历史调前与报送差额，请纳入人工调整核查")
    if "人工调整" in causes:
        if risk == "未涉及":
            missing.append("核实人工调整的授权情况或登记风险线索")
        if risk == "审批可核对":
            required_types.add("审批凭证")
            if not form["approval"]:
                missing.append("请填写审批编号或登记位置")
        elif risk in RISKS[2:] and not form["riskNote"]:
            missing.append("记录需专项核查的事实与材料位置")
        if not form["adjustment"]:
            missing.append("注明调整人或岗位、事由和调前调后依据")
        if any(x["comparable"] and not x["before"] for x in math["items"]) and not form["riskNote"]:
            missing.append("请逐笔提供调前金额，或说明缺失的原因和后续核查安排")
        alerts.append("已涉及人工调整。保留报送原件和调前资料，核实授权，不以差额推断动机。")
    alert = risk in RISKS[2:] or bool(
        RISK.search(
            " ".join(
                [*form.values(), *(v["note"] for v in refs), *(v["note"] for v in math["items"]), *notes]
            )
        )
    )
    if alert:
        if "人工调整" not in causes or risk not in RISKS[2:]:
            missing.append("材料涉及待核查的调整线索，请将事实提交专项核查")
        alerts.append("需要专项核查结论与独立复核。此处仅登记线索，不能据此认定违规。")
    if counts["matched"] > counts["balanced"]:
        alerts.append("部分金额缺少独立复算，尚未完整分解")
        if set(causes) & {"历史报送差错", "系统加工逻辑"} and any(
            r["delta"] not in (None, "", "0") and not v["balanced"]
            for r, v in zip(facts["items"], math["items"], strict=True)
        ):
            missing.append("要判定历史或本次金额差错，请补齐涉及非零差额的独立复算")
    for row in math["items"]:
        if any(row[k] for k in delta_math.VALUES) and not row["receipt"]:
            missing.append(row["ref"] + " 缺少可追溯的复算凭据")
    if counts["rows"] != counts["matched"]:
        alerts.append("存在不可比项，请按笔和原始行核查，合计仅含可比记录")
    if len(math["groups"]) > 1:
        alerts.append("含多个币种，分别列示，不合并金额")
    if "手工台账缺口" in causes and not form["control"]:
        missing.append("说明补录表或专用台账的业务键、责任岗位、查重与退出机制")
    if route == ROUTES[1] and ("历史报送差错" not in causes or facts["run"]["scheme"] != "历史报送"):
        missing.append("历史更正回执仅适用于历史报送差错")
    if route == ROUTES[3]:
        required_types.update(["历史报送", "独立复算"])
        if facts["run"]["scheme"] != "历史报送" or not set(causes) & {"历史报送差错", "人工调整"}:
            missing.append("更正基准复测适用于需更正历史报送的调查")
        if counts["matched"] > counts["balanced"]:
            missing.append("更正基准前需逐项提供可比金额的独立复算凭据")
    if route == ROUTES[2]:
        required_types.add("审批凭证")
        if (
            set(causes) & {"系统加工逻辑", "手工台账缺口", "源数据质量", "历史报送差错"}
            or alert
            or prior_alert
        ):
            missing.append("存在待整改或专项核查事项，不能按例外核实")
    if facts["run"]["scheme"] != "历史报送" and (
        "历史报送差错" in causes or any(v["before"] for v in math["items"])
    ):
        missing.append("当前批次不以历史报送为基准，请另外核对历史报送版本")
    provided = {r["kind"] for r in refs}
    if trace and trace["coverage"]["full"]:
        # Credit only a fully matched evidence column, and never treat a field sheet as monetary proof.
        for s in trace["sources"]:
            if s["filled"] == len(trace["records"]) and not (
                counts["numbers"] and s["stage"] in ("base", "before", "ledger")
            ):
                provided.add(s["kind"])
    for kind in sorted(required_types - provided):
        missing.append("请补充依据 · " + kind)
    for v in refs:
        if v.get("sha") in {x["sha"] for x in facts["run"]["docs"].values()} and v["kind"] == "独立复算":
            missing.append("原比对文件不能直接当作独立复算底稿")
    if facts["run"]["sameSource"]:
        alerts.append("两侧来自同一材料和工作表，请核实来源独立性")
    if (
        counts["balanced"]
        and any(v["current"] not in ("0", None) for v in math["items"])
        and causes == ["历史报送差错"]
    ):
        missing.append("本次也偏离独立复算，请核实是否多因并存")
    if (
        counts["balanced"]
        and any(v["past"] not in ("0", None) for v in math["items"])
        and causes == ["系统加工逻辑"]
    ):
        missing.append("基准也偏离独立复算，请核实是否多因并存")
    if route == ROUTES[1] and any(v["current"] not in ("0", None) for v in math["items"]):
        missing.append("本次也有偏离，不能只凭历史更正回执验证，请先分别核实整改")
    if counts["balanced"] and counts["ledger"] and "手工台账缺口" not in causes:
        alerts.append("包含账外金额，请说明覆盖范围与系统入账边界")
    answers = {
        x["ref"]: {k: x[k] for k in (*delta_math.VALUES, "receipt", "note")}
        for x in math["items"]
        if any(x[k] for k in (*delta_math.VALUES, "receipt", "note"))
    }
    form.update(route=route, causes=causes, risk=risk, references=refs, answers=answers)
    proof = dict(
        form=form,
        math=math,
        missing=missing,
        alerts=alerts,
        high=alert,
        needs=sorted(required_types),
        suggestions=tip(facts, math),
    )
    if lines is not None:
        form["allocations"] = lines
        proof["coverage"] = delta_parts.analyze(facts, math, lines, causes, CAUSES)
        delta_parts.requirements(proof["coverage"], missing, alerts)
    if "lookups" in raw:
        from . import delta_lookup

        proof["matches"], form["lookups"] = delta_lookup.validate(
            service, db, project, facts, form | dict(lookups=raw["lookups"])
        )
    if trace:
        form["fieldProof"] = record
        proof["fieldTrace"] = trace
        delta_fields.requirements(facts, proof, trace)
    if lineage:
        proof["mapTrace"] = lineage
        form["mappingRef"] = selected
        delta_mapping.annotate(proof, lineage)
    if replay:
        form["replayRef"] = ref
        delta_replay.enrich(proof, replay)
    if "trialRef" in raw:
        inputs = source_trial.rebuild(service, db, project, facts, proof, raw["trialRef"])
        trial = source_trial.validate(service, db, project, facts, proof, raw["trialRef"], inputs=inputs)
        if reply:
            proof["replyTrace"] = trial_response.link(facts, trial, reply, inputs)
            form["trialReply"] = {k: reply[k] for k in ["id", "sha"]}
            alerts.append("取数补访 · " + trial_response.summary(proof["replyTrace"]))
        form["trialRef"] = trial["config"]
        proof["trialTrace"] = trial
        alerts.append("取数试算 · " + trial["advice"] + "。试算仅用于补访，不代替实际复测与整改。")
    proof["digest"] = standard_spec.digest([facts["stamp"], proof])
    return proof

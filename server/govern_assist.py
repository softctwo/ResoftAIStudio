"""Retrieve same-project verified remedies. The optional model can only rank fixed checks."""

from __future__ import annotations
import json
from . import local_model, rule_conditions

CHECKS = {
    "trigger": (
        "核实触发条件变化",
        "逐笔核对原状态与本轮状态、源交易及码表生效日期。调取状态修改记录与审批凭据，排查缺码、默认值与人工调整。未再次触发不能单独证明已修复。",
    ),
    "keys": (
        "先确认业务键",
        "对照分派原行与本轮清单。逐列查空值、前导零、重复、漏行和机构变更，确认同一笔业务后再比内容。",
    ),
    "scope": (
        "复核适用口径",
        "对照发文原文、适用报送期、机构范围和豁免条款。记录文件编号与条款位置，保留一笔边界反例。",
    ),
    "prohibited": (
        "检查不适用字段为何带值",
        "回到原条款、业务类型、例外码和报文原件。核实空格、默认 0、字符 NULL 是否由加工或手工调整带入。保留原始凭据，不直接清空来源。",
    ),
    "book": (
        "查明空值形成环节",
        "对照源表、取数条件、关联未命中记录和手工台账。只在核实系统确实没有该笔数据后，评估补录或台账建设。",
    ),
    "mapping": (
        "沿映射反查取值",
        "从异常行回看目标字段的来源、转换、过滤与默认值，用同一业务键核对源值和中间结果。保留相关映射版本。",
    ),
    "number": (
        "按原始精度重算",
        "复核币种、正负号、分元换算、取整时点和冲销处理。逐项重算后核对合计，保留计算过程及源凭据。",
    ),
    "code": (
        "核对代码版本",
        "比对原始码、标准码、有效期与未映射清单，核实兜底取值是否经过业务确认。保留字典版本及映射依据。",
    ),
    "date": (
        "核对时点与日期",
        "核实业务发生日、到期日、报告日的取值和节假日顺延条件，分别测试相等、前一日、后一日与空值。",
    ),
    "join": (
        "检查关联放大",
        "统计关联前后同键记录数，核查机构、币种、日期等联合条件及维表有效期，保留多条命中的关联路径。",
    ),
    "regression": (
        "复查上次修复",
        "比对上次核验的修复版本与本次部署、参数和输入。用上次通过样本回归，核对补丁回退或新批次覆盖。",
    ),
    "movement": (
        "追踪归属变化",
        "按原始业务键跨机构定位。核实机构变更依据，确认新责任单位与原单位对同一笔记录的处理，避免漏派或重复整改。",
    ),
}


def similar(db, r, cfg, rule, item):
    out = []
    # Only completed remedies from a fully synchronized family. Never join by field name alone.
    rows = db.execute(
        """SELECT t.data,q.config FROM govern_tasks t
        JOIN govern_boards b ON t.family=b.family JOIN quality_runs q ON b.run=q.id
        WHERE b.project=? AND q.project=? AND t.status='已核验' AND q.state='ready'
        AND NOT(t.family=? AND t.code=?) AND json_extract(t.data,'$.field')=?
        AND NOT EXISTS(SELECT 1 FROM quality_runs n WHERE n.family=b.family AND n.project=b.project
          AND n.revision>q.revision AND n.state NOT IN ('failed','cancelled'))
        ORDER BY json_extract(t.data,'$.updated') DESC, t.code LIMIT 100""",
        (r["project"], r["project"], r["family"], item["code"], rule["field"]),
    )
    for data, config in rows:
        old, other = json.loads(data), json.loads(config)
        if bool(other.get("demo")) != bool(cfg.get("demo")) or other["plan"]["kind"] != cfg["plan"]["kind"]:
            continue
        check = next((e for e in other["plan"]["rules"] if e["id"] == old["rule"]), None)
        if not check or any(check.get(k) != rule.get(k) for k in ("field", "check", "arg", "skipBlank")):
            continue
        out.append(
            dict(
                name=other["plan"]["name"],
                rule=old["rule"],
                cause=old["cause"],
                measure=old["measure"],
                reference=old["reference"],
                ticket=old["ticket"],
                run=old["verified"],
            )
        )
        if len(out) == 3:
            break
    return out


def suggest(db, r, cfg, rule, item, proof, model=False):
    typ = rule["check"]
    paths = []
    counts = proof["counts"]
    if typ in rule_conditions.CONDITIONAL and counts["skipped"]:
        paths.append("trigger")
    if item["unknown"] or any(counts[k] for k in ("unknown", "missing", "skipped")):
        paths.append("keys")
    if counts["moved"]:
        paths.append("movement")
    if item["reopened"]:
        paths.append("regression")
    if typ in ("money", "nonnegative", "sum", "range", "number_le", "number_ge", "number_lt", "number_gt"):
        paths.append("number")
    elif typ in rule_conditions.BLANK:
        paths.append("prohibited")
    elif typ in rule_conditions.NEEDS:
        paths.append("book")
    elif typ in ("date", "date8", "not_after"):
        paths.append("date")
    elif typ in ("is", "enum"):
        paths.append("code")
    elif typ in ("unique", "unique_with"):
        paths.append("join")
    paths.extend(["mapping", "scope"])
    reference = similar(db, r, cfg, rule, item)
    mode = "按规则和复测证据排序"
    if model:
        db.rollback()  # Release the read snapshot before waiting for the optional local model.
        tags = [str(i + 1) for i in range(len(paths))]
        try:
            pick = local_model._generate(
                "按校验类型和汇总信号，选择最先查证的步骤编号。优先核对业务键和机构迁移。不得推断实际原因。",
                {
                    "类型": typ,
                    "是否阻断": item["level"] == "阻断",
                    "本轮异常数": item["current"],
                    "复发次数": item["reopened"],
                    "复测汇总": counts,
                    "键不明": item["unknown"],
                    "步骤": dict(zip(tags, [CHECKS[k][0] for k in paths])),
                },
                {"first": {"type": "string", "enum": tags}},
                60,
            )["first"]
            if pick not in tags:
                raise ValueError()
            first = paths[tags.index(pick)]
            paths = [first] + [k for k in paths if k != first]
            mode = local_model.status()["model"] + " · 本地辅助排序"
        except (ValueError, KeyError):
            mode = "本地模型未给出可用编号，已按核查依据排序"
    if "trigger" in paths:
        # Preserve a mandatory evidence check, even if the model suggests starting elsewhere.
        paths = ["trigger"] + [k for k in paths if k != "trigger"]
    return dict(
        mode=mode,
        steps=[dict(title=CHECKS[k][0], instruction=CHECKS[k][1]) for k in paths],
        similar=reference,
    )

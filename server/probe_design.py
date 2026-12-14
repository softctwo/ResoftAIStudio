"""Bounded sample evidence on a frozen proposal. Keys and choices come from the draft, never from sample labels."""

from __future__ import annotations
import re

from . import agent_discover as discover, mapping_engine, materials, reconciliation as rec
from .agent_discover import PERIOD as PERIOD
from . import standard_spec as spec


BASIS = ("独立凭据", "历史报送")
KEY = ("Y", "是", "1")
CURRENCY = re.compile(r"币种|币别|^ccy$|^currency(?:_code)?$", re.I)


def dimensions(data):
    keys = [t for t in data["targets"] if t["key"].upper() in KEY]
    if not 1 <= len(keys) <= 8:
        raise ValueError("请在目标定义中明确 1 至 8 列完整业务主键")
    extra = []
    for predicate, name in [
        (discover.temporal, "报告日"),
        (lambda t: CURRENCY.search(t["field"]) or CURRENCY.search(t["name"]), "币种"),
    ]:
        found = [t for t in data["targets"] if predicate(t)]
        if len(found) > 1:
            raise ValueError(f"有多个{name}候选，请明确唯一维度后再核样")
        extra.append(found[0] if found else None)
    ordered = keys + [t for t in extra if t and t not in keys]
    if any(not t["field"] or not mapping_engine._parse_type(t["type"]) for t in ordered):
        raise ValueError("请补齐目标键、日期和币种的可校验类型")
    return dict(
        keys=[t["field"] for t in keys],
        day=extra[0]["field"] if extra[0] else "",
        currency=extra[1]["field"] if extra[1] else "",
        dimensions=ordered,
    )


def dimension(target, branch, scope):
    r = next(r for r in branch["rows"] if r["id"] == target["id"])
    decided = scope.get("fields", {}).get(r["id"])
    selected = decided["option"] if decided else r["proposed"]
    candidate = next((c for c in r["options"] if c["id"] == selected), None)
    if (
        not candidate
        or candidate["route"] != "主表"
        or candidate["rule"] not in ("直取", "日期转换")
        or (decided and decided["decision"] != "采纳")
    ):
        return None
    return dict(
        source=candidate["column"]["field"],
        field=target["field"],
        rule=candidate["rule"],
        option=candidate["id"],
    )


def choices(t, b):
    row = next(v for v in b["rows"] if v["id"] == t["id"])
    out = []
    for c in row["options"]:
        col = c["column"]
        if c["source"] != b["main"]["id"] or c["route"] != "主表" or c["rule"] not in ("直取", "分转元"):
            continue
        source = discover.unit(col["field"], col["name"])
        goal = discover.unit(t["field"], t["name"])
        if (
            discover.family(col) not in ("int", "decimal")
            or "冲突" in (source, goal)
            or (c["rule"] == "直取" and source and goal and source != goal)
            or (c["rule"] == "分转元" and (source != "分" or goal != "元"))
        ):
            continue
        out.append(
            dict(
                option=c["id"],
                column=col["field"],
                name=col["name"],
                type=col["type"],
                rule=c["rule"],
                unit=source,
                declared=bool(goal and source),
                proposed=c["id"] == row["proposed"],
                reference=bool(c.get("support")),
            )
        )
    return out


def describe(data, field=""):
    shape = dimensions(data)
    targets = [
        t
        for t in data["targets"]
        if discover.money(t)
        and t["key"].upper() not in KEY
        and t["field"]
        and mapping_engine._parse_type(t["type"])
        and any(choices(t, b) for b in data["branches"])
    ]
    if not targets:
        raise ValueError("本稿没有可直接核验的金额候选。关联与多路加总请用联调或组合取数核实")
    selected = next((t for t in targets if t["id"] == field), None) if field else targets[0]
    if not selected:
        raise ValueError("核验金额不属于此版主表候选")
    unit = discover.unit(selected["field"], selected["name"])
    result = []
    for b in data["branches"]:
        scope = data["review"]["scopes"].get(b["id"], {})
        if scope and scope["decision"] != "纳入":
            continue
        fields = [dimension(t, b, scope) for t in shape["dimensions"]]
        candidates = choices(selected, b)
        problem = ""
        if not all(fields):
            problem = "请先评审主键、日期和币种的单列取法"
        elif len({v["source"].casefold() for v in fields}) != len(fields):
            problem = "不同维度使用了同一来源列，需补访"
        # Even a branch with no amount candidate contributes keys to the collision check.
        main = b["main"]
        result.append(
            dict(
                scene=b["id"],
                system=main["system"],
                table=main["table"],
                name=main["label"],
                columns=fields,
                candidates=candidates,
                where=scope.get("where", ""),
                reviewed=bool(scope),
                blocked=problem,
            )
        )
    return shape | dict(
        field=selected["id"],
        target=selected,
        unit=unit,
        fields=targets,
        branches=result,
        revision=data["review"]["revision"],
        available=data["current"] and not data["review"]["applied"],
    )


def stamp(data, plan):
    # Ordinary opinions on non-key fields must not invalidate a retained probe.
    parts = [{k: v for k, v in b.items() if k != "reviewed"} for b in plan["branches"]]
    return spec.digest(["candidate-keys-v1", data["digest"], plan["field"], parts])


def material(db, project, item, day):
    if not isinstance(item, dict):
        raise ValueError("请为各场景和对照材料选择快照")
    doc = materials.get(db, project, item.get("id"))
    if doc["sha"] != item.get("sha"):
        raise ValueError("核样材料已变化，请重新上传或选择")
    sel = materials.select(doc, item)
    materials.require_current(db, project, sel, day)
    if doc.get("etlDate") and doc["etlDate"] != day:
        raise ValueError("快照标明的数据日与本次核验不一致")
    return sel | dict(name=doc["name"], sha=doc["sha"]), doc


def control(db, project, body, day, docs):
    v, doc = material(db, project, body.get("baseline"), day)
    if v["sha"] in {x["sha"] for x in docs}:
        raise ValueError("对照材料不可与任一上游文件相同")
    if db.execute(
        """SELECT 1 FROM materials WHERE project=? AND sha=? AND
        (json_extract(meta,'$.extractId') IS NOT NULL OR json_extract(meta,'$.mergeId') IS NOT NULL)""",
        (project, doc["sha"]),
    ).fetchone():
        raise ValueError("不得把项目联调产出当作独立凭据或历史报送")
    return v, doc


def prepare(db, project, data, body):
    field = rec.required(body.get("field"), 200, "请指定需要核实的金额字段")
    plan = describe(data, field)
    if not plan["available"]:
        raise ValueError("工作簿、验收参考或字典已换版，不能继续核样")
    if type(body.get("revision")) is not int or plan["revision"] != body["revision"]:
        raise ValueError("评审记录已更新，请重新打开核样")
    from .etl_design import date_text

    day = date_text(body.get("day"))
    basis = rec.required(body.get("basis"), 160, "请填写样本来源及授权位置")
    role = body.get("role")
    if role not in BASIS or body.get("confirmed") is not True:
        raise ValueError("请核实样本来源、报告日、金额单位和使用授权")
    same = ""
    if not plan["currency"]:
        same = rec.required(body.get("currency", ""), 3, "未声明币种列，请核实单一币种")
        if not re.fullmatch("[A-Z]{3}", same):
            raise ValueError("单一币种请填三位大写代码")
    docs = []
    sources = {}
    bindings = body.get("bindings")
    if (
        not plan["branches"]
        or not isinstance(bindings, dict)
        or set(bindings) != {v["scene"] for v in plan["branches"]}
    ):
        raise ValueError("请覆盖全部未排除分支，不可漏选或加入其他场景")
    for b in plan["branches"]:
        if b["blocked"]:
            raise ValueError(b["system"] + " · " + b["blocked"])
        if b["scene"] == "baseline":
            raise ValueError("场景标识与对照材料冲突")
        v, doc = material(db, project, bindings[b["scene"]], day)
        sources[b["scene"]] = v
        docs.append(doc)
    v, doc = control(db, project, body, day, docs)
    docs.append(doc)
    cfg = dict(
        day=day,
        basis=basis,
        role=role,
        currency=same,
        bindings=sources,
        baseline=v,
        field=field,
        revision=plan["revision"],
    )
    demo = any(materials.is_exercise(db, project, x["sha"]) for x in docs)
    return plan, cfg, docs, demo

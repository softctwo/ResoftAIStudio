"""Transfer an independently reviewed proposal to a new project Mapping version."""

from __future__ import annotations

import time

from . import (
    agent_blend,
    agent_review,
    agent_sheet,
    prior_recipes,
    blueprint,
    etl_design,
    mapping_store,
    standard_spec as spec,
)
from .reconciliation import required
from .workbench import checked


def register(book, sheets, entries):
    count = 0
    for row in entries.values():
        key = tuple(v.casefold() for v in row[:3])
        current = book.sources.get(key)
        if book.invalid.get((4, key)):
            raise ValueError("原工作簿源字段目录有重复，请先核实")
        if current:
            # Keep ODS bindings intact. Never overwrite old definitions on the strength of a newer dictionary.
            if any(current[k] != row[k] for k in (3, 4, 8) if current[k] and row[k]):
                raise ValueError(
                    "源字段目录与新字典定义不一致，请先核实 " + row[0] + " / " + row[1] + "." + row[2]
                )
            continue
        sheets["源字段目录"].append(row)
        book.sources[key] = row
        count += 1
    return count


def build_rows(sid, branch, scope, data, questions, entries, known):
    rows = {}
    anchor = []
    links = {}
    main = branch["main"]
    missing = 0
    for item, target in zip(branch["rows"], data["targets"], strict=True):
        fid = item["id"]
        decision = scope["fields"][fid]
        lane = (
            [sid, fid]
            + [""] * 10
            + [
                decision["decision"]
                + " · "
                + decision["actor"]
                + " · "
                + decision["note"]
                + " · "
                + decision["evidence"],
                "",
                "",
            ]
        )
        rows[fid] = lane
        qid = etl_design.interview_question(sid, fid)
        if qid in known:
            raise ValueError("该场景已有同编号的访谈记录，请改用新增场景")
        if decision["decision"] == "补访":
            missing += 1
            questions.append(
                [
                    qid,
                    data["pins"]["table"],
                    target["field"],
                    item["ask"] + " " + decision["note"],
                    "",
                    "待确认",
                    "",
                ]
            )
            known.add(qid)
            continue
        if decision.get("assembly"):
            lane[5] = "组合取值"
            continue
        pick = agent_review.option(item, decision["option"])
        if pick.get("support"):
            lane[12] += " · 验收参考 " + pick["why"]
        agent_sheet.register(entries, pick, pick["column"])
        lane[2:6] = [pick["system"], pick["table"], pick["column"]["field"], pick["rule"]]
        if pick["route"] == "主表":
            anchor.append(lane)
        else:
            links[pick["source"]] = pick
    if any(v.get("assembly") for v in scope["fields"].values()):
        return rows, missing
    if len(links) > len(anchor):
        raise ValueError("已采纳的主表字段不足以声明全部关联，请补齐主表取数或先转补访")
    used = {main["table"].casefold()}
    for lane, pick in zip(anchor, links.values()):
        if pick["table"].casefold() in used:
            raise ValueError("场景内存在同名物理表，请先区分库名或转补访")
        used.add(pick["table"].casefold())
        lane[8] = pick["table"]
        lane[10:12] = [",".join(k[name] for k in pick["join"]) for name in ("left", "right")]
        source = next(c for c in branch["related"] if c["id"] == pick["source"])
        for pair in source["keyEvidence"]:
            agent_sheet.register(entries, main, pair["left"])
            agent_sheet.register(entries, pick, pair["right"])
    return rows, missing


def put_scene(book, sheets, target, branch, scope, rows, sid, slot):
    label = branch["main"]["system"] + " / " + branch["main"]["table"]
    scenes = sheets["取数场景"]
    links = sheets["字段映射"]
    if slot:
        old = book.scenes.get(slot)
        if (
            not old
            or old[1][1] != target
            or old[1][3]
            or book.invalid.get((2, (sid,)))
            or book.invalid.get((3, (sid,)))
        ):
            raise ValueError("只能明确选用本表无条件且没有重复项的空场景")
        if any(any(links[n - 1][2:]) or row[1] not in rows for n, row in book.links[sid]):
            raise ValueError("所选场景已有取数或备注，禁止覆盖")
        # Keep original scene ID, owner, name, custom columns and link positions.
        index = old[0] - 1
        scenes[index] = old[1][:3] + [scope["where"], old[1][4]] + scenes[index][5:]
        for n, row in book.links[sid]:
            links[n - 1] = rows.pop(row[1])
    else:
        if sid in book.scenes or sid in book.links:
            raise ValueError("本来源生成的场景已存在，请核实当前工作簿")
        scenes.append([sid, target, label, scope["where"], ""])
    links.extend(rows.values())


def compose(db, project, data, slot):
    from . import interviews

    book, raw = interviews._load(db, project)
    if book.digest != data["pins"]["digest"] or book.version != data["base"]:
        raise ValueError("原工作簿版本已变化")
    sheets = {s["name"]: s["rows"] for s in raw["sheets"]}
    if "访谈问题" not in sheets:
        blank = blueprint.sheets(blueprint.empty())[6]
        raw["sheets"].insert(6, blank)
        sheets["访谈问题"] = blank["rows"]
    questions = sheets["访谈问题"]
    if not questions or questions[0][:7] != blueprint.LAYOUT["访谈问题"].split():
        raise ValueError("请先修复访谈问题工作表列名和顺序")
    known = {r[0].strip() for r in questions[1:] if r}
    added = []
    state = data["review"]
    entries = {}
    for branch in data["branches"]:
        scope = state["scopes"][branch["id"]]
        if scope["decision"] != "纳入":
            continue
        fill = slot if not added else ""
        sid = fill or branch["id"]
        if sid in book.combinations:
            raise ValueError("所选场景已有来源或组成登记，禁止覆盖")
        rows, missing = build_rows(sid, branch, scope, data, questions, entries, known)
        reused = prior_recipes.reconcile(branch, scope)
        if reused:
            for item in reused["fields"]:
                if item["state"] in ("与参考一致", "本地调整"):
                    rows[item["field"]][12] += (
                        " · 组合参考 "
                        + reused["recipe"][:12]
                        + " · "
                        + item["state"]
                        + " "
                        + "、".join(item["changes"])
                    )
        assembly = agent_blend.write(db, branch, scope, raw, sheets, entries, sid)
        put_scene(book, sheets, data["target"], branch, scope, rows, sid, fill)
        added.append(
            dict(
                id=sid,
                branch=branch["id"],
                system=branch["main"]["system"],
                table=branch["main"]["table"],
                filled=bool(fill),
                assembly=assembly,
                **(dict(reference=reused) if reused else {}),
                where=scope["where"],
                accepted=len(branch["rows"]) - missing,
                follow=missing,
            )
        )
    if not added:
        raise ValueError("没有可转入的场景")
    count = register(book, sheets, entries)
    validation = etl_design.Workbook(mapping_store._validate(raw), book.version + 1, book.date)
    for entry in added:
        design = validation.scene(entry["id"])
        if entry["follow"] and design.info["ready"]:
            raise ValueError("补访拦截校验失败")
        if not entry["follow"] and not design.info["ready"]:
            raise ValueError(
                entry["system"] + " 未通过设计检查。" + design.info["reason"] + "，请更正评审或转补访"
            )
        entry.update(
            ready=design.info["ready"], errors=design.info["errors"], warnings=design.info["warnings"]
        )
    plan = dict(
        scenes=added,
        columns=count,
        accepted=state["accepted"],
        follow=state["follow"],
        preserved=len(data["existing"]) - int(bool(slot)),
        base=data["base"],
        revision=state["revision"],
    )
    plan["token"] = spec.digest(
        [project, data["id"], data["digest"], state["scopes"], validation.digest, plan]
    )
    return raw, plan


def transfer(db, project, data, person, body, save):
    slot = checked(body.get("slot", ""), 200)
    raw, plan = compose(db, project, data, slot)
    if not save:
        return plan
    if body.get("token") != plan["token"] or body.get("confirm") is not True:
        raise ValueError("请先预览并确认基线、保留场景及待补访项")
    author, actor = agent_review.identity(person, body)
    note = required(body.get("reason", ""), 100, "请填写转版说明")
    summary = "业务分析 " + data["id"][:10] + " · 评审 " + str(plan["revision"]) + " · " + note
    expert = db.execute(
        "SELECT actor FROM mapping_opinions WHERE proposal=? ORDER BY revision DESC LIMIT 1", (data["id"],)
    ).fetchone()
    mapping_store.save_in(
        db, project, raw, data["base"], summary, author=data["actor"], reviewer=expert["actor"]
    )
    version = data["base"] + 1
    db.execute(
        "INSERT INTO mapping_adoptions VALUES(?,?,?,?,?,?,?,?)",
        (data["id"], project, version, plan["revision"], int(time.time()), author, actor, spec.dump(plan)),
    )
    return plan | dict(version=version)

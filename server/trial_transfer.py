"""A reviewed interview can authorize one new Mapping version and its original-source ETL job.

The approved finding, response and trial are immutable. Rebuild the candidate under the project
transaction. Never accept workbook cells, source bindings, a replacement batch or SQL from a form.
"""

from __future__ import annotations

import json
import time
from uuid import uuid4
from . import (
    trial_assembly,
    extract_groups,
    delta_review,
    delta_store,
    etl_design,
    extracts,
    mapping_store,
    meta_lineage,
)
from . import materials, source_trial_run, standard_spec as spec, standards, operations
from .reconciliation import required

OPS = {"trialPatch", "trialApply"}


def eligible(proof):
    t = proof.get("replyTrace")
    return bool(
        t
        and not t["blockers"]
        and "系统加工逻辑" in proof["form"]["causes"]
        and proof["form"]["route"] in (delta_review.ROUTES[0], delta_review.ROUTES[3])
    )


def consent(row, d, person, body):
    if not eligible(d["proof"]):
        raise ValueError("取数补访存在反例、未确认采用或没有登记加工逻辑与数据复测")
    ref = required(body.get("changeReceipt", ""), 240, "请登记本次取数改版核准依据")
    d["trialApproval"] = dict(
        receipt=ref,
        reviewer=delta_store.actor(body, person),
        digest=d["proof"]["digest"],
        team=bool(person),
        revision=row["current"] + 1,
    )


def receipt(db, report, revision):
    row = db.execute(
        """SELECT a.*,e.state,e.step,e.output FROM trial_adoptions a
                JOIN extract_runs e ON e.id=a.run AND e.project=a.project
                WHERE a.report=? AND a.revision<=? ORDER BY a.revision DESC LIMIT 1""",
        (report, revision),
    ).fetchone()
    if not row:
        return None
    data = spec_data(row)
    return (
        data
        | trial_assembly.progress(db, data)
        | dict(state=row["state"], step=row["step"], output=row["output"] or "")
    )


def spec_data(row):
    data = json.loads(row["payload"])
    if row["stamp"] != spec.digest(data) or any(
        row[k] != data[k] for k in ("project", "report", "revision", "version", "run")
    ):
        raise ValueError("试算转版记录校验失败，请核实备份")
    return data


def book_scope(book, t):
    scene = t["scene"]
    if scene not in book.scenes:
        raise ValueError("场景已经移除，请重新联调取证")
    table = book.scenes[scene][1][1]
    design = book.scene(scene).require()
    # Preserve every source row of all involved physical tables, not just the selected column.
    names = {s.get("physical", s["table"]).casefold() for s in design.sources}
    names.add(t["table"].casefold())
    fields = {k: v for k, v in book.sources.items() if k[1] in names}
    return (
        book.tables[table],
        book.fields[table],
        book.scenes[scene],
        book.links[scene],
        fields,
        book.combinations.get(scene),
        design.plan,
        design.where,
        design.sources,
        design.sql,
    )


def change(raw, t, ref):
    cfg = t["config"]
    c = t.get("component")
    name = "字段组成" if c else "字段映射"
    row = c["row"] if c else t["line"]
    sheet = next(s for s in raw["sheets"] if s["name"] == name)
    if sheet.get("merges"):
        raise ValueError("目标页含合并区域，请下载工作簿核实后手工修订")
    cells = sheet["rows"][row - 1]
    flip = c and c["action"] == "direction"
    index = 5 if flip else 3 if c else 4
    evidence = 8 if c else 12
    before = c["priorDirection"] if flip else t["source"]
    after = c["trialDirection"] if flip else cfg["candidate"]
    if cells[0].strip() != t["scene"] or cells[index].strip() != before or before == after:
        raise ValueError("原工作簿位置或取数定义已变化，请重新核实")
    cells.extend([""] * max(0, evidence + 1 - len(cells)))
    prior = cells[evidence]
    cells[index] = after
    cells[evidence] = ref
    return dict(
        sheet=name,
        line=row,
        field="加减方向" if flip else "源字段",
        before=before,
        after=after,
        evidence="核实依据" if c else "访谈纪要",
        prior=prior,
        reference=ref,
    )


def propose(service, db, project, row, d):
    proof = d["proof"]
    auth = d.get("trialApproval")
    if not (
        row["state"] == "待验证"
        and auth
        and eligible(proof)
        and auth["digest"] == proof["digest"]
        and auth["revision"] == row["current"]
    ):
        raise ValueError("须由复核人在调查通过时单独确认改版依据，且处于待验证阶段")
    t = proof["trialTrace"]
    reply = proof["replyTrace"]
    run = extracts._get(db, project, t["config"]["selected"])
    cfg = json.loads(run["config"])
    origin = etl_design.Workbook.load(service, project, cfg, hints=False)
    base, raw = meta_lineage.load(db, project)
    current = etl_design.Workbook(raw, base, t["date"])
    if current.version != t["version"] and book_scope(origin, t) != book_scope(current, t):
        raise ValueError("当前工作簿已改动试算场景、目标定义或来源字典，请按新版本重新联调")
    if origin.digest != t["digest"]:
        raise ValueError("试算版本已经变化")
    if db.execute(
        "SELECT 1 FROM trial_adoptions WHERE report=? AND revision=?", (row["id"], row["current"])
    ).fetchone():
        raise ValueError("本次补访已经转版，请打开联调记录核对")
    ref = f"取数补访 {row['id'][:12]} R{row['current']} · 原版 V{t['version']} · 答复 {reply['sha'][:16]} · 试算 {reply['result'][:16]}"
    diff = change(raw, t, ref)
    new = etl_design.Workbook(mapping_store._validate(raw), base + 1, t["date"])
    meta_lineage.attach(db, project, new)
    if cfg.get("metadata", []) != new.metadata:
        raise ValueError("客户元数据版本已有变化，请按现用字典重新核实试算")
    scene = t["scene"]
    generated = new.scene(scene).require()
    # Independently recompile the original unedited workbook using the signed trial inputs.
    from . import source_trial, compose_trial

    group = source_trial.candidates(origin, scene, t["target"])
    group = compose_trial.resolve(group, t["config"], t["unit"]) | dict(sha=t["sha"])
    tested, bindings, _ = source_trial_run.prepare(service, db, project, run, group, t["config"]["candidate"])
    if t.get("component"):
        # This is the only provenance cell replaced. Account for it on the detached compiled plan.
        terms = [
            part
            for f in tested.plan.fields
            if f.target == t["target"]
            for part in (f.parts or [])
            if part["row"] == diff["line"]
        ]
        if len(terms) != 1 or terms[0]["evidence"] != diff["prior"].strip():
            raise ValueError("原取数依据不一致，须核实原工作簿")
        terms[0]["evidence"] = ref
    if (
        tested.plan != generated.plan
        or tested.sources != generated.sources
        or tested.sql != generated.sql
        or tested.where != generated.where
        or extracts.bind(db, project, generated, bindings) != bindings
    ):
        raise ValueError("改版程序与试算编译结果不同，已拦截")
    source = materials.get(db, project, d["facts"]["run"]["docs"]["left"]["id"])
    plan = dict(
        merge=source.get("mergeId", ""),
        project=project,
        report=row["id"],
        revision=row["current"],
        investigation=row["digest"],
        original=t["version"],
        base=base,
        version=base + 1,
        book=new.name,
        date=t["date"],
        scene=scene,
        target=t["target"],
        digest=new.digest,
        priorDigest=current.digest,
        metaTag=new.meta_tag,
        response=reply["sha"],
        result=reply["result"],
        change=diff,
        decision=reply["decision"],
        skippedScenes=len(new.scenes) - 1,
        reviewer=auth["reviewer"],
        receipt=auth["receipt"],
        warnings=generated.info["warnings"],
        bindings=[dict(source=v["key"], name=v["name"], sha=v["sha"]) for v in bindings],
    )
    jobs = [(generated, bindings)]
    if plan["merge"]:
        plan["assembly"], jobs = trial_assembly.plan(
            service, db, project, source, t, new, generated, bindings
        )
        plan["skippedScenes"] = len(new.scenes) - len(jobs)
    plan["token"] = spec.digest(["response-v1", project, plan, bindings])
    return plan, raw, new, jobs


def handle(service, body, person):
    from . import deltas

    op = body["op"]
    save = op == "trialApply"
    project = required(body.get("project"), 50)
    if person:
        person.require(project, "mapping")
        person.require(project, "batch")
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if save else "BEGIN")
        operations._require_project(db, project)
        row = delta_store.old_version(db, project, body)
        if not row or row["state"] != "待验证":
            raise ValueError("请从当前待验证的调查转版")
        d = deltas.package(service, db, project, row, dict(op="approve"))
        latest = delta_store.available(db, project, d["facts"]["run"])
        if latest["id"] != row["run"]:
            raise ValueError("交付批次已有复测，请按最新结果处理")
        plan, raw, new, jobs = propose(service, db, project, row, d)
        if not save:
            return plan
        standards.confirm(body, plan["token"])
        note = required(body.get("reason", ""), 90, "请记录改版和联调依据")
        actor = delta_store.actor(body, person)
        key = uuid4().hex
        extracts.queue_slot(db, project, new)
        mapping_store.save_in(
            db,
            project,
            raw,
            plan["base"],
            f"取数补访 {row['id'][:12]} R{row['current']} · " + note,
            author=actor,
            reviewer=d["trialApproval"]["reviewer"],
        )
        related = trial_assembly.enqueue(db, project, person, new, actor, note, plan, jobs, key)
        receipt = plan | related | dict(actor=actor, reason=note, created=int(time.time()), run=key)
        db.execute(
            "INSERT INTO trial_adoptions VALUES(?,?,?,?,?,?,?)",
            (project, row["id"], row["current"], new.version, key, spec.dump(receipt), spec.digest(receipt)),
        )
    try:
        if "runs" in related:
            service.workers.submit(extract_groups.run, service, project, related["runs"])
        else:
            service.workers.submit(extracts.execute, service, project, key)
    except RuntimeError:
        extract_groups.mark_failed(service, project, related.get("runs", [key]))
        raise ValueError("工作簿已归档，联调队列已停止，请核实联调记录") from None
    return receipt


def trail(d):
    approval = d.get("trialApproval")
    receipt = d.get("trialEdition")
    result = []
    if approval:
        result.extend(
            [
                [
                    "复核确认",
                    f"R{approval['revision']} · {approval['reviewer']} · "
                    + ("团队独立复核" if approval["team"] else "单机记录，身份未经团队认证"),
                ],
                ["核准凭据", approval["receipt"]],
                ["适用范围", "仅限已复核取法的改版与联调，不替代交付批次复测和报送审批。"],
            ]
        )
    if receipt:
        p = receipt["change"]
        result.extend(
            [
                [
                    "转版记录",
                    f"调查 R{receipt['revision']} · 试算 V{receipt['original']} · 工作簿 V{receipt['base']} → V{receipt['version']} · {receipt['actor']}",
                ],
                ["改版说明", receipt["reason"]],
                [
                    "位置",
                    f"{receipt['scene']} / {receipt['target']} · {p['sheet']} 第 {p['line']} 行 · {p['field']}",
                ],
                ["取法", p["before"] + " → " + p["after"]],
                ["原依据", p["prior"]],
                ["新依据", p["reference"]],
                ["工作簿校验", receipt["digest"]],
                ["联调编号", receipt["run"]],
                ["导出时联调状态", receipt["step"]],
            ]
        )
        if receipt.get("assembly"):
            group = receipt["assembly"]
            result.append(
                [
                    "合并范围",
                    f"{group['target']} · {len(group['parts'])} 场 · 合计 {group['rows']} 行 · 原合并 {group['prior']} · 新联调组 {receipt['group']}",
                ]
            )
            for p, job in zip(group["parts"], receipt["siblings"], strict=True):
                way = "核准改版" if p["changed"] else "保持原取法"
                result.append(
                    ["联调分支", f"{p['scene']} · {way} · 原 {p['rows']} 行 · {job['step']} · {job['id']}"]
                )
            if receipt.get("merged"):
                result.append(["重新合并记录", receipt["merged"]])
        elif receipt.get("merge"):
            result.append(
                [
                    "合并范围",
                    "原调查来自合并送测，请按相同场景、范围和键重新核对合并，不能将本场联调结果直接送测。",
                ]
            )
    for attempt in d.get("trialRetests", []):
        correction = attempt["phase"] == "correction"
        result.extend(
            [
                [
                    "获准更正" if correction else "原历史复测",
                    f"调查 R{attempt['revision']} · 改版 V{attempt['version']} · {attempt['actor']} · {attempt['step']}",
                ],
                ["复测说明", attempt["reason"]],
                ["本次材料", attempt["left"]["name"] + " · " + attempt["left"]["sha"]],
                ["历史材料", attempt["right"]["name"] + " · " + attempt["right"]["sha"]],
                ["复测批次", attempt["batch"]],
                ["核对口径校验", attempt["configHash"]],
                ["复测归档校验", attempt["sha"] or "尚未归档"],
            ]
        )
        if correction:
            impact = attempt["impact"]
            result.extend(
                [
                    ["更正凭据", attempt["authorization"]],
                    [
                        "历史复核",
                        f"核对 {impact['rows']} 行，金额更正 {len(impact['adjustments'])} 笔，其他 {impact['unchanged']} 行不变。",
                    ],
                ]
            )
            for a in impact["adjustments"]:
                result.append(
                    [
                        "更正业务",
                        f"{a['ref']} · 原第 {a['original']} 行 → 新第 {a['line']} 行 · {a['currency']} {a['before']} → {a['after']} 元",
                    ]
                )
    return result

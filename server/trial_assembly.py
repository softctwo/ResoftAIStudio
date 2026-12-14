"""Rebuild an entire merged delivery when a single reviewed branch changes its source."""

from __future__ import annotations
import json
from uuid import uuid4
from . import etl_design, extracts, extract_groups, extract_merge, materials, standard_spec as spec


def plan(service, db, project, doc, trace, book, generated, selected):
    old = extract_merge.get(db, project, doc["mergeId"])
    cfg = json.loads(old["config"])
    if old["output"] != doc["id"] or old["state"] != "ready" or old["token"] != spec.digest([project, cfg]):
        raise ValueError("原合并范围与送测登记不符")
    original = etl_design.Workbook.load(service, project, cfg, hints=False)
    if (
        original.digest != cfg["digest"]
        or original.digest != trace["digest"]
        or not 2 <= len(cfg["parts"]) <= extract_groups.LIMIT
    ):
        raise ValueError("原合并场景与试算版本不符")
    wanted = [p["scene"] for p in cfg["parts"]]
    excluded = [
        id
        for id, (_, line) in book.scenes.items()
        if book.tables.get(line[1], ["", ""])[1].casefold() == cfg["target"].casefold() and id not in wanted
    ]
    if set(excluded) != set(cfg["omitted"]) or len(set(wanted)) != len(wanted):
        raise ValueError("目标表的分支范围已变化，请重新核实原合并场景")
    parts = []
    jobs = []
    for part in cfg["parts"]:
        child = extracts._get(db, project, part["id"])
        c = json.loads(child["config"])
        sid = part["scene"]
        change = trace["config"]["selected"] == child["id"]
        if (
            sid not in book.scenes
            or c["scene"] != sid
            or child["sha"] != part["sha"]
            or child["state"] != "ready"
            or c["metadata"] != book.metadata
            or any(c[k] != cfg[k] for k in ("version", "digest", "date", "target"))
        ):
            raise ValueError("原合并的场景、版本或联调证据不一致")
        before = original.scene(sid).require()
        after = generated if change else book.scene(sid).require()
        if (
            after.info["id"] != sid
            or after.info["target"] != cfg["target"]
            or extracts._sql(before) != c["sql"]
        ):
            raise ValueError("原合并程序发生变化")
        if not change and (
            before.plan != after.plan
            or before.where != after.where
            or before.sources != after.sources
            or before.sql != after.sql
        ):
            raise ValueError(f"分支 {sid} 的加工逻辑已变化，请重新联调整组场景")
        bindings = selected if change else c["bindings"]
        if extracts.bind(db, project, after, bindings) != bindings:
            raise ValueError("原合并的来源或列绑定已有变化")
        for b in bindings:
            materials.require_current(db, project, b["source"], book.date)
            materials.verify(service, project, materials.get(db, project, b["source"]["id"]))
        output = materials.get(db, project, child["output"])
        if output.get("extractId") != child["id"]:
            raise ValueError("原分支的联调输出登记不符")
        materials.verify(service, project, output)
        with extracts.evidence(service, project, child):
            pass
        parts.append(
            dict(
                prior=child["id"],
                scene=sid,
                name=c["name"],
                where=c["where"],
                rows=part["rows"],
                bindings=spec.digest(bindings),
                sql=spec.digest(extracts._sql(after)),
                changed=change,
                sha=output["sha"],
            )
        )
        jobs.append((after, bindings))
    if sum(p["changed"] for p in parts) != 1:
        raise ValueError("须有且仅有一个核准改版的分支")
    return dict(
        prior=old["id"],
        stamp=old["sha"],
        target=cfg["target"],
        parts=parts,
        omitted=excluded,
        keys=cfg["keys"],
        rows=cfg["rows"],
    ), jobs


def enqueue(db, project, person, book, actor, note, plan, jobs, key):
    runs = []
    if not plan.get("assembly"):
        ((design, bindings),) = jobs
        extracts.enqueue(db, project, person, key, actor, book, design, bindings)
        return {}
    batch = uuid4().hex
    refs = sum(len(v) for _, v in jobs)
    for index, ((design, bindings), part) in enumerate(zip(jobs, plan["assembly"]["parts"], strict=True), 1):
        id = key if part["changed"] else uuid4().hex
        details = dict(
            id=batch,
            index=index,
            count=len(jobs),
            token=plan["token"],
            note=note,
            sources=refs,
            references=refs,
            shared=0,
        )
        extracts.enqueue(db, project, person, id, actor, book, design, bindings, group=details)
        runs.append(id)
    return dict(group=batch, runs=runs)


def progress(db, receipt):
    if not receipt.get("assembly"):
        return {}
    project = receipt["project"]
    jobs = extract_groups.status(db, project, receipt["group"])["items"]
    if [j["id"] for j in jobs] != receipt["runs"]:
        raise ValueError("转版联调组不完整，请核查备份")
    rows = [
        dict(id=j["id"], scene=j["scene"], state=j["state"], step=j["step"], rows=j["rows"]) for j in jobs
    ]
    found = db.execute(
        """SELECT * FROM extract_merges WHERE project=?
        AND json_extract(config,'$.group')=? AND json_extract(config,'$.target')=?
        ORDER BY rowid DESC LIMIT 1""",
        (project, receipt["group"], receipt["assembly"]["target"]),
    ).fetchone()
    return dict(siblings=rows, merged=found["id"] if found and found["output"] else "")


def product(service, db, project, receipt, chosen):
    origin = receipt["assembly"]
    original = extract_merge.get(db, project, origin["prior"])
    if original["sha"] != origin["stamp"] or not receipt["merged"]:
        raise ValueError("请先核对原联调组全部分支并生成合并送测材料")
    request = dict(group=receipt["group"], target=origin["target"])
    fresh = extract_merge.plan(service, db, project, request)
    job = extract_merge.get(db, project, receipt["merged"])
    cfg = json.loads(job["config"])
    if (
        job["state"] != "ready"
        or job["token"] != fresh["token"]
        or cfg != fresh["config"]
        or not json.loads(job["review"]).get("note")
        or not job["output"]
        or cfg["rows"] != origin["rows"]
        or cfg["keys"] != origin["keys"]
        or set(cfg["omitted"]) != set(origin["omitted"])
        or cfg["digest"] != receipt["digest"]
        or cfg["version"] != receipt["version"]
        or cfg["date"] != receipt["date"]
    ):
        raise ValueError("合并送测产出与核准的场景、范围或版本不一致")
    extract_merge.current(service, db, project, cfg)
    for i, (actual, expected) in enumerate(zip(cfg["parts"], origin["parts"], strict=True)):
        row = extracts._get(db, project, actual["id"])
        settings = json.loads(row["config"])
        doc = materials.get(db, project, row["output"])
        if (
            actual["id"] != receipt["runs"][i]
            or any(actual[k] != expected[k] for k in ("rows", "scene", "where"))
            or spec.digest(settings["bindings"]) != expected["bindings"]
            or spec.digest(settings["sql"]) != expected["sql"]
            or doc.get("extractId") != row["id"]
            or doc["sha"] != (chosen["sha"] if expected["changed"] else expected["sha"])
        ):
            raise ValueError("分支输出、场景顺序、取数绑定或原逻辑发生变化")
        for b in settings["bindings"]:
            src = materials.get(db, project, b["source"]["id"])
            if src["sha"] != b["sha"]:
                raise ValueError("联调快照登记已变化")
            materials.verify(service, project, src)
        materials.verify(service, project, doc)
        with extracts.evidence(service, project, row):
            pass
    doc = materials.get(db, project, job["output"])
    if doc.get("mergeId") != job["id"] or doc["etlKeys"] != origin["keys"]:
        raise ValueError("合并送测材料的登记不符")
    materials.verify(service, project, doc)
    before = json.loads(original["summary"])
    if any(
        json.loads(job["summary"])[k] != before[k]
        for k in ("selected", "missing", "covered", "reused", "rows", "duplicate", "conflict")
    ):
        raise ValueError("跨场景主键或来源覆盖发生变化，请重新核查")
    with extracts.evidence(service, project, job):
        pass
    return doc, job["sha"], cfg["rows"]

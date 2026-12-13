"""Project-owned acceptance controls executed before an interview writes a Mapping version."""

from __future__ import annotations

import json
import time
import zlib
from uuid import uuid4
from . import (
    local_model,
    mapping_excel,
    standard_spec as spec,
    standards,
    trial_compute,
    trial_sheet,
    trial_example,
    trial_seed,
    trial_probe,
    trial_cases,
    team,
)
from .reconciliation import required

SCHEMA = """
CREATE TABLE IF NOT EXISTS meeting_trials(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),series TEXT NOT NULL,
 number INTEGER NOT NULL,revision INTEGER NOT NULL,created INTEGER NOT NULL,actor TEXT NOT NULL,member TEXT NOT NULL,
 fingerprint TEXT NOT NULL,stamp TEXT NOT NULL,state TEXT NOT NULL,demo INTEGER NOT NULL,
 summary TEXT NOT NULL,payload BLOB NOT NULL,digest TEXT NOT NULL,
 UNIQUE(project,series,number), UNIQUE(project,series,revision)
);
CREATE INDEX IF NOT EXISTS trial_project ON meeting_trials(project,created);
"""
BASIC = "id,series,number,revision,created,actor,state,demo,digest"
DESIGN = {"trialTemplate", "trialInspect", "trialRun"} | trial_seed.OPS | trial_probe.OPS
ARCHIVE = {"trialDetail", "trialList", "trialData", "trialReport", "trialGuide"}


def get(db, project, key):
    row = db.execute(
        "SELECT * FROM meeting_trials WHERE project=? AND id=?", (project, required(key, 40))
    ).fetchone()
    if not row:
        raise ValueError("本项目找不到这次验算，请核对访谈记录")
    return row


def read(row):
    try:
        packet = standards.unpack(row["payload"])
        if (
            spec.digest([{k: v for k, v in dict(row).items() if k not in ("digest", "payload")}, packet])
            != row["digest"]
        ):
            raise ValueError("验算结果与记录摘要不一致，请核实项目备份")
    except (zlib.error, json.JSONDecodeError, UnicodeError):
        raise ValueError("验算记录损坏，请还原项目备份") from None
    return packet


def header(row):
    return {k: row[k] for k in BASIC.split(",")} | dict(
        demo=bool(row["demo"]), stats=json.loads(row["summary"])
    )


def last(db, project, series):
    return db.execute(
        "SELECT * FROM meeting_trials WHERE project=? AND series=? ORDER BY number DESC LIMIT 1",
        (project, series),
    ).fetchone()


def apply(service, db, project, book, impact, series, analysis, replay=False, person=None):
    """An opted-in series must re-run after editing. We never promote a stale pass."""
    row = last(db, project, series)
    if not row:
        return
    current = row["fingerprint"] == impact["proof"]
    if replay and impact["summary"]["ready"]:
        if not current or row["state"] != "通过":
            raise ValueError("本组访谈已启用业务验算，请按本次预检结果重新验算并全部通过")
        if person and row["member"] == person.id:
            raise team.Denied("验算经办人不能独立复核这次取数")
        packet = read(row)
        data = packet["data"]
        design = trial_compute.design_for(db, project, book, impact, data["date"])
        schema = trial_sheet.schema(project, series, analysis, design)
        if schema != packet["schema"]:
            raise ValueError("业务样例适用结构已变化，请重新验算")
        live = trial_compute.evaluate(service.root, design, impact, data)
        if live != packet["result"] or live["stats"]["status"] != "通过":
            raise ValueError("本次验算与原有结果不一致，请重新核实")
    info = header(row) | dict(current=current)
    reference = read(row)["comparison"]
    if reference and not reference["same"]:
        impact["risk"].append("本轮输入、定义或业务预期已有变化，请核实变更依据，不能据此断言原差异已修复")
    if row["demo"]:
        impact["risk"].append("样例为合成演练，不能代替实际业务确认和全量测试")
    if not current or row["state"] != "通过":
        impact["risk"].append("上轮验算未通过或映射已调整，未取得本轮有效结论")
    impact["trial"] = info
    impact["proof"] = spec.digest([impact["proof"], info])
    trial_cases.apply(db, row, impact, replay)


def verify(db, project, packet):
    ref = packet.get("impact", {}).get("trial") or packet.get("trial")
    if ref:
        row = get(db, project, ref["id"])
        if row["digest"] != ref["digest"] or row["series"] != ref["series"]:
            raise ValueError("交接引用的样例验算记录已变化")
        read(row)
        trial_cases.verify(db, project, ref["series"], packet.get("impact", {}).get("trialArchive", []))


def _schema(db, project, book, impact, analysis, series):
    design = trial_compute.design_for(db, project, book, impact, analysis["source"]["day"])
    return trial_sheet.schema(project, series, analysis, design)


def _sample(db, project, series, body, schema):
    origin = body.get("mode")
    example = trial_example.make(schema)
    parent = ""
    if origin == "repeat":
        prev = get(db, project, body.get("trialId"))
        if prev["series"] != series or prev["stamp"] != schema["stamp"]:
            raise ValueError("原样例不属于本次访谈或列定义不同，请按新模板核实后再导入")
        data = read(prev)["data"]
        parent = prev["id"]
    elif origin == "practice" and example:
        data = example
    elif origin == "upload":
        data = trial_sheet.parse(body.get("file"), schema)
    else:
        raise ValueError("请回填业务样例工作簿，或选择同组的历史验算")
    return data, parent, trial_example.is_demo(data, example)


def _comparison(prev, packet):
    if not prev:
        return {}
    original = read(prev)
    prior = {c["id"]: c for c in original["result"]["items"]}
    after = {c["id"]: c for c in packet["result"]["items"]}
    before = original["data"]
    data = packet["data"]
    # A revised expected value can explain a green result but is not proof of a correction.
    identical = (
        before["inputs"] == data["inputs"]
        and before["date"] == data["date"]
        and packet["schema"] == original["schema"]
    )
    fields = ("id", "expect", "field", "reason", "values")
    same = identical and [[v.get(k) for k in fields] for v in data["cases"]] == [
        [v.get(k) for k in fields] for v in before["cases"]
    ]
    comparison = dict(id=prev["id"], number=prev["number"], same=same, sameInput=identical)
    if not same:
        old = {v["id"]: v for v in before["cases"]}
        new = {v["id"]: v for v in data["cases"]}
        comparison.update(
            added=[k for k in new if k not in old],
            removed=[k for k in old if k not in new],
            edited=[k for k in new if k in old and any(new[k].get(f) != old[k].get(f) for f in fields)],
        )
        if (
            comparison["added"]
            and not comparison["removed"]
            and not comparison["edited"]
            and before["date"] == data["date"]
            and original["schema"] == packet["schema"]
        ):
            extra = []
            for i, (was, now) in enumerate(zip(before["inputs"], data["inputs"], strict=True)):
                found = {r["id"]: r["values"] for r in now}
                if any(found.get(r["id"]) != r["values"] for r in was):
                    break
                if i:
                    known = {r["id"] for r in was}
                    extra.extend(f"关联输入{i} · {k}" for k in found if k not in known)
            else:
                comparison["preserved"] = len(old)
                comparison["lookups"] = extra
    if same and after:
        comparison.update(
            fixed=[k for k, v in prior.items() if v["issue"] and not after[k]["issue"]],
            regressed=[k for k, v in prior.items() if not v["issue"] and after[k]["issue"]],
            remaining=[k for k, v in prior.items() if v["issue"] and after[k]["issue"]],
        )
    return comparison


def handle(service, db, project, person, body, series, revision, book, impact, packet):
    from . import meetings

    op = body["op"]
    analysis = packet["analysis"]
    if op in trial_probe.OPS:
        observed = get(db, project, body.get("trialId"))
        prev = last(db, project, series)
        if not prev or prev["id"] != observed["id"] or observed["fingerprint"] != impact["proof"]:
            raise ValueError("请按当前取数设计重新验算后，再检查最近一轮的样例")
        run = read(observed)
        if observed["state"] != "通过":
            raise ValueError("先处理业务验算差异并通过，再检查样例能检出哪些错误")
        design = trial_compute.design_for(db, project, book, impact, run["data"]["date"])
        if trial_sheet.schema(project, series, analysis, design) != run["schema"]:
            raise ValueError("样例适用结构已变化，请重新验算")
        db.rollback()
        return trial_probe.check(service.root, design, impact, analysis, run, header(observed), body)
    if op in trial_seed.OPS:
        design = trial_compute.design_for(db, project, book, impact, body.get("day"))
        schema = trial_sheet.schema(project, series, analysis, design)
        db.rollback()
        return trial_seed.plan(design, schema, impact, analysis, body)
    schema = _schema(db, project, book, impact, analysis, series)
    if op == "trialTemplate":
        return standards.download(
            mapping_excel.write_workbook(trial_sheet.sheets(schema)), "RegPilot-Examples-" + series[:8]
        )
    data, parent, demo = _sample(db, project, series, body, schema)
    demo = (
        demo
        or schema["target"]["table"] in ("RPT_LOAN_TRACE", "RPT_LOAN_REL")
        or "合成练习" in analysis["source"]["title"]
    )
    prev = last(db, project, series)
    token = spec.digest(
        [project, series, revision, impact["proof"], schema, data, parent, prev["digest"] if prev else ""]
    )
    if op == "trialInspect":
        return dict(
            data=data,
            schema=schema,
            demo=demo,
            token=token,
            previous=header(prev) if prev else None,
            comparison=_comparison(prev, dict(schema=schema, data=data, result=dict(items=[])))
            if prev
            else {},
        )
    if body.get("confirmed") is not True or body.get("token") != token:
        raise ValueError("请核实来源、数据与预期并确认本轮验算，输入变更后需重新检查")
    actor = person.name if person else standards.actor(body)
    design = trial_compute.design_for(db, project, book, impact, data["date"])
    result = trial_compute.evaluate(service.root, design, impact, data)
    stats = result["stats"]
    number = (prev["number"] if prev else 0) + 1
    cited = sorted({n for link in result["links"] for n in link["refs"]})
    quotes = {"P" + str(n): analysis["lines"][n - 1] for n in cited}
    run = dict(schema=schema, data=data, result=result, parent=parent, quotes=quotes)
    run["comparison"] = _comparison(prev, run)
    record = dict(
        id=uuid4().hex,
        project=project,
        series=series,
        number=number,
        revision=revision,
        created=int(time.time()),
        actor=actor,
        member=person.id if person else "",
        fingerprint=impact["proof"],
        stamp=schema["stamp"],
        state=stats["status"],
        demo=int(demo),
        summary=spec.dump(stats),
    )
    digest = spec.digest([record, run])
    db.execute(
        """INSERT INTO meeting_trials VALUES(:id,:project,:series,:number,:revision,:created,:actor,:member,
        :fingerprint,:stamp,:state,:demo,:summary,:payload,:digest)""",
        record | dict(payload=standards.pack(run), digest=digest),
    )
    trial_cases.capture(db, record | dict(digest=digest), run)
    apply(service, db, project, book, impact, series, analysis)
    from . import meeting_boundary

    meeting_boundary.apply(analysis, packet["plan"], impact)
    packet["trial"] = impact["trial"]
    saved = meetings.save(
        db,
        project,
        person,
        series,
        revision,
        body | dict(note=f"业务样例第 {number} 轮 · {stats['status']} · 同步保存取数草稿"),
        "草稿",
        packet,
    )
    return dict(record=saved, impact=impact, trial=run | dict(header=header(record | dict(digest=digest))))


def _guide(packet, enabled):
    ideas = packet["result"]["guide"][:]
    mode = "基于验算结果和覆盖缺口"
    choices = list(dict.fromkeys(v["kind"] for v in ideas))
    if enabled and len(choices) > 1:
        try:
            counts = {k: sum(i["kind"] == k for i in ideas) for k in choices}
            selection = local_model._generate(
                "选择最优先复核的数据测试问题类别。优先处理阻断、范围和取数差异，仅选已有分类。",
                {"分类和数量": counts},
                {"kind": {"type": "string", "enum": choices}},
                48,
            )["kind"]
            if selection not in choices:
                raise ValueError
            ideas.sort(key=lambda i: i["kind"] != selection)
            mode = local_model.status()["model"] + " · 仅按分类计数排序"
        except (ValueError, KeyError):
            mode = "模型未返回有效分类，保留检查顺序"
    return dict(mode=mode, items=ideas)


def archive(db, project, body):
    op = body["op"]
    row = get(db, project, body.get("trialId"))
    if op == "trialList":
        return dict(
            items=[
                header(r)
                for r in db.execute(
                    f"SELECT {BASIC},summary FROM meeting_trials WHERE project=? AND series=? ORDER BY number DESC",
                    (project, row["series"]),
                )
            ]
        )
    packet = read(row)
    if op == "trialGuide":
        db.rollback()
        return _guide(packet, body.get("model") is True)
    if op == "trialDetail":
        return packet | dict(header=header(row))
    if op == "trialData":
        raw = mapping_excel.write_workbook(trial_sheet.sheets(packet["schema"], packet["data"]))
        return standards.download(raw, "RegPilot-Examples-" + row["series"][:8] + f"-N{row['number']}")
    from . import trial_report

    return trial_report.workbook(header(row), packet)

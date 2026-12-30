"""Project-isolated reference module. No dependency from the delivery path on this library."""

from __future__ import annotations
import io
import json
from functools import lru_cache

from . import (
    atlas_catalog as cat,
    atlas_dictionary,
    atlas_examples,
    atlas_ingest,
    atlas_screen,
    operations,
    pageindex_local,
    team,
)
from .atlas_catalog import dump, digest
from .handover import Download
from .reconciliation import required
from .workbench import checked

RIGHTS = {
    "catalog": ("read", ""),
    "detail": ("read", ""),
    "page": ("read", ""),
    "dictionary": ("read", ""),
    "compare": ("read", ""),
    "wiki": ("read", ""),
    "article": ("read", ""),
    "search": ("read", ""),
    "ask": ("read", "查证专业知识库"),
    "template": ("read", ""),
    "sample": ("analysis", "载入专业知识库演练"),
    "upload": ("analysis", "知识原件建索引"),
    "discard": ("analysis", "移除知识草稿"),
    "publish": ("publish", "复核知识原件"),
    "withdraw": ("publish", "撤回知识版本"),
    "original": ("internal", "导出知识原件"),
    "export": ("internal", "导出知识 Wiki"),
    "extract": ("internal", "导出标准字典"),
}


@lru_cache(1)
def example_text():
    out = set()
    for b in atlas_examples.samples():
        _, ext, raw = atlas_ingest.load(b)
        pages = atlas_ingest.build(b["meta"], ext, raw, b)[1]
        out.add(digest([p["sha"] for p in pages]))
    return out


def prepare(body):
    info = cat.metadata(body.get("meta"))
    name, ext, raw = atlas_ingest.load(body)
    summary, pages, tree, terms, model = atlas_ingest.build(info, ext, raw, body)
    sha = digest(raw)
    stamp = digest([info, name, sha, summary, [(p["sha"], p["method"], p["label"]) for p in pages], tree])
    demo = digest([p["sha"] for p in pages]) in example_text()
    return info, name, raw, summary, pages, tree, terms, model, sha, stamp, demo


def verify_snapshot(db, row):
    file = db.execute("SELECT source,tree FROM atlas_files WHERE doc=?", (row["id"],)).fetchone()
    if not file or digest(file["source"]) != row["sha"]:
        raise ValueError("原件摘要不符，无法收录")
    units = []
    for page in db.execute("SELECT * FROM atlas_pages WHERE doc=? ORDER BY n", (row["id"],)):
        if digest(page["text"]) != page["sha"] or page["n"] != len(units) + 1:
            raise ValueError("页文位置或摘要已变化，请重新上传")
        units.append((page["sha"], page["method"], page["label"]))
    actual = digest(
        [
            json.loads(row["metadata"]),
            row["filename"],
            row["sha"],
            json.loads(row["summary"]),
            units,
            json.loads(file["tree"]),
        ]
    )
    if actual != row["stamp"]:
        raise ValueError("索引与送审版本不符，请重新上传")


def insert(db, params, project, space, actor, person, parent="", preset=False):
    info, name, raw, summary, pages, tree, terms, model, sha, stamp, demo = params
    key = cat.uid()
    revision = 1
    series = key
    if parent:
        prior = cat.select(db, project, person, parent)
        if (
            prior["kind"] != info["kind"]
            or prior["space"] != space
            or prior["project"] != project
            or prior["state"] == "草稿"
            or bool(prior["demo"]) != demo
            or prior["demo"]
        ):
            raise ValueError("须基于同一知识库、同一归属的已收录原件建立新版")
        if db.execute(
            "SELECT 1 FROM atlas_docs WHERE series=? AND revision>?", (prior["series"], prior["revision"])
        ).fetchone():
            raise ValueError("此资料已有后续版本，请打开最新版本")
        prev = json.loads(prior["metadata"])
        if prev["first"] and (not info["first"] or info["first"] < prev["first"]):
            raise ValueError("新版生效日不得早于原版，历史资料可单独建档")
        if stamp == prior["stamp"]:
            raise ValueError("版本属性与原件未改变")
        series = prior["series"]
        revision = prior["revision"] + 1
    if (
        not parent
        and not preset
        and db.execute(
            "SELECT 1 FROM atlas_docs WHERE space=? AND sha=? AND kind=?", (space, sha, info["kind"])
        ).fetchone()
    ):
        raise ValueError("此范围已有相同原件，请先查阅原有版本")
    if demo and space == "*":
        raise ValueError("合成样例仅在项目演练区使用")
    if preset and not demo:
        raise ValueError("未识别到内置合成示例")
    created = cat.now()
    db.execute(
        """INSERT INTO atlas_docs(id,project,space,kind,series,revision,previous,actor,member,created,state,version,published,reviewer,
           title,filename,sha,bytes,stamp,metadata,summary,demo)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            key,
            project,
            space,
            info["kind"],
            series,
            revision,
            parent,
            actor,
            person.id if person else "",
            created,
            "已发布" if preset else "草稿",
            1,
            created if preset else 0,
            "合成演练" if preset else "",
            info["title"],
            name,
            sha,
            len(raw),
            stamp,
            dump(info),
            dump(summary),
            int(demo),
        ),
    )
    db.execute("INSERT INTO atlas_files VALUES(?,?,?)", (key, raw, dump(tree)))
    db.executemany(
        "INSERT INTO atlas_pages VALUES(?,?,?,?,?,?,?)",
        ((key, p["n"], p["title"], p["label"], p["method"], p["text"], p["sha"]) for p in pages),
    )
    db.executemany("INSERT INTO atlas_terms VALUES(?,?,?,?,?)", ((key, *t) for t in terms))
    atlas_dictionary.store(db, key, model)
    from . import atlas_index

    atlas_index.build(db, key, pages)
    cat.event(db, dict(id=key, project=project, stamp=stamp), actor, "演练入库" if preset else "上传建索引")
    return dict(id=key, demo=demo)


def upload(service, project, actor, person, body):
    space = cat.visibility(body.get("space", "project"), person, project)
    if space == "*" and body.get("shared") is not True:
        raise ValueError("请单独确认原件已获公司范围使用授权并完成内容检查")
    parent = checked(body.get("parent", ""), 40)
    params = prepare(body)
    if space == "*" and params[0].get("institution"):
        raise ValueError("客户专属字典仅限项目使用，公司范围请另行上传获授权的通用资料")
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        return insert(db, params, project, space, actor, person, parent)


def sample(db, project, actor, person):
    records = []
    db.execute("BEGIN IMMEDIATE")
    for body in atlas_examples.samples():
        row = db.execute(
            """SELECT id FROM atlas_docs WHERE space=? AND demo=1 AND kind=? AND state='已发布' ORDER BY created DESC LIMIT 1""",
            (project, body["meta"]["kind"]),
        ).fetchone()
        records.append(
            row["id"]
            if row
            else insert(db, prepare(body), project, project, actor, person, preset=True)["id"]
        )
    return dict(ids=records)


def mutate(db, project, person, actor, body, op):
    db.execute("BEGIN IMMEDIATE")
    row = cat.select(db, project, person, body.get("id"))
    if row["project"] != project:
        raise ValueError("请在资料所属项目中办理")
    if (
        row["stamp"] != body.get("stamp")
        or row["version"] != body.get("version")
        or body.get("confirmed") is not True
    ):
        raise ValueError("资料或复核状态已变动，请重新打开并确认")
    if op == "discard":
        if row["state"] != "草稿":
            raise ValueError("仅可移除尚未发布的草稿")
        if person and row["member"] != person.id and not person.admin:
            raise team.Denied("仅上传人和管理员可移除此草稿")
        cat.event(db, row, actor, "移除草稿")
        db.execute("DELETE FROM atlas_docs WHERE id=?", (row["id"],))
        return dict(id=row["id"])
    if row["space"] == "*" and body.get("shared") is not True:
        raise ValueError("此操作将影响全公司可见的资料，请再次核实范围")
    note = required(body.get("note"), 420, "请记录核对依据或撤回原因")
    if op == "publish":
        if row["state"] != "草稿":
            raise ValueError("请选择待核阅的原件")
        if person and row["member"] == person.id:
            raise team.Denied("由另一名有复核权的成员核对原件与索引")
        verify_snapshot(db, row)
        atlas_screen.guard(db, row, body, actor)
        db.execute(
            "UPDATE atlas_docs SET state='已发布',reviewer=?,published=?,version=version+1 WHERE id=?",
            (actor, cat.now(), row["id"]),
        )
        cat.event(db, row, actor, "核阅收录", note)
    else:
        if row["state"] != "已发布":
            raise ValueError("仅已发布知识可以撤回")
        db.execute("UPDATE atlas_docs SET state='已撤回',version=version+1 WHERE id=?", (row["id"],))
        cat.event(db, row, actor, "撤回", note)
    return dict(id=row["id"])


def evidence(db, key, n):
    if type(n) is not int or not 1 <= n <= 8000:
        raise ValueError("原文位置无效")
    row = db.execute("SELECT * FROM atlas_pages WHERE doc=? AND n=?", (key, n)).fetchone()
    if not row or digest(row["text"]) != row["sha"]:
        raise ValueError("原文页缺失或摘要已变动，请核实原件")
    return dict(row)


def detail(db, project, person, row):
    key = row["id"]
    tree = json.loads(db.execute("SELECT tree FROM atlas_files WHERE doc=?", (key,)).fetchone()[0])
    versions = [d for d in cat.catalog(db, project, person) if d["series"] == row["series"]]
    doc = next(v for v in versions if v["id"] == key)
    history = (
        [
            dict(r)
            for r in db.execute(
                "SELECT actor,created,event,note FROM atlas_events WHERE doc=? ORDER BY seq DESC", (key,)
            )
        ]
        if doc["local"]
        else []
    )
    pages = [
        dict(r)
        for r in db.execute(
            "SELECT n,title,label,method,length(text) chars FROM atlas_pages WHERE doc=? ORDER BY n", (key,)
        )
    ]
    allowed = not person or row["member"] != person.id
    return dict(
        doc=doc,
        tree=tree,
        pages=pages,
        versions=versions,
        history=history,
        review=allowed and doc["local"],
        discard=not person or row["member"] == person.id or person.admin,
        hits=(
            atlas_screen.inspect_doc(db, row)
            if row["space"] == "*" and row["state"] == "草稿"
            else atlas_screen.saved(db, row["id"])
        ),
    )


def handle(service, body, person=None):
    op = checked(body.get("op"), 24)
    if op not in RIGHTS:
        raise ValueError("未知知识库操作")
    project = checked(body.get("project"), 50)
    if person:
        person.require(project, RIGHTS[op][0])
    actor = person.name if person else required(body.get("actor", "本机操作人"), 50, "请设置操作人")
    with service.db() as db:
        operations._require_project(db, project)
    if op == "upload":
        return upload(service, project, actor, person, body)
    if op == "template":
        return atlas_examples.template(body.get("example") is True)
    with service.db() as db:
        if op == "catalog":
            day = cat.date(body.get("asof") or cat.clock(), False)
            return dict(
                docs=cat.catalog(db, project, person, day),
                collections=cat.LIBRARIES,
                agencies=cat.AGENCIES,
                runtime=pageindex_local.status(),
                asof=day,
            )
        if op == "sample":
            return sample(db, project, actor, person)
        if op in ("discard", "publish", "withdraw"):
            return mutate(db, project, person, actor, body, op)
        if op in ("search", "ask", "wiki", "article", "export"):
            from . import atlas_retrieve

            scope = cat.active(db, project, person, body)
            if op in ("wiki", "article", "export"):
                from . import atlas_wiki

                return atlas_wiki.handle(db, scope, op, body)
            return atlas_retrieve.run(db, scope, body, op == "ask")
        row = cat.select(db, project, person, body.get("id"))
        if op == "detail":
            return detail(db, project, person, row)
        if op == "page":
            return evidence(db, row["id"], body.get("n"))
        if op == "dictionary":
            return atlas_dictionary.browse(db, row, body)
        if op == "compare":
            from .atlas_revisions import compare

            return compare(db, row, cat.select(db, project, person, body.get("other")))
        if op == "extract":
            return atlas_dictionary.extract(db, row)
        if op == "original":
            raw = db.execute("SELECT source FROM atlas_files WHERE doc=?", (row["id"],)).fetchone()[0]
            if digest(raw) != row["sha"]:
                raise ValueError("原件摘要不符")
            ext = row["filename"].rpartition(".")[-1].lower()
            return Download(
                io.BytesIO(raw),
                len(raw),
                "RegPilot-Reference-" + row["sha"][:12] + "." + ext,
                "application/pdf" if ext == "pdf" else "application/octet-stream",
            )
    raise ValueError("知识操作不可用")

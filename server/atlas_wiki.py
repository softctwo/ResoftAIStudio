"""Dynamic local wiki and an offline linked Markdown package. All anchors are scoped at the time of access."""

from __future__ import annotations

from collections import defaultdict
import io
import re
from zipfile import ZipFile, ZIP_DEFLATED

from . import atlas_catalog as cat
from .handover import Download
from .reconciliation import required
from .workbench import checked


def entries(db, docs, q="", exclude=""):
    bykey = {}
    for d in docs:
        for k, v, kind, n in db.execute(
            "SELECT canonical,label,kind,n FROM atlas_terms WHERE doc=? ORDER BY n", (d["id"],)
        ):
            if k == exclude or q and q not in k:
                continue
            record = bykey.setdefault(k, dict(key=k, label=v, subjects=set(), kinds=set(), docs={}, hits=0))
            record["subjects"].add(kind)
            record["kinds"].add(d["kind"])
            if not record["docs"].get(d["id"]):
                record["docs"][d["id"]] = n
            record["hits"] += 1
            if len(bykey) > 200000:
                raise ValueError("主题过多，请按知识库、系统或制度缩小范围")
    return sorted(
        bykey.values(),
        key=lambda x: (
            -len(x["kinds"]),
            -len(x["docs"]),
            "主题" not in x["subjects"],
            "业务字段" not in x["subjects"],
            x["label"],
        ),
    )


def card(r):
    return dict(
        key=r["key"],
        label=r["label"],
        subjects=sorted(r["subjects"]),
        kinds=sorted(r["kinds"]),
        documents=len(r["docs"]),
        hits=r["hits"],
    )


def article(db, scope, body):
    from . import atlas_retrieve

    label = required(body.get("term"), 100, "请选择业务主题")
    target = cat.norm(label)
    refs = []
    for d in scope:
        for row in db.execute(
            "SELECT label,kind,n FROM atlas_terms WHERE doc=? AND canonical=? ORDER BY n=0, n",
            (d["id"], target),
        ):
            refs.append(
                dict(
                    doc=d["id"],
                    kind=d["kind"],
                    title=d["title"],
                    release=d["meta"]["release"],
                    n=row["n"],
                    subject=row["kind"],
                    label=row["label"],
                )
            )
    if not refs:
        raise ValueError("该主题已不在当前检索范围，请刷新目录")
    keys = {r["doc"] for r in refs}
    linked = [d for d in scope if d["id"] in keys]
    others = entries(db, linked, exclude=target)
    info = (
        atlas_retrieve.run(db, linked, dict(q=refs[0]["label"]), False)
        if atlas_retrieve.keywords(label) and len(target) >= 2
        else {"items": [], "flags": []}
    )
    return dict(
        label=refs[0]["label"],
        docs=len(keys),
        references=refs[:160],
        total=len(refs),
        items=info["items"][:16],
        alerts=info["flags"],
        related=[card(v) for v in others[:24]],
    )


def safe(v):
    return re.sub(r"[^\w\u3400-\u9fff ./（）、，。·-]", " ", str(v)).strip() or "未命名"


def export(db, docs, terms, body):
    if not docs or body.get("confirmed") is not True:
        raise ValueError("请确认导出范围及内部资料保管要求")
    if len(terms) > 6000 or len(docs) > 300 or sum(d["summary"]["characters"] for d in docs) > 12_000_000:
        raise ValueError("单次 Wiki 最多 300 份原件、6000 个主题和 1200 万字，请缩小范围")
    buffer = io.BytesIO()
    manifest = []
    links = defaultdict(dict)
    files = {d["id"]: f"D{i:04}" for i, d in enumerate(docs, 1)}
    lookup = {d["id"]: d for d in docs}
    for i, t in enumerate(terms, 1):
        for doc in t["docs"]:
            links[doc][t["key"]] = f"T{i:05}"
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:

        def write(path, content):
            encoded = ("\n".join(content) + "\n").encode()
            archive.writestr(path, encoded)
            manifest.append(dict(name=path, sha256=cat.digest(encoded), size=len(encoded)))

        root = [
            "# 监管交付专业知识库",
            "",
            "项目内部查阅。原件另存于受控沙箱。本包为所选范围与适用日期下的页文快照。",
            "",
            "合成演练" if docs[0]["demo"] else "现场资料",
            "",
            "## 文档",
        ]
        names = {t["key"]: safe(t["label"]) for t in terms}
        for d in docs:
            key = d["id"]
            path = files[key]
            root.append(f"- [[{path}|{safe(d['title'])}]] · {safe(d['meta']['release'])}")
            page = [
                "# " + safe(d["title"]),
                "",
                cat.LIBRARIES[d["kind"]]["name"] + " · " + safe(d["meta"]["release"]),
                "",
                "原件 SHA-256 " + d["sha"],
                "",
                "[[index|知识目录]]",
                "",
                "## 业务主题",
                "",
            ]
            page.extend(
                " · ".join(f"[[{links[key][k]}|{names[k]}]]" for k in list(links[key])[j : j + 10])
                for j in range(0, len(links[key]), 10)
            )
            for p in db.execute("SELECT * FROM atlas_pages WHERE doc=? ORDER BY n", (key,)):
                if cat.digest(p["text"]) != p["sha"]:
                    raise ValueError("索引原文校验失败，请核查原件")
                page.extend(["", f"## P{p['n']}", "", safe(p["label"]) + " · " + safe(p["method"]), ""])
                page.extend("    " + line for line in p["text"].split("\n"))
            write("sources/" + path + ".md", page)
        root += ["", "## 主题索引"]
        for i, t in enumerate(terms, 1):
            path = f"T{i:05}"
            title = names[t["key"]]
            root.append(f"- [[{path}|{title}]] · {len(t['docs'])} 份")
            page = [
                "# " + title,
                "",
                "[[index|知识目录]]  ·  " + " / ".join(sorted(t["subjects"])),
                "",
                "## 原文依据",
                "",
            ]
            related = {}
            for doc, n in t["docs"].items():
                point, suffix = (f"#P{n}", f"P{n}") if n else ("", "文档标签")
                page.append(f"- [[{files[doc]}{point}|{safe(lookup[doc]['title'])} · {suffix}]]")
                for k, file in links[doc].items():
                    if k != t["key"]:
                        related.setdefault(k, file)
                    if len(related) >= 24:
                        break
            page += ["", "## 同册主题", ""]
            page.extend(f"- [[{file}|{names[k]}]]" for k, file in list(related.items())[:24])
            write("topics/" + path + ".md", page)
        write("index.md", root)
        archive.writestr(
            "manifest.json",
            cat.dump(
                dict(
                    format="regpilot.wiki.v1",
                    asof=cat.date(body.get("asof") or cat.clock(), False),
                    files=manifest,
                    documents=[
                        dict(
                            name=files[d["id"]],
                            source=d["sha"],
                            stamp=d["stamp"],
                            kind=d["kind"],
                            revision=d["revision"],
                        )
                        for d in docs
                    ],
                )
            ),
        )
    buffer.seek(0)
    return Download(buffer, buffer.getbuffer().nbytes, "RegPilot-Wiki-" + cat.clock() + ".zip")


def handle(db, scope, op, body):
    if op == "article":
        return article(db, scope, body)
    if op == "export":
        return export(db, scope, entries(db, scope), body)
    q = cat.norm(checked(body.get("q", ""), 96))
    page = body.get("page", 1)
    if type(page) is not int or not 1 <= page <= 10000:
        raise ValueError("主题页码无效")
    terms = entries(db, scope, q)
    if body.get("cross") is True:
        terms = [t for t in terms if len(t["kinds"]) > 1]
    return dict(
        items=[card(t) for t in terms[(page - 1) * 40 : page * 40]], total=len(terms), examined=len(scope)
    )

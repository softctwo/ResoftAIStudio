"""Independent reference collections. A document revision, its original and its page anchors travel together."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import time
import unicodedata
from uuid import uuid4

from . import team
from .workbench import checked
from .reconciliation import required

LIBRARIES = {
    "dictionary": {"name": "系统数据字典", "roles": ["结构化字典", "数据模型", "业务说明", "接口规范"]},
    "regulation": {
        "name": "监管制度发文",
        "roles": ["监管发文", "填报说明", "采集规范", "校验规则", "政策问答", "补充通知"],
    },
    "product": {
        "name": "中软融鑫产品手册",
        "roles": ["产品手册", "操作手册", "部署手册", "技术支持手册", "版本说明", "接口手册", "常见问题"],
    },
}
AGENCIES = [
    "中国人民银行",
    "国家金融监督管理总局",
    "国家外汇管理局",
    "中国反洗钱监测分析中心",
    "中国人民银行征信中心",
    "地方金融管理部门",
    "人民银行分支机构",
    "金融监管总局派出机构",
    "其他监管机构",
]
SCHEMA = """
CREATE TABLE IF NOT EXISTS atlas_docs(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),space TEXT NOT NULL,
 kind TEXT NOT NULL,series TEXT NOT NULL,revision INTEGER NOT NULL,previous TEXT NOT NULL,
 actor TEXT NOT NULL,member TEXT NOT NULL,created INTEGER NOT NULL,
 state TEXT NOT NULL,version INTEGER NOT NULL,published INTEGER NOT NULL,reviewer TEXT NOT NULL,
 title TEXT NOT NULL,filename TEXT NOT NULL,sha TEXT NOT NULL,bytes INTEGER NOT NULL,
 stamp TEXT NOT NULL,metadata TEXT NOT NULL,summary TEXT NOT NULL,
 demo INTEGER NOT NULL,
 UNIQUE(series,revision)
);
CREATE INDEX IF NOT EXISTS atlas_scope ON atlas_docs(space,kind,state,series,revision);
CREATE INDEX IF NOT EXISTS atlas_digest ON atlas_docs(space,sha);
CREATE TABLE IF NOT EXISTS atlas_files(
 doc TEXT PRIMARY KEY REFERENCES atlas_docs(id) ON DELETE CASCADE,
 source BLOB NOT NULL,tree TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS atlas_pages(
 doc TEXT NOT NULL REFERENCES atlas_docs(id) ON DELETE CASCADE,
 n INTEGER NOT NULL,title TEXT NOT NULL,label TEXT NOT NULL,method TEXT NOT NULL,
 text TEXT NOT NULL,sha TEXT NOT NULL,
 PRIMARY KEY(doc,n)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS atlas_postings(
 doc TEXT NOT NULL REFERENCES atlas_docs(id) ON DELETE CASCADE,
 term TEXT NOT NULL,pages BLOB NOT NULL,PRIMARY KEY(doc,term)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS atlas_terms(
 doc TEXT NOT NULL REFERENCES atlas_docs(id) ON DELETE CASCADE,
 canonical TEXT NOT NULL,label TEXT NOT NULL,kind TEXT NOT NULL,n INTEGER NOT NULL,
 PRIMARY KEY(doc,canonical,kind,n)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS atlas_term_lookup ON atlas_terms(canonical,doc);
CREATE TABLE IF NOT EXISTS atlas_tables(
 doc TEXT NOT NULL REFERENCES atlas_docs(id) ON DELETE CASCADE,
 code TEXT NOT NULL,label TEXT NOT NULL,body TEXT NOT NULL,anchor TEXT NOT NULL,
 PRIMARY KEY(doc,code)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS atlas_fields(
 doc TEXT NOT NULL REFERENCES atlas_docs(id) ON DELETE CASCADE,
 tbl TEXT NOT NULL,code TEXT NOT NULL,label TEXT NOT NULL,datatype TEXT NOT NULL,
 comment TEXT NOT NULL,definition TEXT NOT NULL,domain TEXT NOT NULL,
 pk TEXT NOT NULL,nullable TEXT NOT NULL,anchor TEXT NOT NULL,seq INTEGER NOT NULL,
 PRIMARY KEY(doc,tbl,code)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS atlas_relations(
 doc TEXT NOT NULL REFERENCES atlas_docs(id) ON DELETE CASCADE,
 seq INTEGER NOT NULL,src TEXT NOT NULL,dst TEXT NOT NULL,shape TEXT NOT NULL,
 pairs TEXT NOT NULL,meaning TEXT NOT NULL,anchor TEXT NOT NULL,PRIMARY KEY(doc,seq)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS atlas_screen_hits(
 doc TEXT PRIMARY KEY,
 hits TEXT NOT NULL,
 updated INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS atlas_events(
 seq INTEGER PRIMARY KEY AUTOINCREMENT,doc TEXT NOT NULL,project TEXT NOT NULL,
 actor TEXT NOT NULL,created INTEGER NOT NULL,event TEXT NOT NULL,note TEXT NOT NULL,stamp TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS atlas_event_doc ON atlas_events(doc,seq);
"""


def now():
    return int(time.time())


def uid():
    return uuid4().hex


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(raw):
    if not isinstance(raw, bytes):
        raw = (raw if isinstance(raw, str) else dump(raw)).encode()
    return hashlib.sha256(raw).hexdigest()


def visible(v):
    # Ideographic spaces and non-breaking spaces occur in many official document titles.
    return v.replace("\u3000", " ").replace("\xa0", " ").isprintable()


def norm(v):
    return re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", v)).casefold()


def clock():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date().isoformat()


def date(v, optional=True):
    value = checked(v, 10)
    if not value and optional:
        return ""
    try:
        if dt.date.fromisoformat(value).isoformat() == value:
            return value
    except ValueError:
        pass
    raise ValueError("请以 YYYY-MM-DD 填写知识版本适用日期")


def metadata(raw):
    if not isinstance(raw, dict):
        raise ValueError("请补充文档分类和版本")
    kind = checked(raw.get("kind"), 20)
    if kind not in LIBRARIES or raw.get("role") not in LIBRARIES[kind]["roles"]:
        raise ValueError("请选择知识库和文档类型")
    title = required(raw.get("title"), 180, "请填写文档名称")
    release = required(raw.get("release"), 90, "请注明原件版本或发文文号")
    first = date(raw.get("first", ""))
    last = date(raw.get("last", ""))
    if first and last and first > last:
        raise ValueError("适用起始日期不得晚于结束日期")
    words = raw.get("topics", [])
    if not isinstance(words, list) or len(words) > 24:
        raise ValueError("最多指定 24 个业务主题")
    topics = {}
    for w in words:
        w = required(w, 48, "请核实业务主题")
        topics.setdefault(norm(w), w)
    identity = {}
    if kind == "dictionary":
        identity["vendor"] = required(raw.get("vendor"), 80, "请填写厂商或系统提供方")
        identity["system"] = required(raw.get("system"), 100, "请填写系统名称")
        identity["institution"] = checked(raw.get("institution", ""), 100)
    if kind == "regulation":
        agency = checked(raw.get("agency"), 64)
        if agency not in AGENCIES:
            raise ValueError("请选择监管机构类别")
        identity.update(
            agency=agency,
            issuer=checked(raw.get("issuer", ""), 120),
            region=checked(raw.get("region", ""), 70),
            regime=required(raw.get("regime"), 100, "请标注报送制度"),
        )
        if agency in AGENCIES[5:] and not identity["issuer"]:
            raise ValueError("请填写具体发文机构")
        if agency in AGENCIES[5:8] and not identity["region"]:
            raise ValueError("请填写适用辖区")
    if kind == "product":
        identity.update(
            product=required(raw.get("product"), 100, "请填写产品线"),
            module=required(raw.get("module"), 100, "请填写产品模块"),
        )
    if any(not visible(v) for v in [title, release, *identity.values(), *topics.values()]):
        raise ValueError("文档属性请使用单行可见文字")
    return dict(
        kind=kind,
        role=raw["role"],
        title=title,
        release=release,
        first=first,
        last=last,
        topics=list(topics.values()),
        **identity,
    )


def visibility(v, person, project):
    if v == "project":
        return project
    if v != "company":
        raise ValueError("请选择正确的资料范围")
    if person and not person.admin:
        raise team.Denied("公司资料由团队管理员在知识库单独登记")
    return "*"


def event(db, row, actor, action, note=""):
    db.execute(
        "INSERT INTO atlas_events(doc,project,actor,created,event,note,stamp) VALUES(?,?,?,?,?,?,?)",
        (row["id"], row["project"], actor, now(), action, note, row["stamp"]),
    )


def select(db, project, person, doc):
    key = checked(doc, 40)
    row = db.execute(
        """SELECT * FROM atlas_docs WHERE id=? AND
        (space=? OR (space='*' AND (state='已发布' OR (project=? AND ?))))""",
        (key, project, project, not person or "publish" in person.rights(project)),
    ).fetchone()
    if not row:
        raise ValueError("资料不在当前可查范围")
    return row


def public(row, project=None):
    return (
        dict(local=row["project"] == project)
        | {
            k: row[k]
            for k in (
                "id",
                "series",
                "previous",
                "revision",
                "actor",
                "created",
                "version",
                "published",
                "reviewer",
                "state",
                "kind",
                "title",
                "filename",
                "bytes",
                "sha",
                "stamp",
            )
        }
        | dict(
            space="company" if row["space"] == "*" else "project",
            demo=bool(row["demo"]),
            meta=json.loads(row["metadata"]),
            summary=json.loads(row["summary"]),
        )
    )


def catalog(db, project, person, asof=None):
    day = date(asof or clock(), False)
    docs = [
        public(row, project)
        for row in db.execute(
            """SELECT * FROM atlas_docs WHERE space=? OR (space='*' AND (state<>'草稿' OR (project=? AND ?)))
        ORDER BY revision DESC,created DESC,id""",
            (project, project, not person or "publish" in person.rights(project)),
        )
    ]
    selected = set()
    for d in docs:
        info = d["meta"]
        state = d["state"]
        d["current"] = False
        if state == "草稿":
            d["validity"] = "待核阅"
        elif info["first"] and info["first"] > day:
            d["validity"] = "未生效"
        elif d["series"] in selected:
            d["validity"] = "历史版"
        else:
            # An expired or withdrawn successor cannot silently revive a superseded policy.
            selected.add(d["series"])
            if state == "已撤回":
                d["validity"] = "已撤回"
            elif info["last"] and info["last"] < day:
                d["validity"] = "已到期"
            else:
                d["current"] = True
                d["validity"] = "适用" if info["first"] or info["last"] else "未注明日期"
    # Withdrawals must participate in version selection even when the caller may no longer read them.
    docs = [
        d
        for d in docs
        if d["state"] != "已撤回"
        or d["space"] == "project"
        or (d["local"] and (not person or "publish" in person.rights(project)))
    ]
    for d in docs:
        if not d["local"]:
            d.update(actor="", reviewer="")
    return sorted(docs, key=lambda r: (r["created"], r["revision"], r["id"]), reverse=True)


def active(db, project, person, body):
    kind = checked(body.get("kind", ""), 20)
    space = checked(body.get("space", ""), 20)
    if kind and kind not in LIBRARIES or space not in ("", "project", "company"):
        raise ValueError("检索范围无效")
    solo = checked(body.get("doc", ""), 40)
    demo = body.get("demo") is True
    facets = body.get("facets", {})
    if not isinstance(facets, dict) or set(facets) - {
        "vendor",
        "system",
        "institution",
        "agency",
        "regime",
        "issuer",
        "region",
        "module",
        "product",
        "release",
        "role",
    }:
        raise ValueError("不支持该筛选项")
    filters = {k: checked(v, 180) for k, v in facets.items() if v}
    return [
        d
        for d in catalog(db, project, person, body.get("asof"))
        if d["current"]
        and d["demo"] == demo
        and (not solo or d["id"] == solo)
        and (not kind or d["kind"] == kind)
        and (not space or d["space"] == space)
        and all(d["meta"].get(k) == v for k, v in filters.items())
    ]

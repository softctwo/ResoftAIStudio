"""共享发布前的敏感内容扫描。作者：张彦龙

在原有长号码、邮箱、连接串和本机路径之外，识别分隔后的证件号、分组账号片段、项目禁止词、
客户简称、账号后四位和中文地址。硬命中不得放行。禁止词、分隔证件号、账号片段、客户简称、
账号后四位和中文地址可在说明误报理由后放行，并写入审计。
"""

from __future__ import annotations

import json
import re
import time
import unicodedata

from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS knowledge_words(
 project TEXT PRIMARY KEY REFERENCES projects(id),
 words TEXT NOT NULL,
 updated INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_screen_audits(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 project TEXT NOT NULL,
 subject TEXT NOT NULL,
 actor TEXT NOT NULL,
 reason TEXT NOT NULL,
 hits TEXT NOT NULL,
 created INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS knowledge_screen_audits_project ON knowledge_screen_audits(project, created);
"""

_GROUPED_ACCOUNT = re.compile(r"(?<!\d)(?:\d{4}[\s\-]){2,}\d{4}(?!\d)")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ID_GROUP = re.compile(r"[\dXx]+")
_INTRA_SEP = set(" \t-_/·•")
_ALIAS_LABEL = re.compile(r"(?:客户简称|客户代称|机构简称)\s*[:：]\s*([^\s，。；、]{2,20})")
_ACCOUNT_TAIL = re.compile(r"(?:账号后四位|账号末四位|后四位|末四位|尾号)\s*[:：]?\s*(\d{4})(?!\d)")
_ADDRESS = re.compile(
    r"(?:[\u4e00-\u9fff]{2,12}(?:省|自治区))?"
    r"[\u4e00-\u9fff]{2,12}市"
    r"[\u4e00-\u9fff]{1,12}(?:区|县|旗)"
    r"[\u4e00-\u9fff0-9]{1,20}(?:路|街|道|巷|弄)"
    r"\d{1,6}号"
)


def _norm(text):
    return unicodedata.normalize("NFKC", text or "")


def _spaced_ids(folded):
    found = []
    for line in folded.splitlines():
        groups = list(_ID_GROUP.finditer(line))
        index = 0
        while index < len(groups):
            assembled = groups[index].group(0)
            cursor = index
            hit = ""
            while True:
                if cursor > index and len(assembled) == 18 and re.fullmatch(r"\d{17}[\dXx]", assembled):
                    hit = assembled
                    break
                if len(assembled) >= 18 or cursor + 1 >= len(groups):
                    break
                between = line[groups[cursor].end() : groups[cursor + 1].start()]
                if not between or any(char not in _INTRA_SEP for char in between):
                    break
                assembled += groups[cursor + 1].group(0)
                cursor += 1
            if not hit and cursor > index and len(assembled) == 15 and assembled.isdigit():
                hit = assembled
            if hit:
                found.append(hit)
                index = cursor + 1
            else:
                index += 1
    return found


def words(db, project):
    row = db.execute("SELECT words FROM knowledge_words WHERE project=?", (project,)).fetchone()
    if not row:
        return []
    try:
        data = json.loads(row["words"])
    except (TypeError, ValueError):
        return []
    return [item for item in data if isinstance(item, str) and item.strip()]


def save_words(db, project, raw):
    if not isinstance(raw, list):
        raise ValueError("禁止词须按列表提交")
    cleaned = []
    seen = set()
    for item in raw:
        word = checked(item, 40)
        if len(word) < 2:
            raise ValueError("禁止词至少 2 个字")
        key = _norm(word).casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(word)
    if len(cleaned) > 40:
        raise ValueError("每个项目最多登记 40 个禁止词")
    db.execute(
        "INSERT OR REPLACE INTO knowledge_words(project,words,updated) VALUES(?,?,?)",
        (project, json.dumps(cleaned, ensure_ascii=False), int(time.time())),
    )
    return cleaned


def _add(hits, kind, snippet, hard):
    snippet = (snippet or "").strip()
    if not snippet:
        return
    key = (kind, snippet, hard)
    if key in {(item["kind"], item["snippet"], item["hard"]) for item in hits}:
        return
    hits.append(dict(kind=kind, snippet=snippet, hard=hard))


def _tables(db):
    return {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _business_names(db):
    names = []
    if db is None:
        return names
    tables = _tables(db)
    if "customer_versions" in tables:
        for row in db.execute("SELECT DISTINCT system FROM customer_versions"):
            name = row["system"] if isinstance(row, dict) or hasattr(row, "keys") else row[0]
            if isinstance(name, str) and len(name.strip()) >= 2:
                names.append(name.strip())
    if "atlas_docs" in tables:
        for row in db.execute("SELECT metadata FROM atlas_docs"):
            raw = row["metadata"] if isinstance(row, dict) or hasattr(row, "keys") else row[0]
            try:
                info = json.loads(raw or "{}")
            except (TypeError, ValueError):
                continue
            name = str(info.get("institution") or "").strip()
            if len(name) >= 2:
                names.append(name)
    seen = set()
    unique = []
    for name in names:
        key = _norm(name).casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(name)
    return unique


def inspect(db, text, project=None, sensitive=None):
    raw = text or ""
    folded = _norm(raw).casefold()
    hits = []
    if sensitive:
        for match in sensitive.finditer(folded):
            snippet = match.group(0)
            if snippet.endswith(("=", ":", "：")):
                extra = re.match(r"\S+", folded[match.end() : match.end() + 40])
                if extra:
                    snippet += extra.group(0)
            _add(hits, "凭据或长号码", snippet[:80], True)
    if db is not None:
        for key, name in db.execute("SELECT id,name FROM projects"):
            label = _norm(name).casefold()
            if len(name) > 2 and label in folded:
                _add(hits, "项目名", name, True)
            if len(key) > 12 and key in folded:
                _add(hits, "项目编号", key, True)
        if project:
            for word in words(db, project):
                label = _norm(word).casefold()
                if label in folded:
                    _add(hits, "禁止词", word, False)
        for name in _business_names(db):
            label = _norm(name).casefold()
            if label in folded:
                _add(hits, "客户简称", name, False)
    for match in _ALIAS_LABEL.finditer(_norm(raw)):
        _add(hits, "客户简称", match.group(1), False)
    for match in _ACCOUNT_TAIL.finditer(folded):
        _add(hits, "账号后四位", match.group(0), False)
    for match in _ADDRESS.finditer(_norm(raw)):
        _add(hits, "中文地址", match.group(0), False)
    for item in _spaced_ids(folded):
        _add(hits, "分隔证件号", item, False)
    for match in _GROUPED_ACCOUNT.finditer(folded):
        piece = match.group(0)
        if _DATE.fullmatch(piece):
            continue
        digits = re.sub(r"\D", "", piece)
        if len(digits) >= 12:
            _add(hits, "账号片段", piece, False)
    return hits


def message(hits, override=True):
    parts = [f"{item['kind']}「{item['snippet']}」" for item in hits[:8]]
    extra = "" if len(hits) <= 8 else f" 等 {len(hits)} 处"
    text = "共享前发现敏感内容：" + "；".join(parts) + extra + "。请脱敏后再发布。"
    if override:
        text += "禁止词、分隔证件号、账号片段、客户简称、账号后四位和中文地址可在说明误报理由后放行。"
    return text


def enforce(hits, body):
    if not hits:
        return ""
    hard = [item for item in hits if item["hard"]]
    if hard:
        raise ValueError(message(hits))
    reason = checked(body.get("screenReason", ""), 200)
    if body.get("screenExempt") is True and len(reason) >= 4:
        return reason
    raise ValueError(message(hits))


def audit(db, project, subject, actor, reason, hits):
    db.execute(
        """INSERT INTO knowledge_screen_audits(project,subject,actor,reason,hits,created)
           VALUES(?,?,?,?,?,?)""",
        (
            project,
            subject or "",
            actor or "本机用户",
            reason,
            json.dumps(hits, ensure_ascii=False),
            int(time.time()),
        ),
    )


def preview(db, project, body, sensitive=None):
    keys = ["title", "area", "context", "solution", "acceptance", "release"]
    if body.get("kind") == "测试规则":
        keys.append("rules")
    text = " ".join(str(body.get(key, "") or "") for key in keys)
    return dict(hits=inspect(db, text, project, sensitive), words=words(db, project))

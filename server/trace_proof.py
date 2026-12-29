"""Resolve traceability references exclusively in one project and re-evaluate live evidence."""

from __future__ import annotations

import json
import re
from functools import cached_property
from . import customer, etl_design, meta_lineage, rule_conditions
from .intake import digest, encode
from .workbench import NAMES, checked

DATA = {"etl", "test", "compare", "detail", "compliance", "cross"}
DOCUMENT = {"weekly", "delivery", "metadata", "policy", "cause"}
FAMILY = {"字段与取数", "数据校验", "跨制度核对", "流程与交付", "不适用"}


def _contains(word, text):
    word = word.strip().casefold()
    if len(word) < 2:
        return False
    if not word.isascii():
        return word in text
    return re.search(r"(?<![a-z0-9_])" + re.escape(word) + r"(?![a-z0-9_])", text) is not None


def _reason(row, clause):
    sentence = clause["text"].casefold()
    if {row["target"].casefold(), row["field"].casefold()} & {
        t.casefold() for t in clause.get("targets", [])
    }:
        return 5, "解读任务提示同名目标"
    for i, (value, label) in enumerate(
        (
            (row["field"], "目标字段名"),
            (row["label"], "目标中文名"),
            (row["column"], "源字段名"),
            (row["sourceName"], "源字段含义"),
        )
    ):
        if value and _contains(value, sentence):
            return 4 - i, "原文含" + label
    return 0, ""


def _dedupe(items, limit=24):
    if not isinstance(items, list) or len(items) > limit or any(not isinstance(i, dict) for i in items):
        raise ValueError(f"每项要求最多选择 {limit} 个引用")
    seen = set()
    for i in items:
        key = (checked(i.get("kind"), 20), checked(i.get("id"), 40))
        if not key[1] or key in seen:
            raise ValueError("引用为空或重复，请重新选择")
        seen.add(key)
        yield key


class Proof:
    def __init__(self, db, project):
        self.db = db
        self.project = project
        self._known = {}
        self._snap = {}
        self._sources = {}
        self._signatures = {}

    @cached_property
    def version(self):
        return self.db.execute(
            "SELECT coalesce(max(version),0) FROM mapping_books WHERE project=?", (self.project,)
        ).fetchone()[0]

    @cached_property
    def book(self):
        if not self.version:
            return None
        version, data = meta_lineage.load(self.db, self.project, self.version)
        try:
            return etl_design.Workbook(data, version, "2000-01-01")
        except ValueError:
            return None

    @cached_property
    def mappings(self):
        if not self.book:
            return {}
        result = {}
        b = self.book
        for scene, (n, s) in b.scenes.items():
            table = b.tables.get(s[1])
            if not table or not table[1]:
                continue
            for row, v in b.links.get(scene, []):
                record = b.fields.get(s[1], {}).get(v[1])
                if not record or not record[1][2]:
                    continue
                line, t = record
                source = b.sources.get(tuple(i.casefold() for i in v[2:5]))
                key = scene, v[1]
                entry = dict(
                    version=b.version,
                    scene=scene,
                    name=s[2],
                    target=table[1] + "." + t[2],
                    targetId=v[1],
                    row=row,
                    field=t[2],
                    label=t[3],
                    column=v[4],
                    sourceName=source[3] if source else "",
                    system=v[2],
                    source=(v[3] + "." if v[3] else "") + v[4],
                    rule=v[5],
                )
                # Duplicate link keys are ambiguous. The editor must resolve them first.
                result[key] = None if key in result else entry
        return {k: r for k, r in result.items() if r}

    def _source(self, system, table, field):
        if not system or not table or not field:
            return None
        scope = system.casefold()
        if scope not in self._sources:
            self._sources[scope] = customer.latest(self.db, self.project, scope)
        asset = self._sources[scope]
        if not asset:
            return None
        address = (table + "." + field).casefold()
        k = scope, address
        if k not in self._snap:
            row = self.db.execute(
                """SELECT datatype,name,nullable,is_key,domain,note
                 FROM customer_fields WHERE asset=? AND address=? AND status!='移除'""",
                (asset["id"], address),
            ).fetchone()
            self._snap[k] = tuple(row) if row else "未匹配"
        return self._snap[k]

    def _signature(self, row):
        """Track operations, joins, source types and definitions, ignoring unrelated workbook changes."""
        k = row["scene"], row["targetId"]
        if k in self._signatures:
            return self._signatures[k]
        b = self.book
        scene = k[0]
        s = b.scenes[scene][1]
        t = b.fields[s[1]][k[1]][1]
        if not hasattr(self, "_rows"):
            self._rows = {line: v for items in b.links.values() for line, v in items}
        v = self._rows[row["row"]]
        defs = []
        for tbl, col in ((v[3], v[4]), (v[8], v[9]), (v[3], v[10]), (v[8], v[11])):
            if tbl and col:
                addr = v[2].casefold(), tbl.casefold(), col.casefold()
                defs.append([b.sources.get(addr), self._source(v[2], tbl, col)])
        related = b.codes.get(v[7]) if v[7] else None
        # Row numbers, editor and explanatory comments do not change executable semantics.
        core = [b.tables[s[1]][:3], s[:4], t[:7], v[:12], related, defs]
        self._signatures[k] = digest(encode(core))
        return self._signatures[k]

    def options(self, clause, q):
        matches = []
        for row in self.mappings.values():
            if q and q not in " ".join(str(v) for v in row.values()).casefold():
                continue
            score, why = _reason(row, clause)
            matches.append((-score, row["row"], row | dict(why=why)))
        matches.sort(key=lambda x: x[:2])
        return dict(
            version=self.version,
            total=len(matches),
            items=[v[2] for v in matches[:70]],
            incompatible=bool(self.version and not self.book),
        )

    def select(self, records):
        if not isinstance(records, list) or len(records) > 64:
            raise ValueError("每条要求最多关联 64 个映射字段")
        out = []
        seen = set()
        for ref in records:
            if (
                not isinstance(ref, dict)
                or type(ref.get("version")) is not int
                or ref["version"] != self.version
            ):
                raise ValueError("工作簿已变更，请刷新并核实映射")
            key = checked(ref.get("scene"), 200), checked(ref.get("targetId"), 200)
            row = self.mappings.get(key)
            if not row or key in seen:
                raise ValueError("所选字段不存在、取数行不唯一或重复选择")
            signature = self._signature(row)
            if ref.get("signature") and signature != ref["signature"]:
                raise ValueError("引用的取数定义已有变化，请重新选择该字段")
            out.append(row | dict(signature=signature))
            seen.add(key)
        return out

    def refresh(self, saved):
        out = []
        for ref in saved:
            key = ref["scene"], ref["targetId"]
            row = self.mappings.get(key)
            if not row or ref["signature"] != self._signature(row):
                out.append(ref | dict(stale=True))
            else:
                out.append(ref)
        return out

    def _evidence(self, kind, key):
        db = self.db
        project = self.project
        if kind == "task":
            row = db.execute(
                """SELECT t.id,t.kind,t.title,t.created,t.status,t.issues,t.reviewed,t.filename,
                 EXISTS(SELECT 1 FROM tasks link WHERE link.project=t.project AND link.batch=t.batch AND link.kind='etl' AND link.generated=1 AND t.kind IN ('test','compliance')) synthetic,
                 CASE WHEN t.kind IN ('test','compliance') AND json_valid(t.result) THEN json_array_length(t.result,'$.conditionGaps') END gaps,
                 x.state,x.id run,json_extract(x.config,'$.version') book,json_extract(x.config,'$.scene') scene,
                 json_extract(x.config,'$.family') family,json_extract(x.config,'$.round') revision,
                 json_extract(x.config,'$.demo') demo
                 FROM tasks t LEFT JOIN extract_runs x ON x.id=t.id AND x.project=t.project
                 WHERE t.id=? AND t.project=?""",
                (key, project),
            ).fetchone()
            if (
                row
                and row["kind"] in DATA | DOCUMENT
                and row["status"] in ("done", "waiting")
                and row["filename"]
            ):
                notes = []
                if row["status"] != "done":
                    notes.append("尚未复核")
                if row["kind"] in DATA and row["issues"]:
                    notes.append(f"仍有 {row['issues']} 项提示，需关联通过的复测")
                if row["gaps"]:
                    notes.append("条件规则未完整覆盖，请按原口径复测")
                if row["run"]:
                    newer = db.execute(
                        """SELECT 1 FROM extract_runs WHERE project=? AND state='ready'
                    AND json_extract(config,'$.family')=? AND json_extract(config,'$.round')>? LIMIT 1""",
                        (project, row["family"], row["revision"]),
                    ).fetchone()
                    if newer:
                        notes.append("已有更新的联调结果")
                    if row["demo"] and project != "huadong":
                        notes.append("合成演练不能作为本项目验收依据")
                qa = db.execute(
                    "SELECT family,revision,config,summary FROM quality_runs WHERE project=? AND id=? AND state='ready'",
                    (project, key),
                ).fetchone()
                exercise = False
                label_mode = "跨表勾稽" if row["kind"] == "cross" else "单表"
                if qa:
                    from . import quality_cases

                    gov = quality_cases.governed(db, project, qa["family"])
                    if gov:
                        if gov["run"] != key:
                            notes.append("分组整改未与本轮测试同步")
                        elif gov["pending"]:
                            notes.append(f"分组整改仍有 {gov['pending']} 组未核验")
                    config = json.loads(qa["config"])
                    exercise = config["demo"]
                    result = json.loads(qa["summary"])
                    if exercise and project != "huadong":
                        notes.append("合成演练不能作为本项目验收依据")
                    if reason := rule_conditions.barrier(config["plan"], result):
                        notes.append(reason)
                    if result["unchecked"] and any(not c["checked"] for c in result["counts"]):
                        notes.append("存在未实际执行的规则")
                    if result["coverage"]["priorRows"] and not result["coverage"]["covered"]:
                        notes.append(label_mode + "复测覆盖不完整")
                    if db.execute(
                        "SELECT 1 FROM quality_runs WHERE project=? AND family=? AND state='ready' AND revision>? LIMIT 1",
                        (project, qa["family"], qa["revision"]),
                    ).fetchone():
                        notes.append(
                            "已有更新的跨表勾稽结果" if row["kind"] == "cross" else "已有更新的单表测试结果"
                        )
                    if db.execute(
                        """SELECT 1 FROM quality_hits h JOIN cases c ON c.id=h.ticket
                      WHERE h.run=? AND c.project=? AND json_extract(c.content,'$.status')!='已关闭' LIMIT 1""",
                        (key, project),
                    ).fetchone():
                        notes.append("关联的测试问题尚未关闭")
                label = NAMES[row["kind"]] + (f" · {label_mode}第 {qa['revision']} 轮" if qa else "")
                if row["kind"] == "etl":
                    label = f"源表联调 · V{row['book']} / {row['scene']}" if row["run"] else "ETL 造数"
                return dict(
                    id=key,
                    kind=kind,
                    category=row["kind"],
                    title=row["title"],
                    detail=label,
                    time=row["created"],
                    issues=notes,
                    scene=row["scene"],
                    book=row["book"],
                    sample=bool(
                        exercise or row["demo"] or row["kind"] == "etl" and not row["run"] or row["synthetic"]
                    ),
                )
        elif kind == "batch":
            row = db.execute(
                """SELECT b.id,b.revision,b.demo,b.review,b.completed,json_extract(config,'$.name') title,
             json_extract(config,'$.date') date,json_extract(config,'$.scheme') scheme,json_extract(summary,'$.diff') diff,
             EXISTS(SELECT 1 FROM batch_runs p WHERE p.project=b.project AND p.family=b.family AND p.state='ready'
             AND p.revision>b.revision) newer FROM batch_runs b WHERE b.id=? AND b.project=? AND state='ready'""",
                (key, project),
            ).fetchone()
            if row:
                notes = []
                if not json.loads(row["review"]):
                    notes.append("批次尚未签收")
                if row["diff"]:
                    notes.append(f"存在 {row['diff']} 项差异，请关联零差异的复测")
                if row["newer"]:
                    notes.append("已有更新的核对结果")
                if row["demo"] and project != "huadong":
                    notes.append("合成演练不能作为本项目验收依据")
                return dict(
                    id=key,
                    kind=kind,
                    category="batch",
                    title=row["title"],
                    detail=f"交付批次 V{row['revision']} · {row['date']}",
                    time=row["completed"],
                    issues=notes,
                    cross=row["scheme"] == "跨制度",
                    sample=bool(row["demo"]),
                )
        elif kind == "case":
            row = db.execute(
                "SELECT updated,content,version FROM cases WHERE project=? AND id=?", (project, key)
            ).fetchone()
            if row:
                d = json.loads(row["content"])
                return dict(
                    id=key,
                    kind=kind,
                    category="case",
                    title=d["title"],
                    detail=d["category"] + " · " + d["status"],
                    time=row["updated"],
                    caseVersion=row["version"],
                    issues=[] if d["status"] == "已关闭" else ["关联问题未关闭"],
                    sample=False,
                )
        raise ValueError("本项目没有可供引用的成果或问题")

    def one(self, kind, key):
        if (kind, key) not in self._known:
            self._known[kind, key] = self._evidence(kind, key)
        return self._known[kind, key]

    def bind(self, items):
        return [self.one(*pair) for pair in _dedupe(items)]

    def search(self, kind, q):
        options = {
            "task": """SELECT id FROM tasks WHERE project=? AND status IN ('done','waiting') AND filename!=''
                AND kind NOT IN ('deploy','ssh','package') AND instr(lower(title||' '||kind||' '||id),?)>0 ORDER BY created DESC,rowid DESC""",
            "batch": """SELECT id FROM batch_runs WHERE project=? AND state='ready'
                AND instr(lower(json_extract(config,'$.name')||' '||id),?)>0 ORDER BY completed DESC,rowid DESC""",
            "case": """SELECT id FROM cases WHERE project=?
                AND instr(lower(json_extract(content,'$.title')||' '||id),?)>0 ORDER BY updated DESC,rowid DESC""",
        }
        if kind not in options:
            raise ValueError("请选择成果、批次或问题")
        results = self.db.execute(options[kind] + " LIMIT 61", (self.project, q)).fetchall()
        return dict(more=len(results) > 60, items=[self.one(kind, r["id"]) for r in results[:60]])

    def check(self, details, evidence, fields):
        kind = details["category"]
        problems = []
        if not details["owner"] or not details["due"]:
            problems.append("请填写责任人和计划日期")
        if not details["conclusion"]:
            problems.append("请填写适用性依据或完成说明")
        if any(row.get("stale") for row in fields):
            problems.append("取数或来源定义已变化，请重新核实对应字段")
        problems.extend(e["title"] + " · " + msg for e in evidence for msg in e["issues"])
        if kind == "不适用":
            if fields or evidence:
                problems.append("不适用条款请移除实施引用，在说明中保留判断依据")
            return problems
        if not details["action"] or not details["criteria"]:
            problems.append("请填写实施动作与验收标准")
        kinds = {e["category"] for e in evidence}
        if (
            self.project != "huadong"
            and kind in ("字段与取数", "数据校验", "跨制度核对")
            and evidence
            and not any(
                e["category"] in DATA | {"batch", "quality"} and not e.get("sample") for e in evidence
            )
        ):
            problems.append("合成或造数结果仅可作补充，请关联实际范围的核对、测试或联调成果")
        if kind == "字段与取数":
            if not fields:
                problems.append("请关联工作簿的具体目标字段")
            if not kinds & (DATA | {"batch", "quality"}):
                problems.append("请关联本项目的取数、测试或核对成果")
            if any(not r.get("rule") for r in fields):
                problems.append("映射仍有未填写的加工逻辑")
            for e in evidence:
                if e.get("scene") and not any(
                    m["version"] == e["book"] and m["scene"] == e["scene"] for m in fields
                ):
                    problems.append("联调成果的工作簿版本或场景与映射不符")
        elif kind == "数据校验" and not kinds & (
            {"test", "detail", "compare", "compliance", "cross", "batch", "quality"}
        ):
            problems.append("请关联数据测试、合规或核对成果")
        elif kind == "跨制度核对" and not (
            "cross" in kinds or any(e["kind"] == "batch" and e.get("cross") for e in evidence)
        ):
            problems.append("请关联跨制度校验成果")
        elif kind == "流程与交付" and not (details["proof"] or kinds & {"weekly", "delivery", "batch"}):
            problems.append("请填写可查验的纪要或签署记录编号，或关联交付成果")
        return list(dict.fromkeys(problems))

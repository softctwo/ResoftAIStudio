"""Compile one immutable Mapping scenario into an explicit, reviewable extraction plan.

All executable identifiers come from the bounded Mapping grammar. Interview text
and workbook filters never become free-form SQL. Source extracts are bound later.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass

from . import compose_contract, blueprint, etl_actions, mapping_engine as engine, mapping_store, volume_limits
from .workbench import checked
from .mapping_rules import is_period
from .etl_runtime import predicate, dependencies


def date_text(value):
    raw = checked(value, 10)
    try:
        if dt.date.fromisoformat(raw).isoformat() == raw:
            return raw
    except ValueError:
        pass
    raise ValueError("请指定有效的报送日期 YYYY-MM-DD")


def interview_question(scene, field):
    return "MI-" + hashlib.sha256(json.dumps([scene, field], ensure_ascii=False).encode()).hexdigest()[:20]


def _values(sheet):
    width = len(blueprint.LAYOUT[sheet["name"]].split())
    for i, raw in enumerate(sheet["rows"][1:], 2):
        if any(v.strip() for v in raw):
            yield i, [v.strip() for v in raw[:width]] + [""] * max(0, width - len(raw))


def _issue(sheet, line, message, advice, severity="error"):
    return dict(sheet=sheet, rowNo=line, message=message, suggestion=advice, severity=severity)


@dataclass
class Design:
    info: dict
    plan: engine._Plan | None
    sources: list
    where: str
    issues: list
    sql: str
    rows: list
    actions: list
    composition: dict | None = None

    def require(self):
        if not self.info["ready"]:
            issue = next(i for i in self.issues if i["severity"] == "error")
            raise ValueError(f"场景暂不能联调。{issue['sheet']} 第 {issue['rowNo']} 行，{issue['message']}")
        return self

    def detail(self):
        return dict(
            **self.info,
            **({"terms": self.composition["terms"]} if self.composition else {}),
            sources=self.sources,
            issues=self.issues[:2000],
            actions=self.actions,
            sql=self.sql,
            where=self.where,
            mappings=[
                {
                    k: r[k]
                    for k in (
                        "targetField",
                        "targetName",
                        "targetType",
                        "sourceTable",
                        "sourceField",
                        "rule",
                        "rowNo",
                        "key",
                        "required",
                    )
                }
                for r in self.rows
            ],
        )


class Workbook:
    def __init__(self, book, version, date):
        self.name = book["name"]
        self.date = date_text(date)
        self.version = version
        self.digest = hashlib.sha256(
            json.dumps(book, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        self.metadata = []
        self.meta_tag = ""
        self.advisories = defaultdict(list)
        self.tables = {}
        self.table_lines = {}
        self.source_lines = {}
        self.by_table = defaultdict(list)
        self.fields = defaultdict(dict)
        self.scenes = {}
        self.links = defaultdict(list)
        self.codes = defaultdict(dict)
        self.sources = {}
        self.issues = []
        self.pending = 0
        self.interview_blocks = {}
        data = {}
        names = list(blueprint.LAYOUT)[:6]
        for i, name in enumerate(names):
            if i >= len(book["sheets"]) or book["sheets"][i]["name"] != name:
                raise ValueError("请使用标准 IT-Mapping 工作簿，先按模板补齐前六张工作表")
            sheet = book["sheets"][i]
            if (
                not sheet["rows"]
                or sheet["rows"][0][: len(blueprint.LAYOUT[name].split())] != blueprint.LAYOUT[name].split()
            ):
                raise ValueError(name + "的表头与标准工作簿不同，请先按模板修复列名和顺序")
            data[name] = list(_values(sheet))
        for sheet in book["sheets"]:
            if sheet["name"] == "访谈问题":
                self.interview_blocks = {
                    row[0]: n
                    for n, row in _values(sheet)
                    if row[0].startswith("MI-")
                    and row[5] not in ("已解决", "已关闭", "已确认", "关闭", "完成")
                }
                self.pending = sum(
                    row[5] not in ("已解决", "已关闭", "已确认", "关闭", "完成") for _, row in _values(sheet)
                )
        # Reject ambiguous identifiers on their dependent scenarios only. Other independent tables
        # remain usable when interviews on another subject are still in progress.
        self.invalid = defaultdict(list)
        for i, name in enumerate(names):
            seen = set()
            for n, v in data[name]:
                key = tuple(v[: [1, 2, 1, 2, 3, 2][i]])
                if i == 1:
                    key = (v[1],)
                if i == 4:
                    key = tuple(x.casefold() for x in key)
                if not key[-1] or key in seen:
                    problem = _issue(name, n, "标识为空或重复", "按标准复合键补齐或消除重复项")
                    self.issues.append(problem)
                    scope = key if i == 4 else (key[0],)
                    self.invalid[(i, scope)].append(problem)
                seen.add(key)
                if i == 0:
                    self.tables[v[0]] = v
                    self.table_lines[v[0]] = n
                elif i == 1:
                    self.fields[v[0]][v[1]] = (n, v)
                elif i == 2:
                    self.scenes[v[0]] = (n, v)
                elif i == 3:
                    self.links[v[0]].append((n, v))
                elif i == 4:
                    self.sources[key] = v
                    self.source_lines[key] = n
                    self.by_table[key[:2]].append(v)
                elif i == 5:
                    self.codes[v[0]][v[1]] = v[2]
        self.combinations = compose_contract.catalog(book, self.scenes)
        for n, r in data["字段映射"]:
            if r[0] not in self.scenes:
                self.issues.append(_issue("字段映射", n, "场景ID 不存在", "对照取数场景修正编号"))
        for n, r in data["目标字段"]:
            if r[0] not in self.tables:
                self.issues.append(_issue("目标字段", n, "表ID 不存在", "对照目标表目录修正编号"))
        if sum(len(self.fields.get(v[1], {})) for _, v in self.scenes.values()) > 150_000:
            raise ValueError("所有场景合计超过 15 万个目标字段，请按主题拆分联调工作簿")
        if not self.scenes:
            self.issues.append(_issue("取数场景", 1, "没有取数场景", "请先维护目标表、字段及取数场景"))

    @classmethod
    def load(cls, service, project, body, *, hints=True):
        version = body.get("version")
        if type(version) is not int or version < 1:
            raise ValueError("请先归档并选择工作簿版本")
        book = mapping_store.load(service, project, version)["book"]
        workbook = cls(book, version, body.get("date"))
        if hints:
            from . import meta_lineage

            with service.db() as db:
                db.execute("BEGIN")
                meta_lineage.attach(db, project, workbook)
        return workbook

    def scene(self, key):
        if key not in self.scenes:
            raise ValueError("所选版本中没有此场景，请重新选择")
        n, s = self.scenes[key]
        issues = []
        for scope in ((0, (s[1],)), (2, (key,)), (3, (key,))):
            issues.extend(self.invalid.get(scope, ()))
        table = self.tables.get(s[1], ["", "", ""])
        fields = self.fields.get(s[1], {})
        links = self.links.get(key, [])
        assigned = set()
        indexes = {}
        rows = []
        if not table[1] or not fields:
            issues.append(_issue("取数场景", n, "未连接有效的目标表和字段", "核实目标表目录及目标字段表"))
        scene_limit = volume_limits.scene_fields()
        if not 2 <= len(fields) <= scene_limit:
            issues.append(
                _issue("取数场景", n, f"联调要求 2 至 {scene_limit} 个目标字段", "检查映射范围并按主题拆分")
            )
        if self.interview_blocks:
            for fid, (_, field) in fields.items():
                line = self.interview_blocks.get(interview_question(key, fid))
                if line:
                    issues.append(
                        _issue(
                            "访谈问题",
                            line,
                            "业务口径尚未确认 · " + field[2],
                            "核对访谈原话、处理结论和映射后重新确认",
                        )
                    )
        systems = defaultdict(set)
        for i, v in links:
            target = fields.get(v[1])
            if not target:
                issues.append(_issue("字段映射", i, "字段ID 未指向本目标表", "核对场景和字段ID"))
                continue
            assigned.add(v[1])
            line, t = target
            sourcekey = tuple(x.casefold() for x in v[2:5])
            source = self.sources.get(sourcekey)
            indexes[i] = dict(
                target=line,
                source=self.source_lines.get(sourcekey),
                complete=bool(v[3] and v[4]),
                missing=not v[5],
            )
            for scope in ((1, (v[1],)), (4, sourcekey), (5, (v[7],))):
                issues.extend(self.invalid.get(scope, ()))
            if v[3] and v[2]:
                systems[v[3].casefold()].add(v[2].casefold())
            if not t[4]:
                issues.append(_issue("目标字段", line, "缺少目标类型", "联调前请先确认落表类型、长度和精度"))
            if source and not source[4]:
                issues.append(
                    _issue(
                        "字段映射", i, "源字段缺少类型", "实际转换前请核实源端字符长度、精度与单位", "warning"
                    )
                )
            if v[4] and not source:
                issues.append(
                    _issue("字段映射", i, "源字段未登记", "请对照项目数据字典补充源字段目录", "warning")
                )
            rows.append(
                dict(
                    sheet="字段映射",
                    rowNo=i,
                    targetTable=table[1],
                    targetField=t[2],
                    targetName=t[3],
                    targetType=t[4],
                    key=t[5],
                    required=t[6],
                    sourceTable=v[3],
                    sourceField=v[4],
                    sourceName=source[3] if source else "",
                    sourceType=source[4] if source else "",
                    rule=v[5],
                    defaultValue=v[6] or (self.date.replace("-", "") if is_period(v[5]) else ""),
                    dictionary=v[7],
                    codes=self.codes.get(v[7], {}) if v[7] else {},
                    relatedTable=v[8],
                    relatedField=v[9],
                    joinKey=v[10],
                    relatedKey=v[11],
                    remark=v[12],
                )
            )
        combined = key in self.combinations or any(r["rule"] == compose_contract.COMPOSE for r in rows)
        composition = None
        if not combined and any(len(names) > 1 for names in systems.values()):
            issues.append(
                _issue("取数场景", n, "同一物理表名对应多个源系统", "请使用不同的库名前缀区分物理表")
            )
        for fid, (line, t) in fields.items():
            if fid not in assigned:
                issues.append(_issue("目标字段", line, "缺少字段映射 · " + t[2], "为当前场景补齐映射行"))
        eligible = 0
        sources = []
        plan = None
        where = sql = ""
        checked_rows = None
        if len(rows) > scene_limit:
            issues.append(_issue("取数场景", n, f"映射行超过 {scene_limit} 条", "请核对重复映射并拆分场景"))
        if combined and not any(i["severity"] == "error" for i in issues):
            try:
                compiled, diagnostics = compose_contract.for_workbook(self, key, rows)
                issues += diagnostics
                if compiled:
                    plan = compiled.plan
                    sources = compiled.sources
                    where = compiled.where
                    sql = compiled.sql
                    composition = compiled.composition
                    eligible = len(rows)
            except compose_contract.Invalid as e:
                issues.append(e.detail)
        elif not combined and 0 < len(rows) <= scene_limit:
            checked_rows = mapping_store.inspect(rows)
            issues += checked_rows["issues"]
            eligible = len(checked_rows["eligible"])
            if eligible == len(rows):
                _, plans = engine._compile(mapping_store.prepare(rows))
                if len(plans) == 1:
                    plan = plans[0]
        if combined:
            if plan is None and not any(i["severity"] == "error" for i in issues):
                issues.append(_issue("取数来源", 1, "组合场景无法生成计划", "核对来源与字段组成"))
        elif plan and plan.base:
            try:
                where, filters = predicate(s[3], plan.base, self.date)
                sources = dependencies(plan, filters)
            except ValueError as exc:
                issues.append(_issue("取数场景", n, "过滤条件需核实", str(exc)))
            if not any(f.key for f in plan.fields):
                issues.append(
                    _issue(
                        "取数场景", n, "未声明目标主键", "至少标记一个目标主键，联调会按组合键检查重复及缺失"
                    )
                )
            col_limit = volume_limits.material_cols()
            sqlite_limit = volume_limits.sqlite_columns()
            for r in sources:
                if len(r["fields"]) > col_limit:
                    issues.append(
                        _issue("取数场景", n, "源字段超过材料上限", f"每个源表最多使用 {col_limit} 列")
                    )
                if len(r["fields"]) + 1 > sqlite_limit:
                    issues.append(
                        _issue(
                            "取数场景",
                            n,
                            f"{r['table']} 装载列数超过 SQLite 执行上限 {sqlite_limit}",
                            "请减少联调字段或拆分场景",
                        )
                    )
            width = engine.projection_width(plan)
            if width > sqlite_limit:
                issues.append(
                    _issue(
                        "取数场景",
                        n,
                        f"联调投影 {width} 列超过 SQLite 执行上限 {sqlite_limit}",
                        "请减少转换字段或拆分场景",
                    )
                )
        elif not any(i["severity"] == "error" for i in issues):
            issues.append(
                _issue("取数场景", n, "没有唯一的主取数表", "请至少配置一列主表字段，并检查关联关系")
            )
        issues += self.advisories.get(key, ())
        count = sum(i["severity"] == "error" for i in issues)
        if count:
            sql = ""
        if plan and not count and not combined:
            sql = plan.sql[:-1] + ("\nWHERE " + where if where else "") + ";"
        info = dict(
            id=key,
            sourceRow=n,
            name=s[2],
            owner=s[4],
            target=table[1],
            label=table[2],
            filter=s[3],
            total=len(fields),
            eligible=eligible,
            ready=not count,
            errors=count,
            warnings=len(issues) - count,
            reason=next((i["message"] for i in issues if i["severity"] == "error"), ""),
            conditionalAudit=list((checked_rows or {}).get("summary", {}).get("conditionalAudit") or []),
        )
        materialized = bool(fields) and s[1] in self.table_lines
        actions = etl_actions.checklist(issues, indexes, self.table_lines.get(s[1]), materialized, n)
        info["actionCount"] = len(actions)
        if combined:
            info["combined"] = True
        return Design(info, plan, sources, where, issues, sql, rows, actions, composition)

    def review(self):
        result = []
        fixes = []
        total = 0
        for key in self.scenes:
            view = self.scene(key)
            result.append(view.info)
            total += len(view.actions)
            for item in view.actions:
                if len(fixes) >= 4000:
                    break
                fixes.append(
                    {k: v for k, v in item.items() if k != "rows"}
                    | dict(scene=key, locations=len(item["rows"]))
                )
        return dict(
            version=self.version,
            metadata=self.metadata,
            metaTag=self.meta_tag,
            name=self.name,
            digest=self.digest,
            scenes=result,
            fixes=fixes,
            fixCount=total,
            tables=len(self.tables),
            pending=self.pending,
            ready=sum(r["ready"] for r in result),
            fields=sum(r["total"] for r in result),
            eligible=sum(r["eligible"] for r in result),
            issues=self.issues[:300],
            issueCount=len(self.issues),
        )

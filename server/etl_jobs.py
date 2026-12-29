"""从已归档 Mapping 场景导出可审阅的目标库作业和存储过程。作者：张彦龙"""

from __future__ import annotations

import hashlib
import io
import json
import re
import sqlite3
import zipfile
from contextlib import closing

from . import book_reviews, etl_design, etl_dialect as dialect, etl_runtime, mapping_engine as engine
from .handover import Download
from .mapping_rules import is_period
from .workbench import checked

SUPPORTED = {
    "COPY",
    "TRIM",
    "UPPER",
    "LOWER",
    "CENTS",
    "DATE8",
    "DICT",
    "CONST",
    "NULL",
    "PERIOD",
    "COALESCE",
    "SUBSTR",
    "CONCAT",
}
FORBIDDEN = re.compile(
    r"\b(DROP\s+DATABASE|DROP\s+SCHEMA|DELETE\s+FROM|UPDATE\s+\w|INSERT\s+INTO|ALTER\s+|GRANT\s+|TRUNCATE\s+)\b",
    re.I,
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pretty(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2).encode()


def periods(book, design):
    return {n for n, row in book.links[design.info["id"]] if is_period(row[5]) and not row[6]}


def unsupported(design):
    found = []
    if design.composition:
        found.append(
            dict(sheet="取数场景", rowNo=design.info["sourceRow"], message="组合取数场景请继续使用 PostgreSQL 工程")
        )
    if design.plan:
        for field in design.plan.fields:
            if field.op not in SUPPORTED:
                found.append(
                    dict(sheet=field.sheet, rowNo=field.row, message="规则尚未纳入目标库作业：" + field.op)
                )
    return found


def review_note(service, project, version):
    with service.db() as db:
        return book_reviews.export_blocker(db, project, version)


class Job:
    def __init__(self, book, design, name):
        design.require()
        blocked = unsupported(design)
        if blocked:
            first = blocked[0]
            raise ValueError(f"{first['sheet']} 第 {first['rowNo']} 行，{first['message']}")
        self.book = book
        self.design = design
        self.dialect = dialect.require_dialect(name)
        self.periods = periods(book, design)
        self.plan = design.plan
        self.sources = design.sources
        self.fields = self.plan.fields
        if not self.sources or not any(field.key for field in self.fields):
            raise ValueError("请检查主表和主键")

    def alias(self, index):
        return "s" if index == 0 else f"j{index}"

    def physical(self, table, name):
        wanted_table = (table or "").casefold()
        wanted = (name or "").casefold()
        for key, row in self.book.sources.items():
            if key[1] == wanted_table and key[2] == wanted:
                return row[2]
        return name

    def table_name(self, key):
        return self.plan.names[key]

    def source_column(self, field):
        if not field.origin or not field.source:
            return ""
        return dialect.column(self.dialect, field.alias, self.physical(field.origin, field.source))

    def related_column(self, field):
        if not field.fallback:
            return ""
        return dialect.column(self.dialect, field.related_alias, self.physical(field.related, field.fallback))

    def concat_column(self, field):
        if field.op != "CONCAT" or not field.fallback:
            return ""
        return dialect.column(self.dialect, field.alias, self.physical(field.origin, field.fallback))

    def header(self):
        book = self.book
        info = self.design.info
        lines = [
            dialect.comment("口径来源：" + book.name + " V" + str(book.version)),
            dialect.comment("工作簿摘要：" + book.digest),
            dialect.comment("场景：" + info["id"] + " · 目标表：" + info["target"] + " · " + info["label"]),
            dialect.comment("报告日：" + book.date + " · 方言：" + dialect.DIALECTS[self.dialect]),
            dialect.comment("本作业只供审阅和联调核对，不写入正式报送库，也不连接客户生产库。"),
        ]
        for item in book.metadata:
            lines.append(dialect.comment("字典 " + item["system"] + " V" + str(item["version"]) + " " + item["digest"]))
        return "\n".join(lines)

    def select_sql(self):
        columns = []
        for field in self.fields:
            related = self.concat_column(field) if field.op == "CONCAT" else self.related_column(field)
            value = dialect.project(
                self.dialect,
                field,
                self.source_column(field),
                related,
                field.row in self.periods,
                self.book.date,
            )
            columns.append(
                "  "
                + value
                + " AS "
                + dialect.quote_ident(self.dialect, field.target)
                + " "
                + dialect.comment(
                    f"字段映射 第 {field.row} 行 · {field.op} · {field.target} · {self.design.info['target']}"
                )
            )
        joins = []
        for index, (child, pair) in enumerate(self.plan.joins.items(), 1):
            alias = self.alias(index)
            table = dialect.quote_ident(self.dialect, self.table_name(child))
            condition = " AND ".join(
                dialect.column(self.dialect, "s", self.physical(self.table_name(self.plan.base), left))
                + " = "
                + dialect.column(self.dialect, alias, self.physical(self.table_name(child), right))
                for left, right in engine.key_pairs(*pair)
            )
            joins.append(f"LEFT JOIN {table} {alias} ON {condition}")
        where, _ = etl_runtime.predicate(
            self.design.info["filter"],
            self.plan.base,
            self.book.date,
            render_field=lambda name: dialect.column(
                self.dialect, "s", self.physical(self.table_name(self.plan.base), name)
            ),
            render_period=lambda kind: dialect.literal(
                self.dialect, self.book.date if kind == ":date" else self.book.date.replace("-", "")
            ),
            render_literal=lambda value: dialect.literal(self.dialect, value),
        )
        base = dialect.quote_ident(self.dialect, self.table_name(self.plan.base))
        sql = (
            self.header()
            + "\nSELECT\n"
            + ",\n".join(columns)
            + f"\nFROM {base} s\n"
            + "".join(item + "\n" for item in joins)
            + (("WHERE " + where + "\n") if where else "")
        )
        return sql.rstrip() + ";\n"

    def procedure_sql(self):
        name = "rp_job_" + sha((self.book.digest + "|" + self.design.info["id"] + "|" + self.dialect).encode())[:12]
        body = self.select_sql()
        if self.dialect in ("sqlite", "hive"):
            label = "SQLite" if self.dialect == "sqlite" else "Hive / Inceptor"
            return dialect.comment(label + " 没有与本作业等价的存储过程，请审阅同目录的 job.sql。") + "\n"
        if self.dialect in ("postgres", "gauss"):
            return (
                self.header()
                + f"\nCREATE OR REPLACE PROCEDURE {name}(INOUT p_rows refcursor DEFAULT 'rp_job')\n"
                + "LANGUAGE plpgsql\nAS $$\nBEGIN\n"
                + "  -- 审阅用过程，执行后请按业务键与 SQLite 联调结果核对。\n"
                + "  OPEN p_rows FOR\n  "
                + body.replace("\n", "\n  ")
                + "\nEND;\n$$;\n"
            )
        if self.dialect in ("oracle", "dameng"):
            return (
                self.header()
                + f"\nCREATE OR REPLACE PROCEDURE {name} (\n  p_rows OUT SYS_REFCURSOR\n) IS\nBEGIN\n"
                + "  OPEN p_rows FOR\n  "
                + body.replace("\n", "\n  ")
                + "\nEND;\n/\n"
            )
        if self.dialect == "db2":
            return (
                self.header()
                + f"\nCREATE OR REPLACE PROCEDURE {name} ()\n"
                + "LANGUAGE SQL\nBEGIN\n  "
                + body.replace("\n", "\n  ")
                + "\nEND\n"
            )
        return (
            self.header()
            + "\nDELIMITER //\n"
            + f"CREATE PROCEDURE {name}()\nBEGIN\n  "
            + body.replace("\n", "\n  ")
            + "\nEND //\nDELIMITER ;\n"
        )

    def files(self):
        return {"job.sql": self.select_sql(), "procedure.sql": self.procedure_sql()}


def scan_sql(text):
    """按注释和字符串切开作业文本，返回去掉注释后的原文，以及去掉字面量内容的语法文本。"""
    kept = []
    syntax = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "-" and nxt == "-":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            kept.append(" ")
            syntax.append(" ")
            continue
        if ch == "/" and nxt == "*":
            end = text.find("*/", i + 2)
            if end < 0:
                raise ValueError("作业文本的注释未闭合")
            i = end + 2
            kept.append(" ")
            syntax.append(" ")
            continue
        if ch == "'":
            kept.append("'")
            i += 1
            closed = False
            while i < n:
                kept.append(text[i])
                if text[i] == "'":
                    if i + 1 < n and text[i + 1] == "'":
                        kept.append("'")
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                i += 1
            if not closed:
                raise ValueError("作业文本的字符串引号不成对")
            syntax.append("''")
            continue
        kept.append(ch)
        syntax.append(ch)
        i += 1
    return "".join(kept), "".join(syntax)


def check_sql(name, text):
    dialect.require_dialect(name)
    if "\x00" in text:
        raise ValueError("作业文本含有非法字符")
    stripped, syntax = scan_sql(text)
    if FORBIDDEN.search(syntax):
        raise ValueError("作业文本含有未允许的写入或管理语句")
    if syntax.count("(") != syntax.count(")"):
        raise ValueError("作业文本的括号不成对")
    if name == "sqlite" and "SELECT" in stripped.upper():
        statement = stripped[stripped.upper().index("SELECT") :]
        if not sqlite3.complete_statement(statement if statement.endswith(";") else statement + ";"):
            raise ValueError("SQLite 作业语句不完整")
    return dict(dialect=name, statements=syntax.upper().count("SELECT"), ok=True)


def replay_sqlite(job, tables):
    """用合成源表执行 SQLite 作业，按业务键返回投影。"""
    if job.dialect != "sqlite":
        raise ValueError("本机复算只执行 SQLite 作业")
    sql = job.select_sql()
    check_sql("sqlite", sql)
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        for source in job.sources:
            names = [job.physical(source["table"], name) for name in source["fields"]]
            cols = ", ".join(dialect.quote_ident("sqlite", name) + " TEXT" for name in names)
            db.execute(f"CREATE TABLE {dialect.quote_ident('sqlite', source['table'])} ({cols})")
            rows = tables.get(source["table"]) or tables.get(source["key"]) or []
            placeholders = ",".join("?" for _ in names)
            db.executemany(
                f"INSERT INTO {dialect.quote_ident('sqlite', source['table'])} VALUES ({placeholders})",
                [
                    [row.get(name, row.get(raw, "")) for name, raw in zip(names, source["fields"])]
                    for row in rows
                ],
            )
        keys = [field.target for field in job.fields if field.key]
        result = {}
        for row in db.execute(sql):
            item = {field.target: row[field.target] for field in job.fields}
            result[tuple("" if item[key] is None else str(item[key]) for key in keys)] = item
        return result


def build(book, scene, name):
    design = book.scene(scene)
    job = Job(book, design, name)
    files = job.files()
    checks = {path: check_sql(name, text) for path, text in files.items() if text.strip()}
    meta = dict(
        format="regpilot.job.v1",
        dialect=name,
        version=book.version,
        workbook=book.digest,
        scene=scene,
        date=book.date,
        target=design.info["target"],
        keys=[field.target for field in job.fields if field.key],
        rows=[
            dict(rowNo=field.row, target=field.target, op=field.op, source=field.source, origin=field.origin)
            for field in job.fields
        ],
        hashes={path: sha(text.encode()) for path, text in files.items()},
        checks=checks,
    )
    meta["program"] = sha(pretty(meta))
    return design, job, files, meta


def handle(service, project, body, op, person=None):
    book = etl_design.Workbook.load(service, project, body)
    scene = checked(body.get("scene"), 200)
    name = dialect.require_dialect(body.get("dialect") or "postgres")
    design, job, files, meta = build(book, scene, name)
    note = review_note(service, project, book.version)
    if op == "jobPreview":
        scripts = []
        for path, text in files.items():
            payload = text.encode()
            scripts.append(
                dict(file=path, length=len(payload), sha=sha(payload), text=text[:64000], limited=len(text) > 64000)
            )
        return dict(
            program=meta["program"],
            dialect=name,
            dialects=[dict(id=key, label=label) for key, label in dialect.DIALECTS.items()],
            scripts=scripts,
            keys=meta["keys"],
            rows=meta["rows"],
            checks=meta["checks"],
            reviewNote=note,
            version=book.version,
            digest=book.digest,
            target=design.info["target"],
            metadata=book.metadata,
        )
    if body.get("confirmed") is not True or body.get("program") != meta["program"]:
        raise ValueError("请先预览并确认当前作业版本")
    if note:
        raise ValueError(note)
    if person:
        person.require(project, "internal")
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        readme = (
            "# 目标库加工作业\n\n"
            "作者：张彦龙\n\n"
            "本包绑定已归档工作簿版本，只供审阅和联调核对。不包含交易行、密码或连接串。\n"
            "未复核版本可以预览，不能下载。请按 Mapping 行号回查口径来源。\n"
        )
        archive.writestr("README.md", readme)
        archive.writestr("manifest.json", pretty(meta))
        for path, text in files.items():
            archive.writestr(path, text)
        contract = ["映射行,目标字段,规则,来源表,来源字段,口径来源"]
        for item in meta["rows"]:
            contract.append(
                ",".join(
                    [
                        str(item["rowNo"]),
                        item["target"],
                        item["op"],
                        item["origin"] or "",
                        item["source"] or "",
                        f"{book.name} V{book.version}",
                    ]
                )
            )
        archive.writestr("contract.csv", "\n".join(contract) + "\n")
    data = payload.getvalue()
    return Download(io.BytesIO(data), len(data), f"RegPilot-{name}-{scene}-job.zip")

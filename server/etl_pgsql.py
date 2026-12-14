"""PostgreSQL 16+ renderer over the same closed Mapping plan as the local replay engine.

The generated SQL only uses fixed, numbered pg_temp slots. Physical identifiers are descriptive labels.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from . import etl_runtime, mapping_engine as engine
from .mapping_rules import is_period

# Keep the Python definition of blank, including full-width and non-breaking spaces.
SPACES = etl_runtime.JOIN_SPACES
DATE = "[0-9]{4}-[0-9]{2}-[0-9]{2}"
CLOCK = "([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]([.][0-9]{1,9})?"
DAY8 = "to_char(p.report_day, 'YYYYMMDD')"
DAY = "to_char(p.report_day, 'YYYY-MM-DD')"
CENTS_PATTERN = "^-?[0-9]{1,18}$"
DAY_PATTERN = "^[0-9]{8}$"


def literal(value):
    if "\x00" in value:
        raise ValueError("PostgreSQL 文本不能包含 NUL 字符")
    if "\\" in value or not value.isprintable():
        return "convert_from(decode('" + value.encode().hex() + "','hex'),'UTF8')"
    return engine._quote(value)


def blank(expr):
    return f"({expr} IS NULL OR btrim({expr},p.spaces)='')"


def validate_target(field, expr):
    t = field.target_type
    missing = "NULL" if field.key or not field.required else "'必填字段为空'"
    pieces = [f"WHEN {blank(expr)} THEN {missing}"]

    def rule(check, reason):
        pieces.append(f"WHEN {check} THEN {literal(reason)}")

    if t.family == "text" and t.size:
        rule(f"char_length({expr})>{t.size}", f"超出目标长度 {t.size}")
    elif t.family in ("int", "decimal"):
        rule(f"{expr} !~ '^-?[0-9]+([.][0-9]+)?$'", "非数值")
        if t.family == "int":
            rule(f"strpos({expr},'.')>0", "非整数")
        elif t.size:
            rule(
                f"length(ltrim(split_part(ltrim({expr},'-'),'.',1),'0'))>{t.size - t.scale} OR length(split_part({expr},'.',2))>{t.scale}",
                f"超出目标精度 ({t.size},{t.scale})",
            )
    elif t.family == "bool":
        rule(f"lower({expr}) NOT IN ('1','0','true','false')", "布尔值格式错误")
    elif t.family in ("date", "datetime"):
        pattern = DATE + (" " + CLOCK if t.family == "datetime" else "")
        # Reject PostgreSQL's relaxed date/time inputs and 24:00 before testing Gregorian validity.
        rule(f"{expr} !~ '^{pattern}$' OR NOT pg_input_is_valid(left({expr},10),'date')", "日期时间格式错误")
    if len(pieces) == 1 and missing == "NULL":
        return "NULL::text"
    return "CASE " + " ".join(pieces) + " ELSE NULL END"


def project(field, source, related, dynamic):
    expression, check = _project_value(field, source, related, dynamic)
    if engine.uses_default(field):
        # Only a NULL input can trigger this branch. A failed cast still has to be reviewed.
        expression = f"CASE WHEN {source} IS NULL THEN {literal(field.constant)} ELSE {expression} END"
    return expression, check


def _project_value(field, source, related, dynamic):
    op = field.op
    if op == "NULL":
        return "NULL::text", None
    if op == "CONST":
        return literal(field.constant), None
    if op == "PERIOD":
        date = field.target_type.family == "date"
        if dynamic:
            return (DAY if date else DAY8), None
        text = dt.datetime.strptime(field.constant, "%Y%m%d").date().isoformat() if date else field.constant
        return literal(text), None
    if op == "COPY":
        return source, None
    if op == "COALESCE":
        return f"coalesce({source},{related})", None
    if op == "DICT":
        cases = " ".join(f"WHEN {literal(k)} THEN {literal(v)}" for k, v in field.codes.items())
        default = "NULL" if field.constant is None else literal(field.constant)
        test = None if field.constant is not None else (f"{source} IS NOT NULL", "源代码无对应值")
        return f"CASE {source} {cases} ELSE {default} END", test
    if op == "TRIM":
        return f"btrim({source},' ')", None
    if op in ("UPPER", "LOWER"):
        alpha = "abcdefghijklmnopqrstuvwxyz"
        a, b = (alpha, alpha.upper()) if op == "UPPER" else (alpha.upper(), alpha)
        return f"translate({source},'{a}','{b}')", None
    if op == "CENTS":
        return (
            f"CASE WHEN {source} ~ '{CENTS_PATTERN}' THEN (({source}::numeric * 0.01)::numeric(20,2))::text END",
            (f"{source} IS NOT NULL", "分值不是有效的 18 位以内整数"),
        )
    if op == "DATE8":
        date = f"(substr({source},1,4)||'-'||substr({source},5,2)||'-'||substr({source},7,2))"
        return (
            f"CASE WHEN {source} ~ '{DAY_PATTERN}' AND pg_input_is_valid({date},'date') THEN {date} END",
            (f"{source} IS NOT NULL", "源日期无效"),
        )
    raise ValueError("该转换尚未通过 PostgreSQL 编译")


def dynamic_periods(book, design):
    return sorted(n for n, row in book.links[design.info["id"]] if is_period(row[5]) and not row[6])


def _identifier(label):
    # Never render a user-supplied token as SQL syntax or an unrestricted comment.
    if not engine._IDENT.fullmatch(label):
        raise ValueError("请先核实字段物理名称")
    return label


class Program:
    def __init__(self, book, design):
        design.require()
        self.design = design
        self.periods = dynamic_periods(book, design)
        key = hashlib.sha256((book.digest + "|" + design.info["id"]).encode()).hexdigest()[:12]
        self.views = [f"rp_{key}_s{i}" for i in range(1, len(design.sources) + 1)]
        self.plan = design.plan
        self.slots = {}
        self.sources = design.sources
        for i, src in enumerate(self.sources):
            alias = "s" if not i else f"j{i}"
            for j, c in enumerate(src["fields"], 1):
                self.slots[(alias, c.casefold())] = f"c{j:03}"
        self.fields = self.plan.fields
        self.targets = [f"f{i:03}" for i in range(1, len(self.fields) + 1)]
        self.keys = [t for t, f in zip(self.targets, self.fields, strict=True) if f.key]
        if not self.keys or not self.sources:
            raise ValueError("请检查主表和主键")

    def slot(self, alias, field):
        return self.slots[(alias, field.casefold())]

    def column(self, alias, field):
        return alias + "." + self.slot(alias, field)

    def setup(self):
        statements = [
            "SET LOCAL search_path=pg_catalog,pg_temp;",
            "SET LOCAL standard_conforming_strings=on;",
            "SET LOCAL DateStyle='ISO, YMD';",
            "SET LOCAL client_min_messages=warning;",
            "SET LOCAL statement_timeout='20min';",
            "SET LOCAL lock_timeout='10s';",
            "DO $$ BEGIN IF current_setting('server_version_num')::int < 160000 OR current_setting('server_encoding') <> 'UTF8' THEN RAISE EXCEPTION 'Requires PostgreSQL 16+ UTF8'; END IF; END $$;",
            "CREATE TEMP TABLE rp_day(report_day date NOT NULL PRIMARY KEY) ON COMMIT DROP;",
            "CREATE TEMP TABLE rp_errors(source_no integer, source_line bigint, field_name text, reason text) ON COMMIT DROP;",
        ]
        for i, source in enumerate(self.sources, 1):
            cols = [
                f'c{j:03} text COLLATE "C" /* {_identifier(name)} */'
                for j, name in enumerate(source["fields"], 1)
            ]
            statements.append(
                f"CREATE TEMP TABLE rp_s{i} (\n  line_no bigint PRIMARY KEY,\n  "
                + ",\n  ".join(cols)
                + "\n) ON COMMIT DROP;"
            )
        return "\n".join(statements) + "\n"

    def check_inputs(self):
        result = [
            "CREATE TEMP TABLE rp_param ON COMMIT DROP AS SELECT report_day, "
            + literal(SPACES)
            + " AS spaces FROM pg_temp.rp_day;",
            "DO $$ BEGIN IF (SELECT count(*) FROM pg_temp.rp_param)<>1 THEN RAISE EXCEPTION 'A single report day is required'; END IF; END $$;",
        ]
        for i, source in enumerate(self.sources, 1):
            slot = f"pg_temp.rp_s{i}"
            result.append(
                f"INSERT INTO pg_temp.rp_errors SELECT {i},0,'来源表','源表没有数据' WHERE NOT EXISTS (SELECT 1 FROM {slot});"
            )
            if i > 1:
                key = source["join"][1]
                refs = [self.slot(f"j{i - 1}", c) for c in key.split(",")]
                ref = ",".join(refs)
                missing = " OR ".join(blank(c) for c in refs)
                result.extend(
                    [
                        f"CREATE INDEX ON {slot}({ref});",
                        f"INSERT INTO pg_temp.rp_errors SELECT {i},line_no,{literal(key)},'关联键缺失' FROM {slot} CROSS JOIN pg_temp.rp_param p WHERE {missing};",
                        f"INSERT INTO pg_temp.rp_errors SELECT {i},line_no,{literal(key)},'关联键重复' FROM {slot} JOIN (SELECT {ref} FROM {slot} CROSS JOIN pg_temp.rp_param p WHERE NOT ({missing}) GROUP BY {ref} HAVING count(*)>1) dup USING({ref});",
                    ]
                )
            result.append(f"ANALYZE {slot};")
        return "\n".join(result) + "\n"

    def table_for(self, i):
        return f"pg_temp.rp_s{i + 1}"

    def compile_value(self, f):
        source = self.column(f.alias, f.source) if f.origin and f.source else ""
        backup = self.column(f.related_alias, f.fallback) if f.fallback else ""
        return project(f, source, backup, f.row in self.periods)

    def projection(self):
        columns = ["s.line_no AS line_1"]
        joins = []
        for i, (_, pair) in enumerate(self.plan.joins.items(), 1):
            alias = f"j{i}"
            condition = " AND ".join(
                f"{self.column('s', a)}={self.column(alias, b)}" for a, b in engine.key_pairs(*pair)
            )
            joins.append(f"LEFT JOIN {self.table_for(i)} {alias} ON {condition}")
            columns.append(f"{alias}.line_no AS line_{i + 1}")
        for target, f in zip(self.targets, self.fields, strict=True):
            value, check = self.compile_value(f)
            columns.append(
                f'({value})::text COLLATE "C" AS {target} /* {_identifier(f.target)} · {f.op} · {int(f.row)} */'
            )
            if check:
                columns.append(f"{check[0]} AS has_{target}")
        where, _ = etl_runtime.predicate(
            "" if self.design.composition else self.design.info["filter"],
            self.plan.base,
            "",
            render_field=lambda name: self.column("s", name),
            render_period=lambda kind: DAY if kind == ":date" else DAY8,
            render_literal=literal,
        )
        return (
            "CREATE TEMP TABLE rp_rows ON COMMIT DROP AS\nSELECT\n  "
            + ",\n  ".join(columns)
            + f"\nFROM {self.table_for(0)} s\nCROSS JOIN pg_temp.rp_param p\n"
            + "".join(j + "\n" for j in joins)
            + "WHERE NOT EXISTS (SELECT 1 FROM pg_temp.rp_errors)"
            + ("\n  AND " + where if where else "")
            + ";\n"
        )

    def validate(self):
        missing = " OR ".join(blank("r." + k) for k in self.keys)
        keys = ",".join("r." + k for k in self.keys)
        records = []
        for t, f in zip(self.targets, self.fields, strict=True):
            index = 1 if f.alias == "s" else int(f.alias[1:]) + 1
            target = "r." + t
            reason = validate_target(f, target)
            if f.op in ("DATE8", "CENTS", "DICT"):
                _, check = project(f, "c", None, False)
                if check:
                    reason = (
                        f"CASE WHEN r.has_{t} AND {target} IS NULL THEN {literal(check[1])} ELSE {reason} END"
                    )
            if reason == "NULL::text":
                continue
            records.append(f"({index},coalesce(r.line_{index},r.line_1),{literal(f.target)},{reason})")
        cases = (
            "INSERT INTO pg_temp.rp_errors SELECT i.* FROM pg_temp.rp_rows r CROSS JOIN pg_temp.rp_param p\n"
            "CROSS JOIN LATERAL (VALUES\n  "
            + ",\n  ".join(records)
            + "\n) AS i(src,ln,field_name,reason)\nWHERE i.reason IS NOT NULL;\n"
            if records
            else ""
        )
        return (
            f"""INSERT INTO pg_temp.rp_errors SELECT 1,0,'过滤条件','没有符合条件的记录'
WHERE NOT EXISTS (SELECT 1 FROM pg_temp.rp_rows) AND NOT EXISTS (SELECT 1 FROM pg_temp.rp_errors);
INSERT INTO pg_temp.rp_errors SELECT 1,r.line_1,'组合主键','主键缺失'
FROM pg_temp.rp_rows r CROSS JOIN pg_temp.rp_param p WHERE {missing};
INSERT INTO pg_temp.rp_errors SELECT 1,q.line_1,'组合主键','主键重复'
FROM (SELECT r.line_1,count(*) OVER (PARTITION BY {keys}) AS occurrences
      FROM pg_temp.rp_rows r CROSS JOIN pg_temp.rp_param p
      WHERE NOT ({missing})) q WHERE q.occurrences>1;
"""
            + cases
        )

    def output(self):
        names = ", ".join(self.targets)
        return f"""CREATE TEMP VIEW rp_checked AS
SELECT line_1,{names} FROM pg_temp.rp_rows
WHERE NOT EXISTS (SELECT 1 FROM pg_temp.rp_errors);
"""

    def script(self):
        parts = [
            r"\set ON_ERROR_STOP on",
            "BEGIN;",
            r"\i 01_prepare.sql",
            r"\copy (SELECT current_setting('server_version_num')) TO 'version.txt'",
            r"\copy pg_temp.rp_day FROM 'day.txt' WITH (FORMAT text,ENCODING 'UTF8')",
        ]
        if self.design.composition:
            parts.append(r"\copy pg_temp.rp_hashes FROM 'bound.txt' WITH (FORMAT text,ENCODING 'UTF8')")
        parts.extend(
            f"\\copy pg_temp.rp_s{i} FROM 's{i}.txt' WITH (FORMAT text,ENCODING 'UTF8')"
            for i in range(1, len(self.sources) + 1)
        )
        parts.extend(
            [
                r"\i 02_inputs.sql",
                r"\i 03_transform.sql",
                r"\i 04_validate.sql",
                r"\i 05_output.sql",
                r"\copy (SELECT source_no,source_line,field_name,reason FROM pg_temp.rp_errors ORDER BY 1,2,3,4 LIMIT 1000001) TO 'errors.csv' WITH (FORMAT csv, FORCE_QUOTE *, ENCODING 'UTF8')",
                r"\copy (SELECT * FROM pg_temp.rp_checked ORDER BY line_1) TO 'data.csv' WITH (FORMAT csv, FORCE_QUOTE *, ENCODING 'UTF8')",
                "ROLLBACK;",
            ]
        )
        parts[-1:-1] = self.audit_files()
        return "\n".join(parts) + "\n"

    def audit_files(self):
        return []

    def snapshot_script(self):
        parts = [
            r"\set ON_ERROR_STOP on",
            "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;",
            "SET LOCAL search_path=pg_catalog;",
            "SET LOCAL statement_timeout='20min';",
            "SET LOCAL lock_timeout='10s';",
            "SET LOCAL DateStyle='ISO, YMD';",
            "SET LOCAL regpilot.report_day=:'rp_day';",
            "SET LOCAL regpilot.source_schema=:'rp_schema';",
            "DO $$ BEGIN IF current_setting('server_version_num')::int < 160000 OR current_setting('server_encoding') <> 'UTF8' THEN RAISE EXCEPTION 'Requires PostgreSQL 16+ UTF8'; END IF; END $$;",
        ]
        for i, (view, source) in enumerate(zip(self.views, self.sources, strict=True), 1):
            columns = ", ".join(f"c{n:03}::text AS c{n:03}" for n in range(1, len(source["fields"]) + 1))
            parts.extend(
                [
                    f"""DO $$ BEGIN IF NOT EXISTS (
    SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace ns ON ns.oid=c.relnamespace
    WHERE ns.nspname::text=current_setting('regpilot.source_schema') AND c.relkind='v' AND c.relname='{view}'
) THEN RAISE EXCEPTION 'Expected approved view {view}'; END IF; END $$;""",
                    f"\\o view_{i}.csv",
                    f"""COPY (SELECT rp_order::bigint AS rp_order, {columns}
    FROM :"rp_schema".{view}
    ORDER BY rp_order::bigint LIMIT 1000001)
TO STDOUT WITH (FORMAT csv, HEADER, FORCE_QUOTE *, ENCODING 'UTF8');""",
                    r"\o",
                ]
            )
        parts.append("ROLLBACK;")
        return "\n".join(parts) + "\n"

    def files(self):
        return {
            "01_prepare.sql": self.setup(),
            "02_inputs.sql": self.check_inputs(),
            "03_transform.sql": self.projection(),
            "04_validate.sql": self.validate(),
            "05_output.sql": self.output(),
            "run.psql": self.script(),
            "views.psql": self.snapshot_script(),
        }

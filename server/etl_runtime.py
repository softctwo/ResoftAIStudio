"""Stream selected source columns into isolated SQLite, validate rows and retain cell-level evidence."""

from __future__ import annotations

import csv
import datetime as dt
import json
import re
import sqlite3
import tempfile
from contextlib import closing
from decimal import Decimal
from pathlib import Path

from . import mapping_engine as engine
from . import volume_limits

MAX_OUTPUT = 128 * 1024 * 1024

PROOF = """
CREATE TABLE records (
 n INTEGER PRIMARY KEY, line INTEGER, refs TEXT, business_key TEXT, payload TEXT, missing INTEGER, unmatched INTEGER, applied TEXT
);
CREATE TABLE issues(
 n INTEGER, origin TEXT, line INTEGER, field TEXT, reason TEXT, actual TEXT
);
"""

MAX_ISSUES = 1_000_000


def dump(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def predicate(
    value,
    base,
    date,
    *,
    render_field=None,
    render_period=None,
    render_literal=None,
    on_clause=None,
    rendered_clauses=None,
):
    """Conjunction over exact text. No SQL is passed through from the user."""
    if not value:
        return "", []
    if len(value) > 1200:
        raise ValueError("过滤条件请控制在 1200 字内")
    token = re.compile(
        r"""\s*('(?:[^'\x00-\x1f]|'')*'|:day8\b|:date\b|[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_.$#\u4e00-\u9fff]*|<>|!=|=|[(),])""",
        re.I,
    )
    tokens = []
    offset = 0
    message = "仅支持主表的精确文本比较 =、<>、IN、NOT IN、IS NULL、IS NOT NULL，以 AND 连接。值请加单引号，日期可用 :date 或 :day8。"
    while offset < len(value):
        m = token.match(value, offset)
        if not m:
            raise ValueError(message)
        tokens.append(m[1])
        offset = m.end()
    pos = 0

    def fetch():
        nonlocal pos
        if pos >= len(tokens):
            raise ValueError(message)
        pos += 1
        return tokens[pos - 1]

    def literal():
        raw = fetch()
        if raw.lower() in (":date", ":day8"):
            if on_clause:
                terms.append(("period", raw.lower()))
            if render_period:
                return render_period(raw.lower())
            return engine._quote(date if raw.lower() == ":date" else date.replace("-", ""))
        if not raw.startswith("'") or len(raw) > 258:
            raise ValueError(message)
        value = raw[1:-1].replace("''", "'")
        if on_clause:
            terms.append(("text", value))
        return (render_literal or engine._quote)(value)

    clauses = []
    keys = []
    if tokens and tokens[0].upper() == "WHERE":
        pos += 1
    while True:
        name = fetch()
        head, _, field = name.rpartition(".")
        if (head and head.casefold() not in ("s", base.casefold())) or not engine._IDENT.fullmatch(field):
            raise ValueError("过滤字段须使用主表字段名，可带 s. 前缀")
        keys.append(field)
        expr = (render_field(field) if render_field else f's."{field}"') + " "
        op = fetch().upper()
        operator = op
        terms = []
        if op in ("=", "<>", "!="):
            expr += op + " " + literal()
        elif op == "IS":
            op = fetch().upper()
            operator = "IS NOT NULL" if op == "NOT" else "IS NULL"
            if op == "NOT":
                expr += "IS NOT "
                op = fetch().upper()
            else:
                expr += "IS "
            if op != "NULL":
                raise ValueError(message)
            expr += "NULL"
        elif op in ("IN", "NOT"):
            operator = "NOT IN" if op == "NOT" else "IN"
            if op == "NOT":
                if fetch().upper() != "IN":
                    raise ValueError(message)
                expr += "NOT "
            if fetch() != "(":
                raise ValueError(message)
            values = [literal()]
            close = fetch()
            while close == ",":
                values.append(literal())
                close = fetch()
            if close != ")" or len(values) > 64:
                raise ValueError(message)
            expr += "IN (" + ", ".join(values) + ")"
        else:
            raise ValueError(message)
        if on_clause:
            on_clause(field, operator, terms)
        clauses.append(expr)
        if len(clauses) > 16:
            raise ValueError("一个场景最多配置 16 项过滤条件")
        if pos == len(tokens):
            break
        if fetch().upper() != "AND":
            raise ValueError(message)
    if rendered_clauses is not None:
        rendered_clauses.extend(clauses)
    return " AND ".join(clauses), keys


def dependencies(plan, fields):
    needed = {k: {} for k in plan.names}

    def add(table, col):
        if col:
            needed[table].setdefault(col.casefold(), col)

    for f in plan.fields:
        if f.origin:
            add(f.origin.casefold(), f.source)
        if f.fallback:
            table = f.origin if f.op == "CONCAT" else f.related
            add(table.casefold(), f.fallback)
    for child, (key, other) in plan.joins.items():
        for a, b in engine.key_pairs(key, other):
            add(plan.base, a)
            add(child, b)
    for field in fields:
        add(plan.base, field)
    return [
        dict(
            key=key,
            table=plan.names[key],
            role="主表" if key == plan.base else "关联表",
            fields=list(needed[key].values()),
            join=list(plan.joins.get(key, ())),
        )
        for key in [plan.base, *plan.joins]
    ]


def _indexes(binding, headers):
    cols = {v.casefold(): i for i, v in enumerate(headers)}
    missing = [v for v in binding["columns"].values() if v.casefold() not in cols]
    if missing:
        raise ValueError(binding["name"] + " 缺少列 " + "、".join(missing[:6]) + "。请调整表头或指定对应列")
    return [cols[v.casefold()] for v in binding["columns"].values()]


def _stage(conn, reader, binding, spec, line_field, progress):
    table = spec["table"]
    fields = spec["fields"]
    if len(fields) + 1 > volume_limits.sqlite_columns():
        raise ValueError(
            f"{table} 装载列数超过 SQLite 执行上限 {volume_limits.sqlite_columns()}，请减少联调字段"
        )
    types = ", ".join('"' + name + '" TEXT' for name in fields)
    conn.execute(f'CREATE TABLE "{table}" ("{line_field}" INTEGER PRIMARY KEY, {types})')
    sql = f'INSERT INTO "{table}" VALUES (' + ",".join(["?"] * (len(fields) + 1)) + ")"
    count = 0
    with reader(binding) as (headers, rows):
        indexes = _indexes(binding, headers)

        def feed():
            nonlocal count
            for line, values in rows:
                count += 1
                if count % 1000 == 0:
                    progress("装载 " + table, count)
                yield [line, *[values[i] or None for i in indexes]]

        conn.executemany(sql, feed())
    return count


def _source_check(f, value, computed):
    # SQLite coerces malformed numerics to zero. Validate raw text before accepting its projection.
    if f.op == "DICT":
        if value is not None and value not in f.codes and f.constant is None:
            return "源代码无对应值"
        expected = f.codes.get(value, f.constant)
        if computed != expected:
            return "码值转换不一致"
    elif value is None and engine.uses_default(f):
        if computed != f.constant:
            return "默认值与取数定义不一致"
    elif value is not None:
        if f.op == "CENTS":
            if not re.fullmatch("-?[0-9]{1,18}", value):
                return "分值不是有效的 18 位以内整数"
            expected = f"{Decimal(int(value)) / 100:.2f}"
            if computed != expected:
                return "分转元结果不一致"
        elif f.op == "DATE8":
            try:
                if not re.fullmatch("[0-9]{8}", value):
                    raise ValueError
                date = dt.date(int(value[:4]), int(value[4:6]), int(value[6:8]))
                if computed != date.isoformat():
                    return "日期转换不一致"
            except ValueError:
                return "源日期无效"
        elif f.op in ("LOWER", "UPPER", "TRIM"):
            expected = (
                value.upper() if f.op == "UPPER" else value.lower() if f.op == "LOWER" else value.strip(" ")
            )
            if computed != expected:
                return "字符转换存在方言差异"
    return ""


def _line_field(sources):
    fields = {c.casefold() for s in sources for c in s["fields"]}
    name = "__rp_line"
    while name in fields:
        name = "_" + name
    return name


def _configure(conn):
    conn.execute("PRAGMA journal_mode=OFF")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("PRAGMA cache_size=-16384")
    conn.execute("PRAGMA temp_store=FILE")


def run(reader, design, bindings, proof, output, progress, *, observe=None, stage=None):
    with tempfile.TemporaryDirectory(dir=proof.parent, prefix=".staging-") as temp:
        with (
            closing(sqlite3.connect(Path(temp) / "source.db", uri=True)) as staging,
            closing(sqlite3.connect(proof)) as result,
        ):
            _configure(staging)
            _configure(result)
            result.executescript(PROOF)
            summary = _project(reader, staging, result, design, bindings, output, progress, stage)
            result.execute("CREATE INDEX by_issue_row ON issues(n)")
            result.execute("CREATE INDEX by_reason ON issues(reason,field)")
            if observe is not None:
                # For a scoped discrepancy replay, resolve only reviewed keys before staging is discarded.
                observe(staging, result, _line_field(design.sources), summary)
            result.commit()
            return summary


# The same set as Python str.strip() and the PostgreSQL build. Nonblank keys are compared verbatim.
JOIN_SPACES = "".join(chr(i) for i in range(0x3100) if chr(i).isspace())


def _join_missing(refs):
    return " OR ".join(f"({ref} IS NULL OR trim({ref},:spaces)='')" for ref in refs)


def _project(reader, staging, result, design, bindings, output, progress, stage=None):
    plan = design.plan
    line_field = _line_field(design.sources)
    headers = [f.target for f in plan.fields]
    info = []
    calls = 0
    findings = 0
    projected = 0
    skipped = 0
    uses = {}

    def note(n, origin, line, field, reason, actual):
        nonlocal findings
        findings += 1
        if findings > MAX_ISSUES:
            raise ValueError("异常超过 100 万项，请按日期或机构拆分联调")
        result.execute(
            "INSERT INTO issues VALUES(?,?,?,?,?,?)",
            (n, origin, line, field, reason, str(actual or "")[:2048]),
        )

    def finalize():
        groups = [
            dict(field=field, reason=reason, count=n, origin=origin, line=line)
            for origin, field, reason, n, line in result.execute("""
          SELECT origin,field,reason,count(*),min(line) FROM issues GROUP BY origin,field,reason
          ORDER BY count(*) DESC,origin,field,reason""")
        ]
        return dict(
            rows=projected,
            excluded=skipped,
            sources=info,
            substitutions=list(uses.values()),
            issues=findings,
            groups=groups,
            affected=result.execute("SELECT count(DISTINCT n) FROM issues WHERE n>0").fetchone()[0],
            headers=headers,
            keys=[f.target for f in plan.fields if f.key],
        )

    for i, (spec, binding) in enumerate(zip(design.sources, bindings, strict=True)):
        table = spec["table"]
        progress("装载 " + table, 0)
        loaded = stage(staging, reader, binding, spec, line_field, progress, i) if stage else None
        count = loaded[0] if loaded else _stage(staging, reader, binding, spec, line_field, progress)
        info.append(dict(key=spec["key"], table=table, rows=count, matched=0))
        if loaded:
            info[-1]["stage"] = loaded[1]
        if i:
            info[-1].update(missingKey=0, noMatch=0, examples=[], join=spec["join"])

    # These files are discarded atomically on cancellation; a partially checked dataset is never released.
    def checkpoint():
        nonlocal calls
        calls += 1
        progress("核验关联基数", calls)
        return 0

    staging.set_progress_handler(checkpoint, 200000)
    composed = bool(getattr(design, "composition", None))
    if composed:
        from . import compose_stage

        compose_stage.prepare(staging, result, design, bindings, info, note, lambda: bool(findings), progress)
    for i, spec in enumerate([] if composed else design.sources[1:], 1):
        name = spec["table"]
        join = spec["join"][1]
        index = "__rp_key_" + str(i)
        while index.casefold() in plan.names or index.casefold() in {
            s["table"].casefold() for s in design.sources
        }:
            index = "_" + index
        refs = [f'"{key}"' for key in join.split(",")]
        columns = ",".join(refs)
        missing = _join_missing(refs)
        if not info[i].get("stage"):
            staging.execute(f'CREATE INDEX "{index}" ON "{name}"({columns})')
        for line, *values in staging.execute(
            f'''SELECT m."{line_field}",{columns} FROM "{name}" m JOIN (
          SELECT {columns} FROM "{name}" WHERE NOT ({missing}) GROUP BY {columns} HAVING count(*)>1
        ) d USING({columns})''',
            {"spaces": JOIN_SPACES},
        ):
            note(0, name, line, join, "关联键重复", values[0] if len(values) == 1 else dump(values))
        for (line,) in staging.execute(
            f'SELECT "{line_field}" FROM "{name}" WHERE {missing}', {"spaces": JOIN_SPACES}
        ):
            note(0, name, line, join, "关联键缺失", "")
    staging.set_progress_handler(None, 0)
    if findings:
        return finalize()
    progress("执行字段转换", 0)
    origins = [s["table"] for s in design.sources]
    refs = [f's."{line_field}"', *[f'j{i}."{line_field}"' for i in range(1, len(origins))]]
    checked_fields = [
        (i, f)
        for i, f in enumerate(plan.fields)
        if f.op in ("DATE8", "CENTS", "DICT", "TRIM", "UPPER", "LOWER", "COALESCE") or engine.uses_default(f)
    ]
    for i, f in checked_fields:
        if engine.uses_default(f) or f.op == "COALESCE" or (f.op == "DICT" and f.constant is not None):
            uses[i] = dict(
                index=i,
                target=f.target,
                row=f.row,
                source=f.origin + "." + f.source,
                value=f.related + "." + f.fallback if f.op == "COALESCE" else f.constant,
                mode="备用字段" if f.op == "COALESCE" else ("字典默认" if f.op == "DICT" else "空值默认"),
                empty=0,
                unknown=0,
                unmatched=0,
            )
    missing_flags = [
        "(" + _join_missing([f's."{k}"' for k in left.split(",")]) + ")" for left, _ in plan.joins.values()
    ]
    columns = refs + missing_flags + [f'{f.alias}."{f.source}"' for i, f in checked_fields]
    width = len(headers) + len(columns)
    if width > volume_limits.sqlite_columns():
        raise ValueError(
            f"联调投影 {width} 列超过 SQLite 执行上限 {volume_limits.sqlite_columns()}，请减少转换字段或拆分场景"
        )
    sql = engine.select_sql(plan, columns, "" if composed else design.where)
    key_indexes = [i for i, f in enumerate(plan.fields) if f.key]
    count = len(headers)
    table = origins[0]

    def pulse():
        progress("执行字段转换", projected)
        return 0

    staging.set_progress_handler(pulse, 200000)
    with output.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, quoting=csv.QUOTE_ALL)
        writer.writerow(headers)
        for n, record in enumerate(staging.execute(sql, {"spaces": JOIN_SPACES}), 1):
            projected = n
            if n % 1000 == 0:
                progress("执行字段转换", n)
                if f.tell() > MAX_OUTPUT:
                    raise ValueError("联调结果超过 128 MiB，请拆分数据范围")
            values = list(record[:count])
            lines = record[count : count + len(refs)]
            original = record[count + len(refs) + len(missing_flags) :]
            missing_mask = unmatched_mask = 0
            for idx, ln in enumerate(lines):
                if ln is not None:
                    info[idx]["matched"] += 1
                elif idx:
                    missing = record[count + len(refs) + idx - 1]
                    info[idx]["missingKey" if missing else "noMatch"] += 1
                    if missing:
                        missing_mask |= 1 << (idx - 1)
                    else:
                        unmatched_mask |= 1 << (idx - 1)
                    if len(info[idx]["examples"]) < 8:
                        info[idx]["examples"].append(dict(record=n, line=lines[0], missing=bool(missing)))
            line = lines[0]
            skip = set()
            applied = []
            for (idx, field), source in zip(checked_fields, original, strict=True):
                if (
                    idx in uses
                    and values[idx] is not None
                    and (source is None or field.op == "DICT" and source not in field.codes)
                ):
                    relation_gap = field.alias.startswith("j") and lines[int(field.alias[1:])] is None
                    kind = "unmatched" if relation_gap else "empty" if source is None else "unknown"
                    uses[idx][kind] += 1
                    applied.append(f"{idx}:{kind}")
                reason = _source_check(field, source, values[idx])
                if reason:
                    origin_i = 0 if field.alias == "s" else int(field.alias[1:])
                    note(n, origins[origin_i], lines[origin_i], field.target, reason, source)
                    skip.add(idx)
                    values[idx] = None
            key = (
                dump([values[i] for i in key_indexes])
                if all(values[i] is not None and str(values[i]).strip() for i in key_indexes)
                else None
            )
            if key is None:
                note(n, table, line, "组合主键", "主键缺失", "")
            for idx, (field, value) in enumerate(zip(plan.fields, values, strict=True)):
                if idx in skip or field.key and key is None and (value is None or not str(value).strip()):
                    continue
                reason = engine._violation(field, value)
                if reason:
                    origin_i = int(field.alias[1:]) if field.alias.startswith("j") else 0
                    note(n, origins[origin_i], lines[origin_i] or line, field.target, reason, value)
            result.execute(
                "INSERT INTO records VALUES(?,?,?,?,?,?,?,?)",
                (
                    n,
                    line,
                    dump(lines),
                    key,
                    dump(values),
                    missing_mask,
                    unmatched_mask,
                    ("," + ",".join(applied) + ",") if applied else None,
                ),
            )
            writer.writerow(values)
        if f.tell() > MAX_OUTPUT:
            raise ValueError("联调结果超过 128 MiB，请拆分数据范围")
    staging.set_progress_handler(None, 0)
    skipped = info[0]["rows"] - projected
    if projected == 0:
        note(0, table, 0, "过滤条件", "没有符合条件的记录", "")
    progress("核验目标组合主键", projected)
    result.set_progress_handler(lambda: (progress("核验目标组合主键", projected), 0)[1], 200000)
    result.execute("CREATE INDEX by_key ON records(business_key)")
    for n, line, value in result.execute("""SELECT r.n,r.line,r.business_key FROM records r JOIN (
       SELECT business_key FROM records WHERE business_key IS NOT NULL GROUP BY business_key HAVING count(*)>1
       ) d ON r.business_key=d.business_key"""):
        note(n, table, line, "组合主键", "主键重复", value)
    result.set_progress_handler(None, 0)
    return finalize()


def safe_cell(value):
    """Keep workbook exports inert in spreadsheet applications. Raw staging never calls this."""
    raw = str(value if value is not None else "")
    first = raw.lstrip()[:1]
    if first in ("=", "+", "@", "-", "＝", "＋", "－", "＠") and not re.fullmatch(
        r"-?[0-9]+(?:\.[0-9]+)?", raw
    ):
        return "'" + raw
    return raw


def write_findings(db, stream):
    writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
    writer.writerow(["投影序号", "源表", "源行", "字段", "原因", "原始或计算值（最多 2048 字）"])
    for row in db.execute("SELECT n,origin,line,field,reason,actual FROM issues ORDER BY rowid"):
        writer.writerow([safe_cell(v) for v in row])

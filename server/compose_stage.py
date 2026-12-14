"""Pre-aggregate each fact stream at its declared grain before joining. Keep row evidence."""

from __future__ import annotations

from . import compose_sql as sql, etl_runtime as runtime


def cols(names, alias=""):
    return ", ".join((alias + "." if alias else "") + f'"{key}"' for key in names)


def missing(names):
    return runtime._join_missing([f'"{k}"' for k in names])


def join(names, others, a="x", b="y"):
    return " AND ".join(f'{a}."{k}"={b}."{other}"' for k, other in zip(names, others, strict=True))


def check_key(conn, i, keys, name, issue, *, unique):
    if not keys:
        return
    k = cols(keys)
    table = sql.token(i)
    empty = missing(keys)
    for (line,) in conn.execute(
        f'SELECT "__rp_line" FROM {table} WHERE {empty}', {"spaces": runtime.JOIN_SPACES}
    ):
        issue(line, ",".join(keys), name + "缺失", "")
    if not unique:
        return
    conn.execute(f'CREATE INDEX "__rp_ids_{i}" ON {table}({k})')
    bad = f"SELECT {k} FROM {table} WHERE NOT ({empty}) GROUP BY {k} HAVING COUNT(*)>1"
    for line, *values in conn.execute(
        f'SELECT x."__rp_line",{cols(keys, "x")} FROM {table} x JOIN ({bad}) b USING ({k})',
        {"spaces": runtime.JOIN_SPACES},
    ):
        issue(line, ",".join(keys), name + "重复", runtime.dump(values))


def inspect_streams(conn, design, info, note):
    conn.execute("CREATE TEMP TABLE __rp_ids (cohort TEXT, identity TEXT, lane INTEGER, line INTEGER)")
    terms = design.composition["terms"]
    for i, s in enumerate(design.sources):
        src = sql.token(i)

        def issue(line, field, reason, raw):
            note(0, s["table"], line, field, reason, raw)

        conn.execute(sql.filters(i, s))
        count = conn.execute(f"SELECT COUNT(*) FROM {src}").fetchone()[0]
        info[i].update(
            selected=count,
            excluded=info[i]["rows"] - count,
            role=s["role"],
            system=s["system"],
            physical=s["physical"],
            extraRows=0,
            extraExamples=[],
            missing=s["missing"],
            extra=s["extra"],
        )
        check_key(conn, i, s["right"], "关联键", issue, unique=s["role"] == "属性")
        check_key(conn, i, s["identity"], "流水唯一键", issue, unique=True)
        if s["group"]:
            keys = cols(s["identity"])
            conn.execute(
                f'INSERT INTO __rp_ids SELECT ?,json_array({keys}),?,"__rp_line" FROM {src}',
                (s["group"].casefold(), i),
            )
        for t in (term for term in terms if term["lane"] == i and term["op"] != "计数"):
            # Missing groups may be zero by explicit agreement. Missing or invalid values never are.
            conn.create_function("rp_error", 1, lambda value: sql.invalid(t, value), deterministic=True)
            field = t["column"]
            for line, raw in conn.execute(
                f'SELECT "__rp_line","{field}" FROM {src} WHERE rp_error("{field}")<>? ', ("",)
            ):
                issue(line, field, sql.invalid(t, raw), raw)
    conn.execute("CREATE INDEX __rp_ix ON __rp_ids(cohort,identity)")
    for lane, line, identity in conn.execute("""
        SELECT lane,line,identity FROM __rp_ids JOIN (
         SELECT cohort,identity FROM __rp_ids GROUP BY cohort,identity HAVING min(lane)<>max(lane)
        ) USING(cohort,identity)
        """):
        s = design.sources[lane]
        note(0, s["table"], line, ",".join(s["identity"]), "跨源流水重复", identity)


def coverage(conn, design, info, note):
    base = sql.token(0)
    for i, s in enumerate(design.sources[1:], 1):
        src = sql.token(i)
        left, right = s["left"], s["right"]
        conn.execute(f'CREATE INDEX "__rp_search_{i}" ON {src}({cols(right)})')
        conn.execute(f'CREATE INDEX "__rp_back_{i}" ON {base}({cols(left)})')
        # A missing key is a data error, never a declaration of "no matching rows".
        for (line,) in conn.execute(
            f'SELECT "__rp_line" FROM {base} WHERE {missing(left)}', {"spaces": runtime.JOIN_SPACES}
        ):
            note(0, design.sources[0]["table"], line, ",".join(left), "主表关联键缺失", s["table"])
        condition = join(left, right)
        if s["role"] == "明细":
            # A valid detail group must have at most one corresponding spine record.
            fields = cols(left)
            for line, *key in conn.execute(f"""
                SELECT x."__rp_line",{cols(left, "x")} FROM {base} x JOIN (
                SELECT {fields} FROM {base} GROUP BY {fields} HAVING count(*)>1
                ) b USING({fields})"""):
                note(
                    0, design.sources[0]["table"], line, ",".join(left), "主表汇总粒度重复", runtime.dump(key)
                )
        for line, *key in conn.execute(f"""
            SELECT y."__rp_line",{cols(right, "y")} FROM {src} y
            WHERE NOT EXISTS (SELECT 1 FROM {base} x WHERE {condition})"""):
            info[i]["extraRows"] += 1
            if len(info[i]["extraExamples"]) < 8:
                info[i]["extraExamples"].append(line)
            if s["extra"] == "拒绝":
                note(0, s["table"], line, ",".join(right), "来源记录未关联主表", runtime.dump(key))
        if s["missing"] == "拒绝":
            for line, *key in conn.execute(f"""
                SELECT x."__rp_line",{cols(left, "x")} FROM {base} x
                WHERE NOT EXISTS (SELECT 1 FROM {src} y WHERE {condition})"""):
                note(
                    0,
                    design.sources[0]["table"],
                    line,
                    s["table"],
                    "来源未命中且未允许缺行",
                    runtime.dump(key),
                )


def array(expressions):
    # Older SQLite builds allow at most 127 arguments in one call.
    # Slice brackets only from complete generated arrays, never from individual column values.
    blocks = ["json_array(" + ",".join(expressions[i : i + 60]) + ")" for i in range(0, len(expressions), 60)]
    if len(blocks) < 2:
        return blocks[0] if blocks else "json_array()"
    return "'['||" + "||','||".join(f"substr({b},2,length({b})-2)" for b in blocks) + "||']'"


def proof(conn, result, spec, i):
    """Store one row per filtered source row, with original text and a pointer to the group."""
    s = spec["lanes"][i]
    terms = [t for t in spec["terms"] if t["lane"] == i]
    if not terms:
        return
    attrs = ["'1'" if t["op"] == "计数" else f'x."{t["column"]}"' for t in terms]
    fields = array(attrs)
    identity = s["identity"] or s["right"]
    table = sql.token(i)
    grain = f'"__rp_grain_{i}"'
    if s["role"] == "明细":
        condition = join(s["right"], s["right"])
    else:
        condition = 'x."__rp_line"=y."__rp_line"'
    raw = conn.execute(f"""SELECT {i},y."__rp_line",x."__rp_line",json_array({cols(identity, "x")}),{fields}
             FROM {table} x JOIN {grain} y ON {condition}""")
    result.executemany("INSERT INTO rp_inputs VALUES(?,?,?,?,?)", raw)
    values = array([f'"__rp_part_{t["index"]}"' for t in terms])
    result.executemany(
        "INSERT INTO rp_totals VALUES(?,?,?)", conn.execute(f'SELECT {i},"__rp_line", {values} FROM {grain}')
    )


def prepare(conn, result, design, bindings, info, note, blocked, progress):
    sql.register(conn)
    seen = {}
    for s, b in zip(design.sources, bindings, strict=True):
        # Two aliases may refer to different sheets of the same Excel file. Aliasing the same file
        # and sheet as distinct streams would otherwise count the same loan twice.
        src = b.get("source", {})
        sig = b.get("sha", ""), src.get("sheet", "")
        if sig[0] and sig in seen:
            note(0, s["table"], 0, "材料绑定", "来源与其他取数通道使用同一快照", seen[sig])
        seen[sig] = s["table"]
    if blocked():
        return
    progress("检查流水与跨源防重", 0)
    inspect_streams(conn, design, info, note)
    if blocked():
        return
    progress("核对来源覆盖", 0)
    coverage(conn, design, info, note)
    if blocked():
        return
    result.execute(
        "CREATE TABLE rp_inputs(lane INTEGER, anchor INTEGER, line INTEGER, identity TEXT, raw TEXT, PRIMARY KEY(lane,anchor,line)) WITHOUT ROWID"
    )
    result.execute(
        "CREATE TABLE rp_totals(lane INTEGER, anchor INTEGER, amounts TEXT, PRIMARY KEY(lane,anchor)) WITHOUT ROWID"
    )
    for i, s in enumerate(design.sources):
        progress("分路汇总 " + s["table"], 0)
        conn.execute(sql.grouping(i, s, design.composition["terms"]))
        grain = f'"__rp_grain_{i}"'
        if i:
            conn.execute(f'CREATE UNIQUE INDEX "__rp_grain_key_{i}" ON {grain} ({cols(s["right"])})')
        if s["role"] != "明细":
            conn.execute(f'CREATE UNIQUE INDEX "__rp_grain_line_{i}" ON {grain} ("__rp_line")')
        info[i]["groups"] = conn.execute(f"SELECT COUNT(*) FROM {grain}").fetchone()[0]
        proof(conn, result, design.composition, i)

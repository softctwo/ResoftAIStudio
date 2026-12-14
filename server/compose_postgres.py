"""Compile verified lanes to independent PostgreSQL grouping statements and audit queries.

Names in executable SQL are fixed slots. Conditions come from the same restricted predicate parser
as the sandbox. Numerical subtotals are exact integers in 10^-22 target units.
"""

from __future__ import annotations

from . import etl_pgsql as pg, etl_runtime as rt, compose_sql


def ref(i):
    return "s" if not i else f"j{i}"


def keep(i):
    return f"pg_temp.rp_k{i + 1}"


def grain(i):
    return f"pg_temp.rp_g{i + 1}"


def missing(cols):
    return " OR ".join(pg.blank(c) for c in cols)


def equation(left, right):
    return " AND ".join(f"x.{a}=y.{b}" for a, b in zip(left, right, strict=True))


def gate(label):
    return f"CREATE TEMP TABLE {label} ON COMMIT DROP AS SELECT 1 AS ok WHERE NOT EXISTS (SELECT FROM pg_temp.rp_errors);"


def error(i, line, field, reason, query):
    return f"INSERT INTO pg_temp.rp_errors SELECT {i + 1},{line},{pg.literal(field)},{pg.literal(reason)} {query};"


def amount_error(t, c):
    # Keep each class separate to preserve identical review reasons on both engines.
    checks = [(f"{c} IS NULL OR {c} !~ '^-?[0-9]{{1,38}}([.][0-9]{{1,12}})?$'", "组成金额缺失或格式无效")]
    if t["family"] == "int":
        checks.append((f"strpos({c},'.')>0", "整型组成金额含小数"))
    elif t["size"]:
        checks.append(
            (
                f"length(ltrim(split_part(ltrim({c},'-'),'.',1),'0'))>{t['size'] - t['scale']} OR length(split_part({c},'.',2))>{t['scale']}",
                "组成金额超过源字段精度",
            )
        )
    return "CASE " + " ".join(f"WHEN {test} THEN {pg.literal(reason)}" for test, reason in checks) + " END"


def display(scaled, scale):
    # A cast straight to the target DECIMAL would silently round errors away.
    unit = "0." + "0" * (compose_sql.PLACES - 1) + "1"
    amount = f"trim_scale(({scaled}) * {unit}::numeric)"
    if not scale:
        return f"({amount})::text"
    return f"""(SELECT n::text || CASE WHEN scale(n)=0 THEN '.' ELSE '' END ||
           repeat('0', greatest(0, {int(scale)} - scale(n))) FROM (SELECT {amount} AS n) rp_number)"""


class Program(pg.Program):
    def __init__(self, book, design):
        super().__init__(book, design)
        self.terms = [
            [t for t in design.composition["terms"] if t["lane"] == i] for i, _ in enumerate(self.sources)
        ]

    def slots_for(self, i, cols):
        return [self.slot(ref(i), n) for n in cols]

    def setup(self):
        return (
            super().setup()
            + "CREATE TEMP TABLE rp_hashes (stream integer PRIMARY KEY, digest text NOT NULL) ON COMMIT DROP;\n"
        )

    def check_inputs(self):
        text = [
            "CREATE TEMP TABLE rp_param ON COMMIT DROP AS SELECT report_day, "
            + pg.literal(pg.SPACES)
            + " AS spaces FROM pg_temp.rp_day;",
            "DO $$ BEGIN IF (SELECT count(*) FROM pg_temp.rp_param)<>1 THEN RAISE EXCEPTION 'A single report day is required'; END IF; END $$;",
            f"DO $$ BEGIN IF (SELECT count(*) FROM pg_temp.rp_hashes WHERE stream BETWEEN 1 AND {len(self.sources)})<>{len(self.sources)} THEN RAISE EXCEPTION 'Missing snapshot digest'; END IF; END $$;",
            "INSERT INTO pg_temp.rp_errors SELECT stream,0,'材料绑定','来源与其他取数通道使用同一快照' FROM (SELECT stream,min(stream) OVER (PARTITION BY digest) AS first_id FROM pg_temp.rp_hashes) h WHERE stream>first_id;",
            gate("rp_files_ok"),
            'CREATE TEMP TABLE rp_ids (cohort integer, identity_text text COLLATE "C", lane integer, line_no bigint, key_names text) ON COMMIT DROP;',
        ]
        groups = {}
        for i, s in enumerate(self.sources):
            where, _ = rt.predicate(
                s["condition"],
                s["physical"],
                "",
                render_field=lambda col: "s." + self.slot(ref(i), col),
                render_period=lambda kind: pg.DAY if kind == ":date" else pg.DAY8,
                render_literal=pg.literal,
            )
            text.append(
                f"CREATE TEMP TABLE rp_k{i + 1} ON COMMIT DROP AS SELECT s.* FROM pg_temp.rp_s{i + 1} s CROSS JOIN pg_temp.rp_param p CROSS JOIN pg_temp.rp_files_ok"
                + (" WHERE " + where if where else "")
                + ";"
            )
            text.append(f"ANALYZE {keep(i)};")
            for fields, key, unique in [
                (s["right"], "关联键", s["role"] == "属性"),
                (s["identity"], "流水唯一键", True),
            ]:
                if not fields:
                    continue
                cols = self.slots_for(i, fields)
                label = ",".join(fields)
                absent = missing(cols)
                text.append(
                    error(
                        i,
                        "line_no",
                        label,
                        key + "缺失",
                        f"FROM {keep(i)} CROSS JOIN pg_temp.rp_param p WHERE {absent}",
                    )
                )
                if unique:
                    text.append(
                        error(
                            i,
                            "line_no",
                            label,
                            key + "重复",
                            f"FROM (SELECT line_no,count(*) OVER(PARTITION BY {','.join(cols)}) AS qty FROM {keep(i)} CROSS JOIN pg_temp.rp_param p WHERE NOT ({absent})) d WHERE qty>1",
                        )
                    )
            if s["group"]:
                cohort = groups.setdefault(s["group"].casefold(), len(groups) + 1)
                terms = ",".join(self.slots_for(i, s["identity"]))
                text.append(
                    f"INSERT INTO pg_temp.rp_ids SELECT {cohort},json_build_array({terms})::text,{i + 1},line_no,{pg.literal(','.join(s['identity']))} FROM {keep(i)};"
                )
            for t in self.terms[i]:
                if t["op"] == "计数":
                    continue
                check = amount_error(t, self.slot(ref(i), t["column"]))
                text.append(
                    f"INSERT INTO pg_temp.rp_errors SELECT {i + 1},line_no,{pg.literal(t['column'])},why FROM (SELECT line_no,{check} AS why FROM {keep(i)}) a WHERE why IS NOT NULL;"
                )
        text.extend(
            [
                """INSERT INTO pg_temp.rp_errors SELECT lane,line_no,key_names,'跨源流水重复' FROM pg_temp.rp_ids
JOIN (SELECT cohort,identity_text FROM pg_temp.rp_ids GROUP BY cohort,identity_text HAVING min(lane)<>max(lane)) d
USING (cohort,identity_text);""",
                gate("rp_streams_ok"),
            ]
        )
        for i, s in enumerate(self.sources[1:], 1):
            left = self.slots_for(0, s["left"])
            right = self.slots_for(i, s["right"])
            cond = equation(left, right)
            a, b = ",".join(s["left"]), ",".join(s["right"])
            head = f"FROM {keep(0)} x CROSS JOIN pg_temp.rp_streams_ok"
            text.append(
                error(
                    0,
                    "line_no",
                    a,
                    "主表关联键缺失",
                    f"{head} CROSS JOIN pg_temp.rp_param p WHERE {missing(left)}",
                )
            )
            if s["role"] == "明细":
                text.append(
                    error(
                        0,
                        "line_no",
                        a,
                        "主表汇总粒度重复",
                        f"FROM (SELECT line_no,count(*) OVER(PARTITION BY {','.join(left)}) AS qty {head}) d WHERE qty>1",
                    )
                )
            if s["extra"] == "拒绝":
                text.append(
                    error(
                        i,
                        "line_no",
                        b,
                        "来源记录未关联主表",
                        f"FROM {keep(i)} y CROSS JOIN pg_temp.rp_streams_ok WHERE NOT EXISTS (SELECT 1 FROM {keep(0)} x WHERE {cond})",
                    )
                )
            if s["missing"] == "拒绝":
                text.append(
                    error(
                        0,
                        "line_no",
                        s["table"],
                        "来源未命中且未允许缺行",
                        f"{head} WHERE NOT EXISTS (SELECT 1 FROM {keep(i)} y WHERE {cond})",
                    )
                )
        text.append(gate("rp_coverage_ok"))
        return "\n".join(text) + "\n"

    # Only verified source records participate in the cross-lane join.
    def table_for(self, i):
        return grain(i)

    def compile_value(self, f):
        if not f.parts:
            return super().compile_value(f)
        pieces = []
        for t in f.parts:
            col = f"{ref(t['lane'])}.p{t['index']}"
            pieces.append(f"coalesce({col},0)" if t["zero"] else col)
        return display(" + ".join(pieces), f.target_type.scale or 0), None

    def grouping(self, i, source):
        grouped = source["role"] == "明细"
        keys = ",".join("x." + c for c in self.slots_for(i, source["right"]))
        columns = ["min(x.line_no) AS line_no", keys] if grouped else ["x.*"]
        for t in self.terms[i]:
            raw = "1" if t["op"] == "计数" else "x." + self.slot(ref(i), t["column"])
            # Force numeric arithmetic before multiplication. A malformed input blocks the entire stage.
            power = compose_sql.PLACES + t["shift"]
            factor = str(t["sign"] * 10**power)
            value = f"({raw}::numeric * ({factor}::numeric))"
            if grouped:
                value = f"sum({value})"
            columns.append(f"trim_scale({value}) AS p{t['index']}")
        group = " GROUP BY " + keys if grouped else ""
        return (
            f"CREATE TEMP TABLE rp_g{i + 1} ON COMMIT DROP AS\nSELECT "
            + ",\n  ".join(columns)
            + f"\nFROM {keep(i)} x CROSS JOIN pg_temp.rp_coverage_ok"
            + group
            + f";\nANALYZE {grain(i)};"
        )

    def projection(self):
        return (
            "\n\n".join(self.grouping(i, s) for i, s in enumerate(self.sources))
            + "\n\n"
            + super().projection()
        )

    def audit_files(self):
        # Compare original members, independent lane subtotals and main-to-group references.
        queries = {"members": [], "totals": [], "links": [], "coverage": [], "outside": []}
        joins = ",".join(f"line_{i + 1}" for i in range(len(self.sources)))
        queries["links"].append(f"SELECT line_1,array_to_json(ARRAY[{joins}]) FROM pg_temp.rp_rows")
        for i, s in enumerate(self.sources):
            left = self.slots_for(0, s["left"])
            right = self.slots_for(i, s["right"])
            outside = (
                f"(SELECT count(*) FROM {keep(i)} y WHERE NOT EXISTS (SELECT 1 FROM {keep(0)} x WHERE {equation(left, right)}))"
                if i
                else "0"
            )
            queries["coverage"].append(
                f"SELECT {i},(SELECT count(*) FROM {keep(i)}),(SELECT count(*) FROM {grain(i)}),{outside}"
            )
            if i:
                queries["outside"].append(
                    f"SELECT {i},y.line_no FROM {keep(i)} y WHERE NOT EXISTS (SELECT 1 FROM {keep(0)} x WHERE {equation(left, right)})"
                )
            if not self.terms[i]:
                continue
            on = equation(right, right) if s["role"] == "明细" else "x.line_no=y.line_no"
            ids = ",".join("x." + c for c in self.slots_for(i, s["identity"] or s["right"]))
            raw = ",".join(
                "'1'" if t["op"] == "计数" else "x." + self.slot(ref(i), t["column"]) for t in self.terms[i]
            )
            amounts = ",".join(f"p{t['index']}::text" for t in self.terms[i])
            queries["members"].append(
                f"SELECT {i},y.line_no,x.line_no,array_to_json(ARRAY[{ids}]::text[]),array_to_json(ARRAY[{raw}]::text[]) FROM {keep(i)} x JOIN {grain(i)} y ON {on}"
            )
            queries["totals"].append(f"SELECT {i},line_no,array_to_json(ARRAY[{amounts}]) FROM {grain(i)}")
        out = []
        for name, statements in queries.items():
            if not statements:
                continue
            order = {"members": "1,2,3", "totals": "1,2", "outside": "1,2"}.get(name, "1")
            union = " UNION ALL ".join(statements)
            # Use COPY TO STDOUT instead of \copy, so a multi-lane query needn't fit one psql line.
            out.extend(
                [
                    f"\\o {name}.csv",
                    f"COPY (SELECT * FROM ({union}) a WHERE NOT EXISTS (SELECT 1 FROM pg_temp.rp_errors) ORDER BY {order}) TO STDOUT WITH (FORMAT csv,FORCE_QUOTE *,ENCODING 'UTF8');",
                    r"\o",
                ]
            )
        return out

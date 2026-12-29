"""Lossless, fixed-template sums for the dbx and local SQLite readers.

The amount column is read as text, just as for a detail query. Only canonical
fixed-point inputs are eligible. Never use floating-point SUM or a permissive
cast for deciding whether a value is valid.
"""

from __future__ import annotations

from decimal import Decimal
import re

from . import sql_dialect as dialects

# SQLite SUM of INTEGER values either stays integral or reports overflow.
# A seven-digit chunk accommodates > 900 billion rows even at its maximum.
CHUNKS = (5, 7, 7, 7, 6, 6)
SCALE = 12
BAD = "金额须为十进制文本，整数最多 26 位、小数最多 12 位。请先查询“按机构检查金额格式”定位问题行"
CORRUPT = "库内金额汇总结果不完整或精度异常，已停止计算"


def measures(dialect):
    values = (
        ["#part" + str(i) for i in range(len(CHUNKS))]
        if dialect == "sqlite"
        else ["#sum"]
    )
    return ["#invalid", "#scale", *values]


def _sqlite(source):
    # Keep sign and the decimal point out of all integer slices. Check that
    # the original text contains no NUL (SQLite length stops at a NUL).
    relation = f"""(
  SELECT rp_input.*,
         CASE WHEN rp_point = 0 THEN rp_abs ELSE SUBSTR(rp_abs, 1, rp_point - 1) END AS rp_whole,
         CASE WHEN rp_point = 0 THEN '' ELSE SUBSTR(rp_abs, rp_point + 1) END AS rp_fraction
  FROM (
    SELECT rp_signs.*, INSTR(rp_abs, '.') AS rp_point
    FROM (
      SELECT rp_values.*,
             CASE WHEN SUBSTR(rp_value, 1, 1) = '-' THEN -1 ELSE 1 END AS rp_sign,
             CASE WHEN SUBSTR(rp_value, 1, 1) = '-' THEN SUBSTR(rp_value, 2) ELSE rp_value END AS rp_abs
      FROM {source}
    ) AS rp_signs
  ) AS rp_input
) AS rp_parts"""
    ok = """INSTR(rp_value, CHAR(0)) = 0
            AND LENGTH(rp_whole) BETWEEN 1 AND 26 AND rp_whole NOT GLOB '*[^0-9]*'
            AND (rp_point = 0 OR (LENGTH(rp_fraction) BETWEEN 1 AND 12
                 AND rp_fraction NOT GLOB '*[^0-9]*'))"""
    values = [f"SUM(CASE WHEN {ok} THEN 0 ELSE 1 END)", "MAX(LENGTH(rp_fraction))"]
    offset = -26
    for width in CHUNKS:
        if offset < 0:
            part = f"SUBSTR('{'0' * 26}' || rp_whole, {offset}, {width})"
        else:
            part = f"SUBSTR(rp_fraction || '000000000000', {offset + 1}, {width})"
        values.append(f"SUM(rp_sign * CAST({part} AS INTEGER))")
        offset += width
    return relation, values, ok


def _native(source, dialect):
    # Appending a sentinel also rejects trailing line terminators on engines
    # whose end-of-string regex anchor can match before a final newline.
    regex = "'^-?[0-9]{1,26}([.][0-9]{1,12})?!$'"
    dialects.require(dialect)
    marked = dialects.concat(dialect, "rp_value", "'!'")
    if dialect in ("mysql",):
        valid = f"REGEXP_LIKE({marked}, {regex}, 'c')"
    elif dialect == "hive":
        valid = f"{marked} RLIKE {regex}"
    elif dialect in ("oracle", "dameng", "db2"):
        valid = f"REGEXP_LIKE({marked}, {regex})"
    else:
        valid = f"""{marked} COLLATE "C" ~ {regex}"""
    if dialect in ("oracle", "dameng"):
        dot = "INSTR(rp_value, '.')"
    elif dialect == "db2":
        dot = "LOCATE('.', rp_value)"
    elif dialect == "hive":
        dot = "INSTR(rp_value, '.')"
    else:
        dot = "POSITION('.' IN rp_value)"
    return (
        source,
        [
            f"SUM(CASE WHEN {valid} THEN 0 ELSE 1 END)",
            f"MAX(CASE WHEN {dot} = 0 THEN 0 ELSE LENGTH(rp_value) - {dot} END)",
            f"SUM(CASE WHEN {valid} THEN CAST(rp_value AS DECIMAL(38,12)) ELSE 0 END)",
        ],
        valid,
    )


def present(value, dialect):
    char = "CHR" if dialect in ("postgres", "gauss", "oracle", "dameng", "db2") else "CHAR"
    for code in (9, 10, 13):
        value = f"REPLACE({value}, {char}({code}), '')"
    return f"LENGTH(TRIM({value})) > 0"


def _source(dialect, fields, value, scoped_from):
    char = dialects.text_cast(dialect)
    projection = [*fields, f"CAST({value} AS {char}) AS rp_value"]
    source = "(\n        SELECT " + ",\n               ".join(projection)
    return char, source + "\n        " + scoped_from.replace(
        "\n", "\n        "
    ) + "\n      )" + dialects.table_alias(dialect, "rp_values")


def exceptions(dialect, fields, value, scoped_from, limit, check):
    """One query counts the population before filtering and verifies the result size after."""
    char, source = _source(dialect, fields, value, scoped_from)
    if check in ("blank", "present"):
        relation, valid = source, present("rp_value", dialect)
    else:
        relation, _, valid = (
            _sqlite(source) if dialect == "sqlite" else _native(source, dialect)
        )
    match = 0 if check == "present" else 1
    names = ", ".join(f"rp_{i}" for i in range(len(fields)))
    body = (
        f"SELECT {names}, rp_{len(fields)},\n"
        f"       CAST(COUNT(*) OVER () AS {char}) AS rp_total\n"
        f"FROM (\n  SELECT {names},\n"
        f"         CAST(COUNT(*) OVER () AS {char}) AS rp_{len(fields)},\n"
        f"         CASE WHEN {valid} THEN 0 ELSE 1 END AS rp_issue\n"
        f"  FROM {relation}\n)" + dialects.table_alias(dialect, "rp_audit") + f"\nWHERE rp_issue = {match}"
        + "\nORDER BY "
        + ", ".join(str(i + 1) for i in range(len(fields) + 1))
    )
    return dialects.paginate(dialect, body, limit + 1)


def select(dialect, dimensions, amount, scoped_from, limit, *, audit=False):
    """All identifiers and scope literals have already been checked and quoted."""
    char, source = _source(dialect, dimensions, amount, scoped_from)
    relation, parts, _ = (
        _sqlite(source) if dialect == "sqlite" else _native(source, dialect)
    )
    if audit:
        parts = parts[:1]
    fields = ["rp_" + str(i) for i in range(len(dimensions))]
    for expr in ["COUNT(*)", *parts, "SUM(COUNT(*)) OVER ()"]:
        fields.append(f"CAST({expr} AS {char}) AS rp_{len(fields)}")
    fields.append(f"CAST(COUNT(*) OVER () AS {char}) AS rp_total")
    body = (
        "SELECT "
        + ",\n       ".join(fields)
        + "\nFROM "
        + relation
        + "\nGROUP BY "
        + ", ".join(str(i + 1) for i in range(len(dimensions)))
        + "\nORDER BY "
        + ", ".join(str(i + 1) for i in range(len(dimensions)))
    )
    return dialects.paginate(dialect, body, limit + 1)


def read(row, dialect):
    """Reassemble a signed, scaled integer and its original display scale."""
    n = row["#rows"]
    if row.get("#invalid") != "0":
        raise ValueError(BAD)
    scale = row.get("#scale")
    if not isinstance(scale, str) or not re.fullmatch("[0-9]|1[0-2]", scale):
        raise ValueError(CORRUPT)
    if dialect == "sqlite":
        scaled = 0
        for i, width in enumerate(CHUNKS):
            value = row.get("#part" + str(i))
            if not isinstance(value, str) or not re.fullmatch("-?[0-9]{1,19}", value):
                raise ValueError(CORRUPT)
            base = 10**width
            if abs(int(value)) > n * (base - 1):
                raise ValueError(CORRUPT)
            scaled = scaled * base + int(value)
    else:
        value = row.get("#sum")
        if not isinstance(value, str) or not re.fullmatch(
            r"-?[0-9]{1,42}(?:\.[0-9]{1,12})?", value
        ):
            raise ValueError(CORRUPT)
        whole, _, fraction = value.lstrip("-").partition(".")
        scaled = int(whole + fraction.ljust(SCALE, "0")) * (
            -1 if value.startswith("-") else 1
        )
    step = 10 ** (SCALE - int(scale))
    if abs(scaled) >= n * 10**38 or scaled % step:
        raise ValueError(CORRUPT)
    # String construction is independent of the caller's Decimal precision.
    return Decimal(f"{scaled // step}e-{scale}")

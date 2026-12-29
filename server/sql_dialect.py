"""统一方言层：分页、日期、截取拼接、标识符引号、批量取数与驱动探测。作者：张彦龙

作业、采集 SQL 和 dbx 只读取数共用这一层。不连接客户库，也不把工作簿文本当作 SQL 片段。
"""

from __future__ import annotations

import importlib
import os
import re

DIALECTS = {
    "sqlite": "SQLite 3.37+",
    "postgres": "PostgreSQL 16+",
    "mysql": "MySQL 8",
    "oracle": "Oracle 19c",
    "db2": "DB2 11.5",
    "gauss": "GaussDB / openGauss",
    "dameng": "达梦 DM8",
    "hive": "Hive / Inceptor",
}

# 模块名、安装提示。sqlite 使用标准库，不需要额外驱动。
DRIVERS = {
    "sqlite": ("sqlite3", "Python 标准库已包含 sqlite3，无需另装驱动"),
    "postgres": ("psycopg", "请安装 PostgreSQL 驱动：pip install 'psycopg[binary]'"),
    "gauss": ("psycopg", "GaussDB / openGauss 使用 PostgreSQL 协议驱动：pip install 'psycopg[binary]'"),
    "mysql": ("pymysql", "请安装 MySQL 驱动：pip install pymysql"),
    "oracle": ("oracledb", "请安装 Oracle 驱动：pip install oracledb"),
    "db2": ("ibm_db", "请安装 DB2 驱动：pip install ibm_db"),
    "dameng": ("dmPython", "请安装达梦客户端及 dmPython 驱动"),
    "hive": ("impyla", "请安装 Hive 驱动：pip install impyla"),
}

IDENT = re.compile(r"[^\W\d]\w{0,95}")
BACKTICK = {"mysql", "hive"}
CONCAT_FN = {"mysql", "hive"}
LIMIT_OFFSET = {"sqlite", "postgres", "mysql", "gauss"}
ORACLE_LIKE = {"oracle", "dameng"}


def require(name):
    if name not in DIALECTS:
        raise ValueError(
            "请选择 SQLite、PostgreSQL、MySQL、Oracle、DB2、GaussDB、达梦或 Hive"
        )
    return name


def family(name):
    require(name)
    if name in ("postgres", "gauss"):
        return "postgres"
    if name in ORACLE_LIKE:
        return "oracle"
    if name in ("mysql", "hive"):
        return "mysql"
    return name


def quote_ident(dialect, name):
    require(dialect)
    if not isinstance(name, str) or not IDENT.fullmatch(name):
        raise ValueError("请先核实字段物理名称")
    if dialect in BACKTICK:
        return "`" + name.replace("`", "``") + "`"
    return '"' + name.replace('"', '""') + '"'


def literal(dialect, value):
    require(dialect)
    if value is None:
        return "NULL"
    text = str(value)
    if "\x00" in text:
        raise ValueError("作业文本不能包含 NUL 字符")
    quoted = "'" + text.replace("'", "''") + "'"
    if dialect in ("mysql", "hive"):
        quoted = quoted.replace("\\", "\\\\")
    return quoted


def substr(dialect, expr, start, length=None):
    require(dialect)
    if dialect == "db2":
        if length is None:
            return f"SUBSTR({expr}, {start})"
        return f"SUBSTR({expr}, {start}, {length})"
    if length is None:
        return f"SUBSTR({expr}, {start})"
    return f"SUBSTR({expr}, {start}, {length})"


def concat(dialect, *parts):
    require(dialect)
    if not parts:
        raise ValueError("拼接至少需要一段文本")
    if dialect in CONCAT_FN:
        return "CONCAT(" + ", ".join(parts) + ")"
    return " || ".join(parts)


def paginate(dialect, sql, limit, offset=0):
    require(dialect)
    if type(limit) is not int or limit < 1:
        raise ValueError("分页行数无效")
    if type(offset) is not int or offset < 0:
        raise ValueError("分页偏移无效")
    text = sql.rstrip().rstrip(";")
    if dialect == "hive":
        if offset:
            return text + f"\nLIMIT {offset},{limit}"
        return text + f"\nLIMIT {limit}"
    if dialect in LIMIT_OFFSET:
        clause = f"LIMIT {limit}"
        if offset:
            clause += f" OFFSET {offset}"
        return text + "\n" + clause
    if dialect == "db2":
        if offset:
            return text + f"\nOFFSET {offset} ROWS FETCH FIRST {limit} ROWS ONLY"
        return text + f"\nFETCH FIRST {limit} ROWS ONLY"
    if offset:
        return text + f"\nOFFSET {offset} ROWS FETCH NEXT {limit} ROWS ONLY"
    return text + f"\nFETCH NEXT {limit} ROWS ONLY"


def batch_size(limit, page=2000):
    if type(limit) is not int or limit < 1:
        raise ValueError("批量取数上限无效")
    return min(limit, page)


def table_alias(dialect, name):
    require(dialect)
    if dialect in ("oracle", "dameng"):
        return " " + name
    return " AS " + name


def text_cast(dialect):
    require(dialect)
    if dialect == "mysql":
        return "CHAR CHARACTER SET utf8mb4"
    if dialect == "hive":
        return "STRING"
    if dialect in ORACLE_LIKE:
        return "VARCHAR2(2048)"
    if dialect == "db2":
        return "VARCHAR(2048)"
    return "TEXT"


def collation(dialect):
    require(dialect)
    if dialect == "sqlite":
        return "BINARY"
    if dialect == "mysql":
        return "utf8mb4_0900_bin"
    if dialect in ("postgres", "gauss"):
        return '"C"'
    return ""


def driver_status(dialect):
    require(dialect)
    module, hint = DRIVERS[dialect]
    try:
        importlib.import_module(module)
    except ImportError:
        return dict(dialect=dialect, available=False, module=module, hint=hint)
    return dict(dialect=dialect, available=True, module=module, hint=hint)


def require_driver(dialect):
    status = driver_status(dialect)
    if not status["available"]:
        raise ValueError(status["hint"] + "。当前环境缺少该驱动，已停止连接，未中断服务")
    return status


def row_cap():
    raw = os.environ.get("RESOFT_DBX_ROW_CAP", "1000000")
    if not re.fullmatch(r"[1-9][0-9]{0,8}", raw):
        raise ValueError("RESOFT_DBX_ROW_CAP 须为正整数")
    return int(raw)


def byte_cap():
    raw = os.environ.get("RESOFT_DBX_BYTE_CAP", str(256 * 1024 * 1024))
    if not re.fullmatch(r"[1-9][0-9]{0,11}", raw):
        raise ValueError("RESOFT_DBX_BYTE_CAP 须为正整数")
    return int(raw)

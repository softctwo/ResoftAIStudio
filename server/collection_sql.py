"""Metadata-only SQL for an approved, finite list of objects. No connections or submitted SQL."""

from __future__ import annotations

import re

from . import sql_dialect as sql

DIALECTS = {
    "postgres": "PostgreSQL 16",
    "oracle": "Oracle 19c",
    "mysql": "MySQL 8",
    "sqlite": "SQLite 3.37+",
    "db2": "DB2 11.5",
    "gauss": "GaussDB / openGauss",
    "dameng": "达梦 DM8",
    "hive": "Hive / Inceptor",
}
COLUMNS = {
    "task_id": "采集单号，须与任务完全一致",
    "db_schema": "来源模式或数据库名，区分大小写",
    "table_name": "原始对象名，不要手工拼接前缀",
    "column_name": "物理字段",
    "data_type": "声明类型，含可取得的长度和精度",
    "is_nullable": "允许空值，Y / N，未知留空",
    "is_pk": "参与主键，Y / N，未知留空",
    "field_count": "本表可见列数，用于检查文件是否缺行",
    "column_note": "列注释，限已获授权的非敏感内容",
}
IDENTIFIER = re.compile(r"[\w][\w$#]{0,127}")
PART = 500
MAX_SCOPE = 5000


def names(dialect, schema, tables, limit=PART):
    if dialect not in DIALECTS:
        raise ValueError("请选择支持的数据库")
    sql.require(dialect)
    if not IDENTIFIER.fullmatch(schema) or (dialect == "sqlite" and schema != "main"):
        raise ValueError("请核对库或模式名，SQLite 仅支持 main")
    if not isinstance(tables, list) or not 1 <= len(tables) <= limit:
        raise ValueError(f"请逐张指定 1 至 {limit} 张表，不能使用通配符")
    result = {}
    for t in tables:
        if not isinstance(t, str) or len(t) > 192:
            raise ValueError("请核实采集表名")
        prefix, sep, name = t.rpartition(".")
        if sep and prefix.casefold() != schema.casefold():
            raise ValueError("带前缀的表必须属于指定模式，每次采集一个模式")
        if not IDENTIFIER.fullmatch(name):
            raise ValueError("仅支持常规物理名称，不能使用表达式、通配符、引号或空格")
        if name.casefold() in result:
            raise ValueError("同一张表重复出现或包含仅大小写不同的表，请先核实")
        result[name.casefold()] = (name, t)
    return list(result.values())


def generate(task, dialect, schema, tables, comments=False):
    if not re.fullmatch(r"RP[0-9a-f]{32}", task):
        raise ValueError("请重新预览采集单")
    objects = names(dialect, schema, tables)
    values = ",\n    ".join("'" + name + "'" for name, _ in objects)
    spec = dict(task=task, owner=schema, objects=values)
    if dialect == "postgres":
        comment = (
            ",\n       coalesce(pg_catalog.col_description(c.oid,a.attnum), '') AS column_note"
            if comments
            else ""
        )
        statement = """SELECT '{task}' AS task_id,
       n.nspname AS db_schema, c.relname AS table_name, a.attname AS column_name,
       pg_catalog.format_type(a.atttypid,a.atttypmod) AS data_type,
       CASE WHEN a.attnotnull THEN 'N' ELSE 'Y' END AS is_nullable,
       CASE WHEN EXISTS (
           SELECT 1 FROM pg_catalog.pg_constraint k
           WHERE k.conrelid=c.oid AND k.contype='p' AND a.attnum=ANY(k.conkey)
       ) THEN 'Y' ELSE 'N' END AS is_pk,
       COUNT(*) OVER (PARTITION BY c.oid) AS field_count{comment}
FROM pg_catalog.pg_namespace n
JOIN pg_catalog.pg_class c ON c.relnamespace=n.oid
JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
WHERE CAST(n.nspname AS text)='{owner}' AND c.relkind IN ('r','p','v','m','f')
  AND a.attnum>0 AND NOT a.attisdropped
  AND CAST(c.relname AS text) IN (
    {objects}
  )
ORDER BY c.relname,a.attnum;"""
    elif dialect == "mysql":
        comment = ",\n       c.COLUMN_COMMENT AS column_note" if comments else ""
        statement = """SELECT '{task}' AS task_id,
       c.TABLE_SCHEMA AS db_schema, c.TABLE_NAME AS table_name, c.COLUMN_NAME AS column_name,
       CASE WHEN c.DATA_TYPE IN ('enum','set') THEN c.DATA_TYPE
            ELSE c.COLUMN_TYPE END AS data_type,
       CASE WHEN c.IS_NULLABLE='YES' THEN 'Y' ELSE 'N' END AS is_nullable,
       CASE WHEN EXISTS (
           SELECT 1 FROM information_schema.KEY_COLUMN_USAGE k
           WHERE k.TABLE_SCHEMA=c.TABLE_SCHEMA AND k.TABLE_NAME=c.TABLE_NAME
             AND k.COLUMN_NAME=c.COLUMN_NAME AND k.CONSTRAINT_NAME='PRIMARY'
       ) THEN 'Y' ELSE 'N' END AS is_pk,
       COUNT(*) OVER (PARTITION BY c.TABLE_SCHEMA,c.TABLE_NAME) AS field_count{comment}
FROM information_schema.COLUMNS c
WHERE CAST(c.TABLE_SCHEMA AS BINARY)='{owner}'
  AND CAST(c.TABLE_NAME AS BINARY) IN (
    {objects}
  )
ORDER BY c.TABLE_NAME,c.ORDINAL_POSITION;"""
    elif dialect == "oracle":
        comment = ",\n       m.COMMENTS AS column_note" if comments else ""
        spec["join"] = (
            """\nLEFT JOIN SYS.ALL_COL_COMMENTS m ON m.OWNER=c.OWNER
     AND m.TABLE_NAME=c.TABLE_NAME AND m.COLUMN_NAME=c.COLUMN_NAME"""
            if comments
            else ""
        )
        statement = """SELECT '{task}' AS task_id,
       c.OWNER AS db_schema, c.TABLE_NAME AS table_name, c.COLUMN_NAME AS column_name,
       CASE WHEN c.DATA_TYPE IN ('CHAR','NCHAR','VARCHAR2','NVARCHAR2')
              THEN c.DATA_TYPE || '(' || c.CHAR_LENGTH || ')'
            WHEN c.DATA_TYPE='NUMBER' AND c.DATA_PRECISION IS NOT NULL
              THEN 'NUMBER(' || c.DATA_PRECISION || ',' || COALESCE(c.DATA_SCALE,0) || ')'
            WHEN c.DATA_TYPE='NUMBER' AND c.DATA_SCALE IS NOT NULL
              THEN 'NUMBER(*,' || c.DATA_SCALE || ')'
            WHEN c.DATA_TYPE='RAW' THEN 'RAW(' || c.DATA_LENGTH || ')'
            ELSE c.DATA_TYPE END AS data_type,
       c.NULLABLE AS is_nullable,
       CASE WHEN EXISTS (
           SELECT 1 FROM SYS.ALL_CONSTRAINTS k
           JOIN SYS.ALL_CONS_COLUMNS a ON a.OWNER=k.OWNER
                AND a.CONSTRAINT_NAME=k.CONSTRAINT_NAME AND a.TABLE_NAME=k.TABLE_NAME
           WHERE k.OWNER=c.OWNER AND k.TABLE_NAME=c.TABLE_NAME AND a.COLUMN_NAME=c.COLUMN_NAME
             AND k.CONSTRAINT_TYPE='P' AND k.STATUS='ENABLED'
       ) THEN 'Y' ELSE 'N' END AS is_pk,
       COUNT(*) OVER (PARTITION BY c.OWNER,c.TABLE_NAME) AS field_count{comment}
FROM SYS.ALL_TAB_COLUMNS c{join}
WHERE c.OWNER='{owner}' AND c.TABLE_NAME IN (
    {objects}
  )
ORDER BY c.TABLE_NAME,c.COLUMN_ID;"""
    elif dialect == "gauss":
        comment = (
            ",\n       coalesce(pg_catalog.col_description(c.oid,a.attnum), '') AS column_note"
            if comments
            else ""
        )
        statement = """SELECT '{task}' AS task_id,
       n.nspname AS db_schema, c.relname AS table_name, a.attname AS column_name,
       pg_catalog.format_type(a.atttypid,a.atttypmod) AS data_type,
       CASE WHEN a.attnotnull THEN 'N' ELSE 'Y' END AS is_nullable,
       CASE WHEN EXISTS (
           SELECT 1 FROM pg_catalog.pg_constraint k
           WHERE k.conrelid=c.oid AND k.contype='p' AND a.attnum=ANY(k.conkey)
       ) THEN 'Y' ELSE 'N' END AS is_pk,
       COUNT(*) OVER (PARTITION BY c.oid) AS field_count{comment}
FROM pg_catalog.pg_namespace n
JOIN pg_catalog.pg_class c ON c.relnamespace=n.oid
JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
WHERE CAST(n.nspname AS text)='{owner}' AND c.relkind IN ('r','p','v','m','f')
  AND a.attnum>0 AND NOT a.attisdropped
  AND CAST(c.relname AS text) IN (
    {objects}
  )
ORDER BY c.relname,a.attnum;"""
    elif dialect == "db2":
        comment = ",\n       c.REMARKS AS column_note" if comments else ""
        statement = """SELECT '{task}' AS task_id,
       c.TABSCHEMA AS db_schema, c.TABNAME AS table_name, c.COLNAME AS column_name,
       c.TYPENAME AS data_type,
       CASE WHEN c.NULLS='Y' THEN 'Y' ELSE 'N' END AS is_nullable,
       CASE WHEN EXISTS (
           SELECT 1 FROM SYSCAT.KEYCOLUSE k
           JOIN SYSCAT.TABCONST t ON t.CONSTNAME=k.CONSTNAME AND t.TABSCHEMA=k.TABSCHEMA
           WHERE k.TABSCHEMA=c.TABSCHEMA AND k.TABNAME=c.TABNAME AND k.COLNAME=c.COLNAME
             AND t.TYPE='P'
       ) THEN 'Y' ELSE 'N' END AS is_pk,
       COUNT(*) OVER (PARTITION BY c.TABSCHEMA,c.TABNAME) AS field_count{comment}
FROM SYSCAT.COLUMNS c
WHERE c.TABSCHEMA='{owner}' AND c.TABNAME IN (
    {objects}
  )
ORDER BY c.TABNAME,c.COLNO;"""
    elif dialect == "dameng":
        comment = ",\n       m.COMMENTS AS column_note" if comments else ""
        spec["join"] = (
            """\nLEFT JOIN ALL_COL_COMMENTS m ON m.OWNER=c.OWNER
     AND m.TABLE_NAME=c.TABLE_NAME AND m.COLUMN_NAME=c.COLUMN_NAME"""
            if comments
            else ""
        )
        statement = """SELECT '{task}' AS task_id,
       c.OWNER AS db_schema, c.TABLE_NAME AS table_name, c.COLUMN_NAME AS column_name,
       c.DATA_TYPE AS data_type,
       c.NULLABLE AS is_nullable,
       CASE WHEN EXISTS (
           SELECT 1 FROM ALL_CONSTRAINTS k
           JOIN ALL_CONS_COLUMNS a ON a.OWNER=k.OWNER
                AND a.CONSTRAINT_NAME=k.CONSTRAINT_NAME AND a.TABLE_NAME=k.TABLE_NAME
           WHERE k.OWNER=c.OWNER AND k.TABLE_NAME=c.TABLE_NAME AND a.COLUMN_NAME=c.COLUMN_NAME
             AND k.CONSTRAINT_TYPE='P'
       ) THEN 'Y' ELSE 'N' END AS is_pk,
       COUNT(*) OVER (PARTITION BY c.OWNER,c.TABLE_NAME) AS field_count{comment}
FROM ALL_TAB_COLUMNS c{join}
WHERE c.OWNER='{owner}' AND c.TABLE_NAME IN (
    {objects}
  )
ORDER BY c.TABLE_NAME,c.COLUMN_ID;"""
    elif dialect == "hive":
        comment = ",\n       c.comment AS column_note" if comments else ""
        statement = """SELECT '{task}' AS task_id,
       c.table_schema AS db_schema, c.table_name AS table_name, c.column_name AS column_name,
       c.data_type AS data_type,
       CASE WHEN c.is_nullable='YES' THEN 'Y' ELSE 'N' END AS is_nullable,
       '' AS is_pk,
       COUNT(*) OVER (PARTITION BY c.table_schema,c.table_name) AS field_count{comment}
FROM information_schema.columns c
WHERE c.table_schema='{owner}' AND c.table_name IN (
    {objects}
  )
ORDER BY c.table_name,c.ordinal_position;"""
    elif dialect == "sqlite":
        if comments:
            raise ValueError("SQLite 采集不支持列注释")
        comment = ""
        statement = """SELECT '{task}' AS task_id,
       'main' AS db_schema, c.name AS table_name, a.name AS column_name,
       a.type AS data_type,
       CASE WHEN a."notnull"=1 THEN 'N' WHEN a.pk>0 THEN '' ELSE 'Y' END AS is_nullable,
       CASE WHEN a.pk>0 THEN 'Y' ELSE 'N' END AS is_pk,
       COUNT(*) OVER (PARTITION BY c.name) AS field_count
FROM main.sqlite_schema c CROSS JOIN pragma_table_xinfo(c.name,'main') a
WHERE c.type IN ('table','view') AND a.hidden<>1 AND c.name IN (
    {objects}
  )
ORDER BY c.name,a.cid;"""
    else:
        raise ValueError("请选择支持的数据库")
    return statement.format(comment=comment, **spec) + "\n"


def headers(comments):
    return list(COLUMNS) if comments else list(COLUMNS)[:-1]

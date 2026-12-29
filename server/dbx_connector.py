"""Project-scoped database readers. Native DBX is optional and always invoked without a shell.

Only deployment-owned configuration can name a connection, executable, view, scope
column or database path. The application never reads the DBX connection store.
"""

from __future__ import annotations

import argparse
import csv
from contextlib import closing
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import threading
import time

from . import dbx_amount, sql_dialect as dialects
from .workbench import checked

MAX_ROWS = 20_000
MAX_BYTES = 24 * 1024 * 1024
PAGE_ROWS = 2000
LAYERS = {
    "source": "源系统",
    "mart": "集市明细",
    "report": "报表指标",
    "wire": "报送明细",
}
UNITS = {"分": "0.01", "元": "1", "千元": "1000", "万元": "10000", "亿元": "100000000"}
DEMO = "practice"
SAFE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,47}")
TYPES = set(dialects.DIALECTS)
_SLOTS = threading.BoundedSemaphore(3)


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


def token(value):
    if not isinstance(value, str) or not SAFE.fullmatch(value):
        raise ValueError(
            "请核对数据源、机构或批次代码，限 48 位字母、数字、下划线、点和短横线"
        )
    return value


def _name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[^\W\d]\w{0,95}", value):
        raise ValueError("视图、列或模式名无效，请为特殊名称建立规范化只读视图")
    return value


def _path(value, directory=False):
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ValueError("数据源部署配置须使用绝对路径")
    path = Path(value).resolve(strict=True)
    if not (path.is_dir() if directory else path.is_file()):
        raise ValueError("数据源部署路径不可用")
    return str(path)


def _link(raw):
    if not isinstance(raw, dict):
        raise ValueError("缺少已授权的数据库连接")
    if raw.get("engine") == "sqlite" and raw.keys() == {"engine", "file"}:
        return dict(engine="sqlite", file=_path(raw["file"]), dialect="sqlite")
    if raw.get("engine") != "dbx" or set(raw) - {
        "engine",
        "binary",
        "state",
        "keyFile",
        "name",
        "pin",
        "dialect",
    }:
        raise ValueError("仅支持受控 SQLite 或 DBX，禁止配置口令与连接串")
    name = checked(raw.get("name"), 100)
    if (
        not re.fullmatch(r"[\w][\w .()-]{0,99}", name)
        or raw.get("dialect") not in TYPES
    ):
        raise ValueError("请核对 DBX 连接名和数据库类型")
    if not re.fullmatch(r"[a-f0-9]{64}", checked(raw.get("pin"), 64)):
        raise ValueError("DBX 连接须固定端点指纹")
    result = dict(
        raw,
        name=name,
        binary=_path(raw.get("binary")),
        state=_path(raw.get("state"), True),
    )
    if "keyFile" in raw:
        result["keyFile"] = _path(raw["keyFile"])
    if os.name == "nt" and Path(result["binary"]).suffix.lower() != ".exe":
        raise ValueError("请指定原生 DBX 可执行文件")
    return result


def _unique(values, limit):
    if not isinstance(values, list) or not 1 <= len(values) <= limit:
        raise ValueError(f"清单需包含 1 至 {limit} 项")
    if any(not isinstance(s, str) for s in values) or len(
        {i.casefold() for i in values}
    ) != len(values):
        raise ValueError("清单有空项、非文本或重复项")
    return values


def _view(raw, links):
    if not isinstance(raw, dict) or set(raw) - {
        "id",
        "label",
        "link",
        "layer",
        "schema",
        "table",
        "columns",
        "scope",
        "dateFormat",
        "unit",
        "fields",
        "titles",
    }:
        raise ValueError("视图注册项格式有误")
    layer = checked(raw.get("layer"), 10)
    link = token(raw.get("link"))
    if link not in links or layer not in LAYERS:
        raise ValueError("视图未绑定连接与业务层")
    columns = [_name(s) for s in _unique(raw.get("columns"), 96)]
    scope = raw.get("scope")
    if (
        not isinstance(scope, dict)
        or set(scope) != {"day", "org", "batch"}
        or not all(i in columns for i in scope.values())
        or len(set(scope.values())) != 3
    ):
        raise ValueError("视图须指定独立的报告日、机构和 ETL 批次列")
    fields = raw.get("fields", {})
    titles = raw.get("titles", {})
    if (
        not isinstance(fields, dict)
        or set(fields) - {"key", "second", "currency", "value", "state", "product"}
        or not all(v in columns and v not in scope.values() for v in fields.values())
        or len(set(fields.values())) != len(fields)
    ):
        raise ValueError("视图角色对应的物理字段无效")
    if not isinstance(titles, dict) or set(titles) - set(columns):
        raise ValueError("字段名称超出可见列")
    unit = checked(raw.get("unit", "元"), 8)
    fmt = checked(raw.get("dateFormat", "YYYY-MM-DD"), 12)
    if fmt not in ("YYYYMMDD", "YYYY-MM-DD") or unit not in UNITS:
        raise ValueError("日期格式或金额单位不支持")
    table = _name(raw.get("table"))
    schema = _name(raw["schema"]) if raw.get("schema") else ""
    if links[link]["dialect"] == "sqlite" and schema not in ("", "main"):
        raise ValueError("SQLite 仅可读取主库")
    if links[link]["dialect"] == "postgres" and not schema:
        raise ValueError("PostgreSQL 视图须指定模式")
    return dict(
        id=token(raw.get("id")),
        label=checked(raw.get("label", table), 60) or table,
        layer=layer,
        link=link,
        table=table,
        schema=schema,
        columns=columns,
        scope=scope,
        fields=fields,
        dateFormat=fmt,
        unit=unit,
        titles={k: checked(v, 48) for k, v in titles.items()},
    )


def _unique_keys(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("连接配置中不能使用重复的键")
        out[k] = v
    return out


def _load(project, config=None):
    config = config if config is not None else os.environ.get("RESOFT_DBX_CONFIG")
    if not config:
        return []
    with open(_path(config), "rb") as src:
        raw = src.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError("配置文件须在 1 MiB 以内")
        data = json.loads(raw, object_pairs_hook=_unique_keys)
    return validate(data, project)


def validate(data, project):
    if (
        not isinstance(data, dict)
        or data.keys() != {"version", "profiles", "links"}
        or type(data["version"]) is not int
        or data["version"] != 1
        or not isinstance(data["links"], dict)
        or not isinstance(data["profiles"], list)
    ):
        raise ValueError("配置版本或内容无效")
    profiles = []
    ids = {DEMO}
    for item in data["profiles"]:
        if not isinstance(item, dict):
            raise ValueError("未指定项目授权")
        if item.get("project") != project:
            continue
        if set(item) - {"project", "id", "label", "vendor", "orgs", "views", "limit"}:
            raise ValueError("项目数据源包含未定义配置")
        key = token(item.get("id"))
        orgs = [token(t) for t in _unique(item.get("orgs"), 256)]
        limit = item.get("limit", MAX_ROWS)
        cap = dialects.row_cap()
        if (
            key.casefold() in ids
            or type(limit) is not int
            or not 1 <= limit <= cap
        ):
            raise ValueError("数据源代码重复或单表上限无效")
        ids.add(key.casefold())
        views = item.get("views")
        if (
            not isinstance(views, list)
            or not 1 <= len(views) <= 32
            or not all(isinstance(v, dict) for v in views)
        ):
            raise ValueError("请配置 1 至 32 个视图")
        links = {
            k: _link(data["links"].get(k))
            for k in {token(i.get("link")) for i in views}
        }
        views = [_view(v, links) for v in views]
        _unique([v["id"] for v in views], 32)
        profiles.append(
            dict(
                id=key,
                project=project,
                label=checked(item.get("label"), 60) or key,
                vendor=checked(item.get("vendor", "通用"), 40),
                demo=False,
                orgs=orgs,
                limit=limit,
                views=views,
                links=links,
            )
        )
    return profiles


def profiles(project):
    from . import mart_fixture

    try:
        live = _load(project)
    except (OSError, TypeError, ValueError, RecursionError, RuntimeError):
        return [
            mart_fixture.profile(project)
        ], "连接配置不可用，请管理员在服务端检查项目授权、路径与视图清单"
    return live + [mart_fixture.profile(project)], ""


def resolve(project, key):
    items, error = profiles(project)
    for src in items:
        if src["id"] == key:
            return src
    raise ValueError(error or "本项目未获该数据源授权或授权已撤销")


def public(profile):
    return {
        k: v for k, v in profile.items() if k not in ("links", "project", "views")
    } | dict(
        views=[
            {k: v for k, v in view.items() if k != "link"}
            | dict(
                engine=profile["links"][view["link"]]["engine"],
                dialect=profile["links"][view["link"]]["dialect"],
            )
            for view in profile["views"]
        ],
        stamp=digest(profile),
    )


def fallback_source(profile):
    """演练库或只读快照都还不是现场 dbx 只读连接。"""
    if profile.get("demo"):
        return True
    views = profile.get("views") or []
    if not views:
        return True
    links = profile.get("links")
    if links:
        return any(links[view["link"]]["engine"] != "dbx" for view in views)
    return any(view.get("engine") != "dbx" for view in views)


def query_notice(project, profiles):
    """客户项目在未接通真实只读连接时，问数页固定提示当前来源。"""
    if project == "huadong":
        return ""
    if any(not fallback_source(profile) for profile in profiles):
        return ""
    return "当前为演练或快照"


def find(profile, key, layer=None):
    for view in profile["views"]:
        if view["id"] == key and (not layer or view["layer"] == layer):
            return view
    raise ValueError("该业务层的视图不存在或未授权")


def scope(profile, raw):
    if not isinstance(raw, dict) or set(raw) != {"day", "orgs", "batch"}:
        raise ValueError("请明确报告日、机构与 ETL 批次")
    day = checked(raw.get("day"), 10)
    try:
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError
    except ValueError:
        raise ValueError("报告日请使用 YYYY-MM-DD") from None
    orgs = _unique(raw["orgs"], 40)
    if not set(orgs) <= set(profile["orgs"]):
        raise ValueError("机构超出该数据源的授权范围")
    return dict(day=day, orgs=sorted(orgs), batch=token(raw.get("batch")))


def _call(link, args, statement=None):
    env = {
        k: os.environ[k]
        for k in ("SystemRoot", "WINDIR", "LANG", "TEMP", "TMP", "TMPDIR")
        if k in os.environ
    }
    env["DBX_DATA_DIR"] = link["state"]
    if link.get("keyFile"):
        env["DBX_SECRET_KEY_FILE"] = link["keyFile"]
    try:
        with tempfile.TemporaryDirectory(prefix="rp-dbx-") as folder:
            # Do not inherit DBX_CONNECTION, write opt-ins, shell path, proxies or desktop state.
            env.update(
                HOME=folder, USERPROFILE=folder, APPDATA=folder, LOCALAPPDATA=folder
            )
            cmd = [link["binary"], *args, "--json"]
            if statement is not None:
                path = Path(folder) / "scope.sql"
                path.touch(mode=0o600)
                path.write_text(statement, encoding="utf-8")
                cmd += ["--file", str(path)]
            with subprocess.Popen(
                cmd,
                cwd=folder,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                # DBX emits JSON diagnostics on stderr. Bound them together and never echo vendor text.
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            ) as proc:
                timeout = threading.Timer(16, proc.kill)
                timeout.daemon = True
                timeout.start()
                try:
                    cap_bytes = dialects.byte_cap()
                    raw = proc.stdout.read(cap_bytes + 1)
                    if len(raw) > cap_bytes:
                        proc.kill()
                        raise ValueError("DBX 输出超过配置的字节上限，请缩小范围或改用分页导出")
                    if proc.wait():
                        if b"DATA_MIGRATION_REQUIRED" in raw:
                            raise ValueError(
                                "请管理员在相同数据目录用 DBX 桌面或 Web 完成密钥存储升级，再核验连接"
                            )
                        if b"CONNECTION_STORE_ERROR" in raw:
                            raise ValueError(
                                "DBX 连接存储不可用，请管理员核实数据目录、密钥与服务账号授权"
                            )
                        if b"SQL_BLOCKED" in raw:
                            raise ValueError(
                                "DBX 策略未允许此读取，请管理员核实视图与授权范围"
                            )
                        raise ValueError(
                            "DBX 调用失败或超时，请检查只读授权、字段、驱动和连接状态"
                        )
                finally:
                    timeout.cancel()
            result = json.loads(raw)
            if (
                not isinstance(result, dict)
                or result.get("error")
                or result.get("truncated")
            ):
                raise ValueError("DBX 返回不完整，已停止分析")
            return result
    except (
        OSError,
        RecursionError,
        json.JSONDecodeError,
        UnicodeError,
        subprocess.SubprocessError,
    ):
        raise ValueError(
            "未安装或无法调用 dbx 原生 CLI。没有 dbx 时请改用合成演练库或只读 SQLite 快照，并在服务端核对授权"
        ) from None


def endpoints(link):
    result = _call(link, ["connections", "list"]).get("connections")
    if not isinstance(result, list):
        raise ValueError("DBX 连接列表不可用")
    items = []
    for row in result:
        if not isinstance(row, dict) or not all(
            k in row for k in ("name", "type", "host", "port")
        ):
            raise ValueError("DBX 未返回完整的连接标识")
        name, dialect, host, port = (row[k] for k in ("name", "type", "host", "port"))
        database = row.get("database")
        if (
            not all(isinstance(v, str) for v in (name, dialect, host))
            or type(port) is not int
            or not 0 <= port <= 65535
            or database is not None
            and not isinstance(database, str)
        ):
            raise ValueError("DBX 返回的连接标识无效")
        # Native dbx omits an unset database. SQLite uses the absolute file
        # in host. Never infer a network database, skip a duplicate name or
        # give an incomplete connection a usable pin.
        unavailable = ""
        if dialect not in TYPES:
            unavailable = (
                "暂不支持此类连接。当前可登记 "
                + "、".join(dialects.DIALECTS[name] for name in dialects.DIALECTS)
            )
        elif dialect == "sqlite":
            if not Path(host).is_absolute() or "\x00" in host:
                unavailable = "SQLite 连接须在 dbx 中指定数据库文件的绝对路径"
        elif not (host.strip() and port and database and database.strip()):
            unavailable = "请在 dbx 中明确主机、端口和数据库名"
        item = dict(name=name, dialect=dialect, pin="")
        if unavailable:
            item["reason"] = unavailable
        else:
            item["pin"] = digest([name, dialect, host, port, database])
        items.append(item)
    return items


def _pin(link):
    matches = [
        item
        for item in endpoints(link)
        if isinstance(item["name"], str)
        and item["name"].casefold() == link["name"].casefold()
    ]
    if len(matches) != 1 or any(
        matches[0][k] != link[k] for k in ("name", "dialect", "pin")
    ):
        raise ValueError("DBX 连接缺失、同名或端点已变更，请管理员重新核验授权")


def _sqlite(link):
    if link["engine"] == "fixture":
        from . import mart_fixture

        con = mart_fixture.database()
    else:
        con = sqlite3.connect(
            Path(link["file"]).as_uri() + "?mode=ro", uri=True, timeout=4
        )
    con.execute("PRAGMA query_only=ON")
    con.execute("PRAGMA trusted_schema=OFF")
    end = time.monotonic() + 14
    con.set_progress_handler(lambda: int(time.monotonic() > end), 5000)
    return con


def _catalog(link, view):
    if link["engine"] == "dbx":
        args = ["schema", "describe", link["name"], view["table"]]
        if view["schema"]:
            args.extend(["--schema", view["schema"]])
        data = _call(link, args)
        if (
            data.get("connection") != link["name"]
            or data.get("table") != view["table"]
            or (view["schema"] and view["schema"] != data.get("schema"))
            or not isinstance(data.get("columns"), list)
        ):
            raise ValueError("DBX 表结构与授权视图不一致")
        cols = [
            (c.get("name"), c.get("data_type"), c.get("is_nullable"))
            for c in data["columns"]
            if isinstance(c, dict)
        ]
    else:
        with closing(_sqlite(link)) as con:
            cols = [
                (r[1], r[2], not bool(r[3]))
                for r in con.execute(
                    "SELECT * FROM pragma_table_info(?)", (view["table"],)
                )
            ]
    found = {
        name: (str(dtype or "未知")[:80], nullable is not False)
        for name, dtype, nullable in cols
        if isinstance(name, str)
    }
    if not set(view["columns"]) <= set(found):
        raise ValueError("授权视图或列已变更，请核实 " + view["label"])
    return [
        dict(name=c, type=found[c][0], nullable=found[c][1]) for c in view["columns"]
    ]


def _guard(fn, *args):
    if not _SLOTS.acquire(timeout=3):
        raise ValueError("数据源读取繁忙，请稍后重试")
    try:
        return fn(*args)
    except (OSError, sqlite3.Error, UnicodeError):
        raise ValueError("只读视图不可用或超时，请核实授权、列类型和批次范围") from None
    finally:
        _SLOTS.release()


def inspect(profile, views):
    def check():
        checked_links = set()
        result = {}
        for v in views:
            link = profile["links"][v["link"]]
            if link["engine"] == "dbx" and v["link"] not in checked_links:
                _pin(link)
                checked_links.add(v["link"])
            result[v["id"]] = _catalog(link, v)
        return result

    return _guard(check)


def day_code(view, day):
    return day.replace("-", "") if view["dateFormat"] == "YYYYMMDD" else day


def select(
    profile,
    view,
    bounds,
    columns,
    *,
    counts=False,
    blank="",
    exact=(),
    money="",
    audit=False,
    exception=None,
    fetch=None,
    offset=0,
):
    """SELECT only. All identifiers and scope literals come from validated scalar alphabets."""
    view = find(profile, view["id"])
    bounds = scope(profile, bounds)
    if not set(_unique(columns, 96)) <= set(view["columns"]):
        raise ValueError("选择的字段未授权")
    dialect = profile["links"][view["link"]]["dialect"]
    dialects.require(dialect)
    cast = dialects.text_cast(dialect)

    def q(s):
        return dialects.quote_ident(dialect, _name(s))

    relation = ".".join(q(n) for n in (view["schema"], view["table"]) if n)
    fields = [f"CAST({q(c)} AS {cast}) AS rp_{i}" for i, c in enumerate(columns)]
    text_type, collation = dialects.text_cast(dialect), dialects.collation(dialect)
    # Only fixed token comparisons, using the same exact text equality as in
    # the sandbox. SQL is restricted to fixed templates, including the
    # optional exact amount accumulator. Numeric filters remain local.
    extra = ""
    for column, literal in exact:
        if column not in columns or column in (
            view["scope"]["day"],
            view["scope"]["batch"],
        ):
            raise ValueError("库内筛选列不在本次授权投影内")
        collate = f" COLLATE {collation}" if collation else ""
        extra += f"\n  AND CAST({q(column)} AS {text_type}){collate} = '{token(literal)}'"
    sc = view["scope"]
    orgs = ", ".join("'" + token(v) + "'" for v in bounds["orgs"])
    scoped_from = (
        f"FROM {relation}"
        + f"\nWHERE {q(sc['day'])} = '{day_code(view, bounds['day'])}'"
        + f"\n  AND {q(sc['org'])} IN ({orgs})"
        + f"\n  AND {q(sc['batch'])} = '{token(bounds['batch'])}'"
        + extra
    )
    if exception is not None:
        if (
            not isinstance(exception, dict)
            or exception.get("field") not in columns
            or exception.get("check") not in ("blank", "format", "present")
            or counts
            or money
            or blank
            or not set(sc.values()) <= set(columns)
        ):
            raise ValueError("请核对异常行的筛选范围")
        # A database collation may otherwise count a differently cased code
        # in the window even though that row is not ultimately returned.
        for role, restriction in (
            ("day", f"= '{day_code(view, bounds['day'])}'"),
            ("batch", f"= '{token(bounds['batch'])}'"),
            ("org", f"IN ({orgs})"),
        ):
            collate = f" COLLATE {collation}" if collation else ""
            scoped_from += f"\n  AND CAST({q(sc[role])} AS {text_type}){collate} {restriction}"
        return dbx_amount.exceptions(
            dialect,
            fields,
            q(exception["field"]),
            scoped_from,
            profile["limit"],
            exception["check"],
        )
    if audit and not money:
        raise ValueError("金额格式检查列未指定")
    if money and (
        money not in view["columns"] or not counts or blank or money in columns
    ):
        raise ValueError("请核对汇总金额列与分组列")
    aggregate = ""
    if counts:
        if not set(view["scope"].values()) <= set(columns):
            raise ValueError("库内汇总必须保留批次、日期和机构用于范围核验")
        # Include the scope columns even if the user did not group by them. Preserve
        # text identity (including code case) across the three supported dialects.
        collate = f" COLLATE {collation}" if collation else ""
        fields = [
            f"CAST({q(c)} AS {text_type}){collate} AS rp_{i}"
            for i, c in enumerate(columns)
        ]
        if money:
            return dbx_amount.select(
                dialect, fields, q(money), scoped_from, profile["limit"], audit=audit
            )
        aggregate = "\nGROUP BY " + ", ".join(str(i + 1) for i in range(len(columns)))
        fields.append(f"CAST(COUNT(*) AS {cast}) AS rp_{len(fields)}")
        if blank:
            if blank not in view["columns"]:
                raise ValueError("空值检查列未授权")
            val = f"CAST({q(blank)} AS {cast})"
            present = dbx_amount.present(val, dialect)
            fields.append(
                f"CAST(SUM(CASE WHEN {present} THEN 0 ELSE 1 END) AS {cast}) AS rp_{len(fields)}"
            )
        fields.append(f"CAST(SUM(COUNT(*)) OVER () AS {cast}) AS rp_{len(fields)}")
    fields.append(f"CAST(COUNT(*) OVER () AS {cast}) AS rp_total")
    body = (
        "SELECT "
        + ",\n       ".join(fields)
        + "\n"
        + scoped_from
        + aggregate
        + "\nORDER BY "
        + ", ".join(str(i + 1) for i in range(len(columns)))
    )
    rows = profile["limit"] + 1 if fetch is None else fetch
    return dialects.paginate(dialect, body, rows, offset)


def _read(profile, view, bounds, columns, sql, exact=(), sink=None):
    link = profile["links"][view["link"]]
    limit = profile["limit"]
    names = [f"rp_{i}" for i in range(len(columns))] + ["rp_total"]
    result = []
    size = 0
    expected = 0
    seen = 0

    def collect(row):
        nonlocal size, expected, seen
        values = list(row)
        count = values.pop()
        if (
            not isinstance(count, str)
            or not re.fullmatch("[0-9]{1,18}", count)
            or len(values) != len(columns)
        ):
            raise ValueError("未收到同一查询的行数校验，请核实数据库版本")
        if int(count) > limit or seen >= limit:
            raise ValueError(
                f"{view['label']} 超过 {limit} 行，已停止，不能将局部结果作为全量结论"
            )
        if expected and expected != int(count):
            raise ValueError("批次行数发生变化，请重新取数")
        expected = int(count)
        if not all(
            v is None or isinstance(v, str) and len(v) <= 2048 and "\0" not in v
            for v in values
        ):
            raise ValueError("列内容超过 2048 字、含控制符或无法按文本无损读取")
        size += sum(len((v or "").encode()) + 8 for v in values)
        if size > dialects.byte_cap():
            raise ValueError("视图超过配置的字节上限，请缩小范围或改用分页导出")
        obj = dict(zip(columns, values, strict=True))
        sc = view["scope"]
        if (
            obj[sc["day"]] != day_code(view, bounds["day"])
            or obj[sc["batch"]] != bounds["batch"]
            or obj[sc["org"]] not in bounds["orgs"]
        ):
            raise ValueError(
                "返回记录不在所选报告日、机构与批次范围内，请核实列类型和大小写"
            )
        if any(obj.get(k) != v for k, v in exact):
            raise ValueError("返回记录与预览的精确筛选条件不一致，未展示结果")
        seen += 1
        if sink is None:
            result.append(obj)
        else:
            sink(obj)

    page = dialects.batch_size(limit + 1, PAGE_ROWS)
    offset = 0
    if link["engine"] == "dbx":
        _pin(link)
        while True:
            statement = _page_sql(sql, link["dialect"], page, offset)
            data = _call(
                link,
                ["query", link["name"], "--timeout", "12s", "--limit", str(page)],
                statement,
            )
            rows = data.get("rows")
            if (
                data.get("connection") != link["name"]
                or data.get("columns") != names
                or not isinstance(rows, list)
                or type(data.get("row_count")) is not int
                or data.get("row_count") != len(rows)
            ):
                raise ValueError("DBX 结果结构或笔数异常，请核实 CLI 版本")
            for row in rows:
                if not isinstance(row, dict) or row.keys() != set(names):
                    raise ValueError("DBX 返回列不完整")
                collect(row[n] for n in names)
            if len(rows) < page:
                break
            offset += len(rows)
        _pin(link)
    else:
        with closing(_sqlite(link)) as con:
            while True:
                statement = _page_sql(sql, "sqlite", page, offset)
                fetched = list(con.execute(statement))
                for row in fetched:
                    collect(row)
                if len(fetched) < page:
                    break
                offset += len(fetched)
    if expected != seen:
        raise ValueError("查询结果被截断，未进行分析")
    return result


def _page_sql(sql, dialect, page, offset):
    text = sql.rstrip()
    # 去掉首屏分页后再按偏移重写，保证流式导出与预览使用同一过滤条件。
    for marker in (
        "\nLIMIT ",
        "\nFETCH FIRST ",
        "\nFETCH NEXT ",
        "\nOFFSET ",
    ):
        cut = text.rfind(marker)
        if cut != -1:
            text = text[:cut]
            break
    return dialects.paginate(dialect, text, page, offset)


def export_csv(profile, view, bounds, dest, columns=None, *, exact=()):
    """按页写出明细，避免把超过默认预览上限的结果一次性堆进内存。"""
    view = find(profile, view["id"])
    if columns is None:
        columns = view["columns"]
    columns = list(dict.fromkeys([*view["scope"].values(), *columns]))
    sql = select(profile, view, bounds, columns, exact=exact)
    written = 0
    dest = Path(dest)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".export-", suffix=".csv")
    tmp_path = Path(tmp)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=columns)
            writer.writeheader()

            def sink(row):
                nonlocal written
                writer.writerow(row)
                written += 1

            _guard(_read, profile, view, bounds, columns, sql, exact, sink)
        tmp_path.replace(dest)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return written


def require_driver(dialect):
    return dialects.require_driver(dialect)


def read(profile, view, bounds, columns=None, *, exact=()):
    view = find(profile, view["id"])
    if columns is None:
        columns = view["columns"]
    columns = list(dict.fromkeys([*view["scope"].values(), *columns]))
    sql = select(profile, view, bounds, columns, exact=exact)
    return _guard(_read, profile, view, bounds, columns, sql, exact)


def check_registration(path, project):
    profiles = _load(project, path)
    if not profiles:
        raise ValueError("没有找到指定项目的数据源授权")
    report = []
    for p in profiles:
        schemas = inspect(p, p["views"])
        report.append(
            dict(
                profile=p["id"],
                views={k: len(cols) for k, cols in schemas.items()},
                organizations=len(p["orgs"]),
                limit=p["limit"],
                stamp=digest(p),
                schemaDigest=digest(schemas),
            )
        )
    return report


def exceptions(profile, view, bounds, columns, exception, *, exact=()):
    view = find(profile, view["id"])
    sql = select(profile, view, bounds, columns, exact=exact, exception=exception)
    return _guard(_read, profile, view, bounds, columns + ["#population"], sql, exact)


def counts(
    profile, view, bounds, columns, blank="", *, exact=(), money="", audit=False
):
    view = find(profile, view["id"])
    sql = select(
        profile,
        view,
        bounds,
        columns,
        counts=True,
        blank=blank,
        exact=exact,
        money=money,
        audit=audit,
    )
    dialect = profile["links"][view["link"]]["dialect"]
    stats = ["#rows"] + (["#empty"] if blank or audit else [])
    extras = dbx_amount.measures(dialect) if money and not audit else []
    keys = columns + stats + extras + ["#scope"]
    data = _guard(_read, profile, view, bounds, keys, sql, exact)
    scope_count = 0
    for row in data:
        for key in [*stats, "#scope"]:
            value = row[key]
            if (
                not isinstance(value, str)
                or not re.fullmatch("[0-9]{1,16}", value)
                or int(value) > 9007199254740991
            ):
                raise ValueError("无法无损读取库内统计笔数")
            row[key] = int(value)
        if not row["#rows"] or row.get("#empty", 0) > row["#rows"]:
            raise ValueError("库内分组统计异常")
        if money and not audit:
            row["#amount"] = dbx_amount.read(row, dialect)
        scope_count += row["#rows"]
    if any(r["#scope"] != scope_count for r in data):
        raise ValueError("分组笔数合计与全量笔数不一致，已停止分析")
    return data


def _native(binary, state, keyfile):
    link = dict(binary=_path(binary), state=_path(state, True))
    if os.name == "nt" and Path(link["binary"]).suffix.lower() != ".exe":
        raise ValueError("请指定原生 DBX 可执行文件")
    if keyfile:
        link["keyFile"] = _path(keyfile)
    return link


def command(args):
    states = getattr(args, "link_state", None) or []
    keys = getattr(args, "link_key_file", None) or []
    if (states or keys) and not args.prepare:
        raise ValueError("独立连接目录只适用于 --prepare")

    if args.check:
        if (
            not args.project
            or args.binary
            or args.state
            or args.key_file
            or args.link
            or args.output
        ):
            raise ValueError(
                "校验模式只接受 --check 配置绝对路径 和 --project 项目编号"
            )
        return check_registration(args.check, args.project)
    link = _native(args.binary, args.state, args.key_file)
    if not args.prepare:
        if args.project or args.link or args.output:
            raise ValueError("从 Excel 创建配置时请添加 --prepare")
        return endpoints(link)
    if not args.output or not args.project or not args.link:
        raise ValueError("创建配置须指定 --project、--link 和 --output")
    from . import dbx_registration

    with open(args.prepare, "rb") as src:
        config = dbx_registration.assemble(
            src.read(4 * 1024 * 1024 + 1),
            args.project,
            args.link,
            link,
            states=states,
            keys=keys,
        )
    raw = json.dumps(config, ensure_ascii=False, indent=2).encode()
    if len(raw) > 1024 * 1024:
        raise ValueError("授权清单超出 1 MiB，请精简视图和列")
    # Write a separate review copy, never overwrite a live configuration.
    with open(
        args.output, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)
    ) as dest:
        dest.write(raw)
    return dict(
        profile=config["profiles"][0]["id"],
        views=len(config["profiles"][0]["views"]),
        pins={k: r["pin"] for k, r in config["links"].items()},
        state="待管理员核对，请在启用前运行 --check",
    )


def main():
    parser = argparse.ArgumentParser(
        description="列出 DBX 连接指纹，或从接入清单生成和校验项目配置。不会读取业务明细。"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare", metavar="XLSX", help="项目 Excel 接入清单")
    mode.add_argument(
        "--check", metavar="JSON", help="核验配置和授权视图结构，需配置绝对路径"
    )
    parser.add_argument("--binary", help="原生 DBX CLI 绝对路径")
    parser.add_argument("--state", help="独立 DBX 数据目录绝对路径")
    parser.add_argument("--key-file", help="DBX 密钥文件绝对路径（可选）")
    parser.add_argument("--project", help="请与项目及接入清单编号核对")
    parser.add_argument(
        "--link", action="append", help="连接代号=DBX只读连接名，多次使用可绑定多个库"
    )
    parser.add_argument(
        "--link-state",
        action="append",
        metavar="ALIAS=DIR",
        help="连接代号=独立数据目录绝对路径，不继承默认目录的密钥文件",
    )
    parser.add_argument(
        "--link-key-file",
        action="append",
        metavar="ALIAS=FILE",
        help="连接代号=独立数据目录的密钥文件绝对路径，须与 --link-state 配套",
    )
    parser.add_argument("--output", help="新配置文件，不覆盖已有文件")
    try:
        print(json.dumps(command(parser.parse_args()), ensure_ascii=False, indent=2))
    except FileExistsError:
        parser.error("配置副本已存在，请另选输出文件")
    except (OSError, TypeError, RuntimeError):
        parser.error("无法打开本地配置或工具，请检查路径与权限")
    except ValueError as exc:
        parser.error(str(exc)[:260])


if __name__ == "__main__":
    main()

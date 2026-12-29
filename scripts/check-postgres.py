"""Native regression using a new, private Unix socket cluster. Never targets existing connection settings."""

import argparse
import csv
import hashlib
import io
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile
from contextlib import contextmanager
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from server import test_defaults  # noqa: E402
from server import collection_sql, etl_design, etl_pg_package, extracts, test_composite, test_extracts  # noqa: E402


def postgres_major_version(command):
    try:
        text = subprocess.check_output([command, "--version"], text=True, stderr=subprocess.STDOUT)
    except (OSError, subprocess.CalledProcessError):
        return 0
    match = re.search(r"PostgreSQL\)?\s+(\d+)", text)
    return int(match.group(1)) if match else 0


def postgres_tools_ready():
    names = ("initdb", "psql", "pg_ctl")
    paths = [shutil.which(name) for name in names]
    return all(paths) and all(postgres_major_version(path) >= 16 for path in paths)


def locate_postgres_tools():
    """把常见安装目录中的 PostgreSQL 16+ 工具补进 PATH。找不到时保持原提示。"""
    names = ("initdb", "psql", "pg_ctl")
    if postgres_tools_ready():
        return
    candidates = []
    lib = Path("/usr/lib/postgresql")
    if lib.is_dir():
        versions = sorted(
            (path for path in lib.iterdir() if path.is_dir() and path.name.isdigit()),
            key=lambda path: int(path.name),
            reverse=True,
        )
        candidates.extend(path / "bin" for path in versions if int(path.name) >= 16)
    candidates.extend(
        Path(folder)
        for folder in (
            "/usr/local/pgsql/bin",
            "/opt/homebrew/opt/postgresql@16/bin",
            "/usr/local/opt/postgresql@16/bin",
            "/opt/homebrew/opt/postgresql@17/bin",
            "/usr/local/opt/postgresql@17/bin",
        )
    )
    for folder in candidates:
        tools = [folder / name for name in names]
        if all(path.is_file() and os.access(path, os.X_OK) for path in tools) and all(
            postgres_major_version(path) >= 16 for path in tools
        ):
            os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")
            return


@contextmanager
def cluster(temp):
    if os.name != "posix":
        raise RuntimeError("此隔离验证脚本需要 Unix 本地套接字")
    names = ["initdb", "psql", "pg_ctl"]
    locate_postgres_tools()
    if any(not shutil.which(binary) for binary in names):
        raise RuntimeError("请将 PostgreSQL 16+ 的 initdb、psql 和 pg_ctl 放在 PATH 中")
    if not postgres_tools_ready():
        raise RuntimeError("请将 PostgreSQL 16+ 的 initdb、psql 和 pg_ctl 放在 PATH 中")
    data = temp / "pg"
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PG")}
    env.update(
        PGUSER="rp_runner", PGDATABASE="postgres", PGHOST=str(temp), PGPORT="60539", PGCLIENTENCODING="UTF8"
    )

    def call(*args):
        subprocess.run(args, check=True, env=env, cwd=temp, stdout=subprocess.DEVNULL)

    call(
        "initdb",
        "-D",
        data,
        "--no-sync",
        "--locale=C",
        "--encoding=UTF8",
        "-U",
        "rp_owner",
        "--auth-local=trust",
        "--auth-host=reject",
    )
    with (data / "postgresql.conf").open("a") as file:
        file.write(
            f"\nlisten_addresses=''\nport=60539\nunix_socket_directories='{temp}'\nunix_socket_permissions=0700\n"
        )
    call("pg_ctl", "-D", data, "-l", temp / "server.log", "-w", "start")
    try:

        def admin(sql):
            call("psql", "-X", "-w", "-At", "-v", "ON_ERROR_STOP=1", "-U", "rp_owner", "-c", sql)

        admin(
            "CREATE ROLE rp_runner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE; GRANT CONNECT,TEMPORARY ON DATABASE postgres TO rp_runner;CREATE SCHEMA approved;GRANT USAGE ON SCHEMA approved TO rp_runner;"
        )
        yield env, admin
    finally:
        call("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


def program(folder, scene, where="", raw=None):
    raw = raw or test_extracts.example()
    if where:
        raw["sheets"][2]["rows"][3][3] = where
    book = etl_design.Workbook(raw, 1, "2026-11-30")
    request = dict(scene=scene, confirmed=True)
    review = etl_pg_package.handle(book, "synthetic", request, "pgPreview")
    request.update(program=review["program"])
    with etl_pg_package.handle(book, "synthetic", request, "pgPackage").stream as s, zipfile.ZipFile(s) as z:
        z.extractall(folder)
    return json.loads((folder / "program.json").read_text())


def csv_bytes(rows):
    buf = io.StringIO(newline="")
    csv.writer(buf, quoting=csv.QUOTE_ALL).writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def main(temp, env, admin, size, assembly, volume):
    def job(folder, code, expected=0, views=False, options=()):
        out = temp / code
        origin = ["--source-schema", "approved"] if views else ["--source-dir", "."]
        started = perf_counter()
        r = subprocess.run(
            [sys.executable, "run.py", *origin, "--out", out, *options],
            cwd=folder,
            env=env,
            capture_output=True,
            text=True,
            timeout=320,
        )
        if r.returncode != expected:
            raise AssertionError((code, expected, r.returncode, r.stdout, r.stderr))
        print(code, r.stdout.strip() or r.stderr.strip(), f"{perf_counter() - started:.2f}s", flush=True)
        assert not list(temp.glob(".rp-job-*"))
        if expected == 1:
            assert not out.exists()
            return
        report = json.loads((out / "receipt.json").read_text())
        assert report["sourceMode"] == ("views" if views else "files")
        files = {"issues.csv", "triage.csv"} if expected else {"output.csv"}
        if not expected and report.get("coverage"):
            files.add("contributions.zip")
        assert set(report["hashes"]) == files
        for name, digest in report["hashes"].items():
            assert hashlib.sha256((out / name).read_bytes()).hexdigest() == digest
        if expected:
            assert not (out / "output.csv").exists()
            with (out / "issues.csv").open(encoding="utf-8-sig") as stream:
                issues = list(csv.reader(stream))[1:]
                pg = sorted(r[1:] for r in issues if r[0] == "PostgreSQL")
                local = sorted(r[1:] for r in issues if r[0] == "SQLite")
                assert pg == local, (code, pg[:3], local[:3])
                assert report["referenceIssues"] == report["postgresIssues"] == len(pg) > 0
                return pg
        assert report["verified"] > 0 and report["referenceIssues"] == report["postgresIssues"] == 0
        return report

    def rows(name):
        with (temp / name / "output.csv").open(encoding="utf-8-sig", newline="") as stream:
            return list(csv.reader(stream))[1:]

    from check_compose_postgres import exercise

    exercise(temp, admin, program, job, rows, volume)
    if assembly:
        return

    ledger = temp / "ledger"
    config = program(ledger, "S03")
    file = ledger / "source_1.csv"
    for bad in [False, True]:
        file.write_bytes(extracts._sample(bad)[0])
        outcome = job(ledger, "bad" if bad else "clean", 2 if bad else 0)
        if not bad:
            assert outcome["verified"] == 12
        else:
            assert len(outcome) == 3
    fields = config["inputs"][0]["fields"]
    file.write_bytes(
        csv_bytes(
            [
                fields,
                ["", "01", "B", "cny", "10", "20241131"],
                ["　", "01", "B", "CNY", "-999999999999999999", "20241130"],
                ["03", "01", "B", "TOOLONG", "123.45", "20240228"],
                ["04", "01", "B", "CNY", "0000000000000000000", "20240229"],
                ["0" * 33, "01", "B", "CNY", "1", "20240230"],
                ["06", "01", "B", "CNY", "0", "00000000"],
            ]
        )
    )
    checks = job(ledger, "types", 2)
    assert (
        len(checks) == 11
        and sum(r[-1] == "主键缺失" for r in checks) == 4
        and sum(r[-1] == "源日期无效" for r in checks) == 3
    )
    report = json.loads((temp / "types/receipt.json").read_text())
    assert report["findings"] == dict(checkItems=11, engineDifferences=0, relatedKeys=3, sourcePositions=6)
    with (temp / "types/triage.csv").open(encoding="utf-8-sig") as source:
        lines = list(csv.reader(source))
        assert len(lines) == 12 and sum("主键字段转换" in r[-1] for r in lines) == 3

    filt = temp / "filter"
    selected = program(
        filt, "S03", r"biz_date=:day8 AND report_day=:date AND flag IN ('can''t','A\B') AND gone IS NULL"
    )
    h = selected["inputs"][0]["fields"]
    data = [
        h,
        [" 0012 ", "001", "a01", "cny", "-123456789012345678", "20240229", "2024-02-29", "can't", ""],
        ["0034", "002", "z90", "usd", "-1", "20240229", "2024-02-29", r"A\B", ""],
        ["0056", "003", "z90", "usd", "ZZ", "20231231", "2023-12-31", "can't", ""],
    ]
    (filt / "source_1.csv").write_bytes(csv_bytes(data))
    assert job(filt, "dated", options=("--date", "2024-02-29"))["excluded"] == 1
    assert rows("dated") == [
        ["0012", "001", "A01", "CNY", "-1234567890123456.78", "2024-02-29"],
        ["0034", "002", "Z90", "USD", "-0.01", "2024-02-29"],
    ]
    job(filt, "empty", 2)
    job(filt, "invalid-day", 1, options=("--date", "2024-02-31"))

    joins = temp / "joins"
    cfg = program(joins, "S01")
    head, related = [s["fields"] for s in cfg["inputs"]]
    special = " A\t名'称\n\\.\r\n" + r"\N" + "  "
    a = ["ID1", special, "A", "I01", "BR01", "20000821", "", "-223", "cny", "A", "Beijing", "A"]
    b = ["ID2", "姓名", "B", "I02", "BR02", "20000822", "00001", "0", "CNY", "A", " ", r"\N"]
    (joins / "source_1.csv").write_bytes(csv_bytes([head, a, b]))
    (joins / "source_2.csv").write_bytes(csv_bytes([related, ["0123", "ID1"], ["999", "ID2"]]))
    job(joins, "fallback", options=("--date", "2025-01-31"))
    left, right = rows("fallback")
    assert (left[1], left[2], left[7], left[8], left[-1]) == (
        special.strip(" "),
        "01",
        "0123",
        "-2.23",
        "20250131",
    )
    assert right[7] == "00001" and right[-2] == r"\N"
    (joins / "source_2.csv").write_bytes(csv_bytes([related, ["111", "ID1"], ["222", "ID1"], ["333", ""]]))
    assert len(job(joins, "join-block", 2)) == 3
    a[2] = "E"
    (joins / "source_1.csv").write_bytes(csv_bytes([head, a]))
    (joins / "source_2.csv").write_bytes(csv_bytes([related, ["111", "ID1"]]))
    job(joins, "no-code", 2)

    fallback = temp / "defaults"
    program(fallback, "S03", raw=test_defaults.with_defaults())
    path = fallback / "source_1.csv"
    path.write_bytes(
        csv_bytes([fields, ["001", "", "ab", "", "", ""], ["002", "02", "cd", "cny", "000", "20261130"]])
    )
    assert job(fallback, "use-defaults")["verified"] == 2
    assert rows("use-defaults") == [
        ["001", "UNK", "AB", "USD", "4.50", "2026-11-29"],
        ["002", "02", "CD", "CNY", "0.00", "2026-11-30"],
    ]
    path.write_bytes(csv_bytes([fields, ["003", " ", "yz", "xxx", "xyz", "20260230"]]))
    assert len(job(fallback, "defaults-block", 2)) == 3
    pairs = temp / "pairs"
    two = program(pairs, "S01", raw=test_composite.composite())
    h1, h2 = [s["fields"] for s in two["inputs"]]
    assert h2 == ["REG_ADDR", "MOBILE", "site", "person"], h2

    def primary(org, code, phone=""):
        values = dict(zip(head, b, strict=True)) | dict(ORG_ID=org, CUST_ID=code, PHONE=phone)
        return [values[c] for c in h1]

    (pairs / "source_1.csv").write_bytes(
        csv_bytes([h1, primary("01", "1"), primary("1", "1"), primary("A", "1", "first"), primary("02", "1")])
    )
    lookups = [h2, [" X ", "111", "1", "1"], [" Y ", "222", "01", "1"], [" Z ", "333", "A", "1"]]
    (pairs / "source_2.csv").write_bytes(csv_bytes(lookups))
    assert job(pairs, "composite")["verified"] == 4
    output = rows("composite")
    assert [(r[0], r[8]) for r in output] == [("Y", "222"), ("X", "111"), ("Z", "first"), ("", "")], output
    (pairs / "source_2.csv").write_bytes(
        csv_bytes([*lookups, ["U", "xxx", "01", "1"], ["V", "", "　", "1"], ["", "", "90", ""]])
    )
    assert len(job(pairs, "composite-block", 2)) == 4
    name = config["views"][0]
    assert name.startswith("rp_") and name.replace("_", "").isalnum()
    job(ledger, "no-view", 1, True)
    admin(f"""CREATE VIEW approved.{name} AS SELECT 21::bigint AS rp_order, ' 001 ' AS c001,'0101' AS c002,
          'a01' AS c003,'cny' AS c004,'-135' AS c005,to_char(current_setting('regpilot.report_day')::date,'YYYYMMDD') AS c006;
          GRANT SELECT ON approved.{name} TO rp_runner;""")
    job(ledger, "authorized", views=True, options=("--date", "2024-02-29"))
    assert rows("authorized")[0] == ["001", "0101", "A01", "CNY", "-1.35", "2024-02-29"]
    admin(f"""CREATE OR REPLACE VIEW approved.{name} AS SELECT 99::bigint AS rp_order, ' 001 ' AS c001,'0101' AS c002,
          'a01' AS c003,'cny' AS c004,'101' AS c005,'20261130'::text AS c006 FROM generate_series(1,2);""")
    job(ledger, "bad-order", 1, True)
    backup = (ledger / "sql/03_transform.sql").read_bytes()
    (ledger / "sql/03_transform.sql").write_bytes(backup + b"\n")
    job(ledger, "tamper", 1)
    (ledger / "sql/03_transform.sql").write_bytes(backup)
    assert not list(temp.glob(".rp-job-*"))
    admin(
        "CREATE TABLE approved.summary(account_id text,as_of date,ccy char(3),PRIMARY KEY(account_id,as_of));"
    )
    sql = collection_sql.generate("RP" + "a" * 32, "postgres", "approved", ["summary"], True)
    result = subprocess.check_output(["psql", "-X", "-w", "-At", "-c", sql], text=True, env=env)
    assert len(result.splitlines()) == 3 and "account_id|text|N|Y|3" in result
    if size:
        with file.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(fields)
            writer.writerows((f"{i:09}", "0001", "a01", "cny", str(i - 901), "20261130") for i in range(size))
        assert job(ledger, "volume")["verified"] == size
    print("通过 PostgreSQL 临时数据库、只读快照、精度及独立复算回归")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=0)
    parser.add_argument("--browser", action="store_true", help="在同一隔离实例核实浏览器回执交接流程")
    parser.add_argument("--assembly-only", action="store_true")
    parser.add_argument("--customers", type=int, default=0)
    args = parser.parse_args()
    if not 0 <= args.customers <= 100000:
        parser.error("合成组合联调限制为 10 万客户")
    if not 0 <= args.rows <= 1_000_000:
        parser.error("请使用 0 至 1000000 行")
    with tempfile.TemporaryDirectory(prefix="rp-pg-", dir="/tmp") as private:
        root = Path(private)
        with cluster(root) as (env, admin):
            main(root, env, admin, args.rows, args.assembly_only, args.customers)
            if args.browser:
                subprocess.run(
                    ["node", "scripts/smoke-compose-postgres.cjs"], check=True, env=env, cwd=ROOT, timeout=150
                )
            if args.browser and not args.assembly_only:
                subprocess.run(
                    ["node", "scripts/smoke-receipts.cjs"], check=True, env=env, cwd=ROOT, timeout=150
                )

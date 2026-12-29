"""Standalone client copied into a reviewed PostgreSQL engineering package as run.py."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing, contextmanager
from itertools import zip_longest
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import (
        etl_offline as offline,
        etl_runtime as runtime,
        mapping_engine as engine,
        mapping_rules as rules,
        volume_limits,
    )
else:
    sys.dont_write_bytecode = True
    from engine import (
        etl_offline as offline,
        etl_runtime as runtime,
        mapping_engine as engine,
        mapping_rules as rules,
        volume_limits,
    )

FILES = (
    "01_prepare.sql",
    "02_inputs.sql",
    "03_transform.sql",
    "04_validate.sql",
    "05_output.sql",
    "run.psql",
    "views.psql",
)
CODE = (
    "run.py",
    "engine/__init__.py",
    *(
        "engine/" + m + ".py"
        for m in ("etl_offline", "etl_runtime", "mapping_engine", "mapping_rules", "volume_limits")
    ),
)


def verify(root, work):
    meta = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if meta["format"] not in ("regpilot.pg.v1", "regpilot.pg.v2"):
        raise ValueError("工程格式不适用")
    identity = {key: value for key, value in meta.items() if key != "program"}
    if (
        hashlib.sha256(
            json.dumps(identity, ensure_ascii=False, sort_keys=True, indent=2).encode()
        ).hexdigest()
        != meta["program"]
    ):
        raise ValueError("工程清单摘要不一致")
    hashes = meta["hashes"]
    extra = (
        (
            "engine/compose_contract.py",
            "engine/compose_sql.py",
            "engine/compose_stage.py",
            "engine/compose_audit.py",
        )
        if meta["format"] == "regpilot.pg.v2"
        else ()
    )
    for name in (*CODE, *extra, "program.json", *("sql/" + f for f in FILES)):
        src = root / name
        if (
            src.is_symlink()
            or src.parent.is_symlink()
            or not src.is_file()
            or src.stat().st_size > 64 * 1024**2
        ):
            raise ValueError("缺少原始工程文件或出现过大的文件或链接")
        data = src.read_bytes()
        if hashlib.sha256(data).hexdigest() != hashes.get(name):
            raise ValueError("工程文件摘要不一致 " + name)
        if name.startswith("sql/"):
            (work / src.name).write_bytes(data)
        elif name == "program.json":
            config = json.loads(data)
    if bool(config.get("composition")) != bool(extra):
        raise ValueError("程序类型不符")
    return meta, config


def compile_design(config, raw):
    try:
        date = dt.date.fromisoformat(raw)
    except ValueError:
        raise ValueError("报告日无效，请核实日期") from None
    if date.isoformat() != raw or date.year < 1000:
        raise ValueError("报告日请使用有效的 YYYY-MM-DD 日期，年份至少为 1000")
    rows = config["rows"]
    if not isinstance(rows, list) or not 2 <= len(rows) <= volume_limits.scene_fields():
        raise ValueError("映射行数不适用")
    for row in rows:
        if row["rowNo"] in config["periodRows"]:
            row["defaultValue"] = raw.replace("-", "")
    if config.get("composition"):
        design = offline.composition(config, rows, raw)
        if offline.lanes(design) != config["inputs"]:
            raise ValueError("组合取数来源与工程契约不符")
        return design
    check, plans = engine._compile(rules.normalize(rows))
    if check["summary"]["errorCount"] or len(plans) != 1 or not any(f.key for f in plans[0].fields):
        raise ValueError("映射无法复现，请重新导出")
    plan = plans[0]
    where, fields = runtime.predicate(config["filter"], plan.base, raw)
    sources = runtime.dependencies(plan, fields)
    if sources != config["inputs"]:
        raise ValueError("源字段与工程契约不符")
    return SimpleNamespace(plan=plan, where=where, sources=sources)


def encode(value):
    # Use text COPY with no raw line breaks, backslashes, delimiters or end-of-input markers.
    if not value:
        return r"\N"
    return value.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


@contextmanager
def snapshot(binding):
    with (
        offline.read(binding) as (headers, source),
        binding["temp"].open("w", encoding="utf-8", newline="") as dest,
    ):
        if binding["view"]:
            expected = list(binding["columns"])
            if headers != ["rp_order", *[f"c{i:03}" for i in range(1, len(expected) + 1)]]:
                raise ValueError("视图返回列与契约不一致")
            headers = expected
        indexes = runtime._indexes(binding, headers)

        def feed():
            previous = 0
            for line, record in source:
                if binding["view"]:
                    if not re.fullmatch("[1-9][0-9]{0,18}", record[0]) or int(record[0]) <= previous:
                        raise ValueError("视图 rp_order 必须为唯一正整数，请检查 " + binding["name"])
                    line = previous = int(record[0])
                    record = record[1:]
                dest.write(str(line) + "\t" + "\t".join(encode(record[i]) for i in indexes) + "\n")
                yield line, record

        yield headers, feed()


def postgres(work, schema=None, day=None):
    psql = shutil.which("psql")
    if not psql:
        raise ValueError("未找到 psql，请将 PostgreSQL 16 以上客户端加入 PATH")
    env = os.environ.copy()
    env.update(PGCLIENTENCODING="UTF8", PGAPPNAME="RegPilot-ETL", PGCONNECT_TIMEOUT="12")
    script = ["-f", "run.psql"]
    if schema is not None:
        if not re.fullmatch("[A-Za-z_][A-Za-z0-9_]{0,62}", schema):
            raise ValueError("仅接受一个已授权的常规视图模式名")
        script = ["-v", "rp_schema=" + schema, "-v", "rp_day=" + day, "-f", "views.psql"]
    result = subprocess.run(
        [psql, "-X", "-q", "-w", "-v", "ON_ERROR_STOP=1", *script],
        cwd=work,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=3600,
        env=env,
        check=False,
    )
    if result.returncode:
        # Server error context may contain source rows or connection details. Never copy it to the receipt.
        match = re.search(rb"psql:([0-9]{2}_[a-z]+\.sql|run\.psql|views\.psql):([0-9]+):", result.stderr)
        step = f"{match[1].decode()} 第 {match[2].decode()} 行" if match else "连接或执行阶段"
        raise ValueError(
            f"PostgreSQL 执行失败，{step}，退出码 {result.returncode}。请核实连接授权、版本、临时表权限和脚本。"
        )
    if schema is not None:
        return
    version = (work / "version.txt").read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[0-9]{6}", version) or int(version) < 160000:
        raise ValueError("需要 PostgreSQL 16 及以上版本")
    return version


def save_problems(work, db, design, out):
    db.execute("PRAGMA temp_store=FILE")
    db.execute("CREATE TEMP TABLE pg_checks(origin TEXT,line INTEGER,field TEXT,reason TEXT)")
    path = out / "issues.csv"
    count = 0
    with (
        path.open("w", encoding="utf-8-sig", newline="") as dest,
        (work / "errors.csv").open(encoding="utf-8", newline="") as source,
    ):
        writer = csv.writer(dest, quoting=csv.QUOTE_ALL)
        writer.writerow(["核查引擎", "来源表", "物理行", "核查项", "原因"])
        for i, line, field, reason in csv.reader(source, strict=True):
            count += 1
            if count > runtime.MAX_ISSUES:
                raise ValueError("异常超过 100 万项，请按业务域拆分")
            table = design.sources[int(i) - 1]["table"]
            db.execute("INSERT INTO pg_checks VALUES(?,?,?,?)", (table, int(line), field, reason))
            writer.writerow(["PostgreSQL", *[runtime.safe_cell(v) for v in (table, line, field, reason)]])
        for record in db.execute("SELECT origin,line,field,reason FROM issues ORDER BY rowid"):
            writer.writerow(["SQLite", *[runtime.safe_cell(v) for v in record]])
    return count


def triage(db, design, out):
    keys = [f.target for f in design.plan.fields if f.key]
    db.execute("CREATE TEMP TABLE target_keys(field TEXT PRIMARY KEY)")
    db.executemany("INSERT INTO target_keys VALUES(?)", [(k,) for k in keys])
    db.execute("""CREATE TEMP TABLE related AS SELECT DISTINCT n FROM issues JOIN target_keys USING(field)
        WHERE n>0 AND reason IN ('源日期无效','源代码无对应值','分值不是有效的 18 位以内整数','字符转换存在方言差异')""")
    db.execute("CREATE INDEX related_row ON related(n)")
    query = """WITH evidence AS (
        SELECT origin,line,field,reason,1 pg,0 ref,0 link FROM pg_checks
        UNION ALL
        SELECT origin,line,field,reason,0,1,CASE WHEN field='组合主键' AND reason='主键缺失'
             AND EXISTS(SELECT 1 FROM related r WHERE r.n=i.n) THEN 1 ELSE 0 END FROM issues i
      )
      SELECT origin,line,field,reason,sum(pg),sum(ref),max(link)
      FROM evidence GROUP BY origin,line,field,reason ORDER BY origin,line,field,reason"""
    total = drift = linked = positions = 0
    last = None
    with (out / "triage.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, quoting=csv.QUOTE_ALL)
        writer.writerow(
            ["来源表", "来源行或视图序号", "核查项", "原因", "PostgreSQL 次数", "SQLite 次数", "复核提示"]
        )
        for origin, line, field, reason, pg, ref, link in db.execute(query):
            total += 1
            drift += int(pg != ref)
            linked += link
            if line and last != (origin, line):
                positions += 1
                last = (origin, line)
            tip = (
                "两侧发现次数不同，请先核实差异"
                if pg != ref
                else "同一笔主键字段转换失败，请同时核对其余主键列"
                if link
                else "双方均检出"
            )
            writer.writerow([runtime.safe_cell(v) for v in (origin, line, field, reason, pg, ref, tip)])
    return dict(checkItems=total, engineDifferences=drift, relatedKeys=linked, sourcePositions=positions)


def compare_data(work, db, design):
    targets = [f.target for f in design.plan.fields]
    destination = work / "checked.csv"
    with (
        (work / "data.csv").open(encoding="utf-8", newline="") as source,
        destination.open("w", encoding="utf-8-sig", newline="") as dest,
    ):
        writer = csv.writer(dest, quoting=csv.QUOTE_ALL)
        writer.writerow(targets)
        local = db.execute("SELECT line,payload FROM records ORDER BY line")
        count = 0
        for item, row in zip_longest(local, csv.reader(source, strict=True)):
            if not row or not item or str(item[0]) != row[0] or len(row) != len(targets) + 1:
                raise ValueError("两次计算的来源行或投影列数不一致")
            expected = json.loads(item[1])
            for i, value in enumerate(row[1:]):
                if value != ("" if expected[i] is None else str(expected[i])):
                    raise ValueError(f"两次计算结果不同，来源第 {item[0]} 行，目标列 {targets[i]}")
            writer.writerow(row[1:])
            count += 1
            if count % 1000 == 0 and dest.tell() > runtime.MAX_OUTPUT:
                raise ValueError("输出超过 128 MiB")
    if not count or destination.stat().st_size > runtime.MAX_OUTPUT:
        raise ValueError("结果为空或输出超过 128 MiB")
    if offline.digest(destination) != offline.digest(work / "reference.csv"):
        raise ValueError("逐行核对后的文件摘要不一致")
    return destination


def run(root, args):
    out = args.out.resolve()
    if args.out.is_symlink() or out.exists():
        raise ValueError("请指定新的输出目录，已有文件不会被覆盖")
    out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".rp-job-") as job:
        work = Path(job)
        report = work / "report"
        report.mkdir(mode=0o700)
        meta, config = verify(root, work)
        day = args.date or config["date"]
        design = compile_design(config, day)
        views = args.source_schema is not None
        if views:
            postgres(work, args.source_schema, day)
        links = []
        for i, src in enumerate(design.sources, 1):
            name = config["views"][i - 1] if views else f"source_{i}.csv"
            links.append(
                dict(
                    name=name,
                    view=views,
                    path=work / f"view_{i}.csv" if views else args.source_dir / name,
                    temp=work / f"s{i}.txt",
                    columns={c: c for c in src["fields"]},
                )
            )
        proof = work / "reference.sqlite3"
        observer = None
        if config.get("composition"):
            if __package__:
                from . import compose_audit
            else:
                from engine import compose_audit
            observer = compose_audit.observer(design)
        summary = runtime.run(
            snapshot, design, links, proof, work / "reference.csv", lambda *_: None, observe=observer
        )
        (work / "day.txt").write_text(day + "\n", encoding="ascii")
        composed = bool(config.get("composition"))
        if composed:
            (work / "bound.txt").write_text(
                "".join(str(i) + "\t" + b["sha"] + "\n" for i, b in enumerate(links, 1)), encoding="ascii"
            )
        version = postgres(work)
        for b in links:
            if offline.digest(b["path"]) != b["sha"]:
                raise ValueError("输入文件在执行过程中已变更")
        with closing(sqlite3.connect(proof)) as db:
            pg_count = save_problems(work, db, design, report)
            blocked = bool(pg_count or summary["issues"])
            findings = (
                triage(db, design, report)
                if blocked
                else dict(checkItems=0, engineDifferences=0, relatedKeys=0, sourcePositions=0)
            )
            coverage = []
            if not blocked:
                checked = compare_data(work, db, design)
                if composed:
                    coverage = compose_audit.compare(work, db, design, summary, report)
                (report / "issues.csv").unlink()
                checked.rename(report / "output.csv")
        status = "blocked" if blocked else "matched"
        receipt = dict(
            format="regpilot.pg.receipt.v2" if composed else "regpilot.pg.receipt.v1",
            **({"coverage": coverage} if composed else {}),
            state=status,
            findings=findings,
            pgVersion=version,
            sourceMode="views" if views else "files",
            date=day,
            version=meta["version"],
            workbook=meta["workbook"],
            projectKey=meta["projectKey"],
            scene=config["scene"],
            program=meta["program"],
            metaTag=meta["metaTag"],
            completed=dt.datetime.now(dt.timezone.utc).isoformat(),
            sources=[
                dict(file=b["name"], sha=b["sha"], rows=s["rows"])
                for b, s in zip(links, summary["sources"], strict=True)
            ],
            projected=summary["rows"],
            excluded=summary["excluded"],
            postgresIssues=pg_count,
            referenceIssues=summary["issues"],
            verified=0 if blocked else summary["rows"],
            hashes={p.name: offline.digest(p) for p in report.iterdir()},
        )
        (report / "receipt.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        out.mkdir(mode=0o700, exist_ok=False)
        for path in sorted(report.iterdir(), key=lambda p: p.name == "receipt.json"):
            path.rename(out / path.name)
    if blocked:
        print(
            f"已拦截。合并后 {findings['checkItems']} 项核查记录，涉及 {findings['sourcePositions']} 个来源行位置。请查看 triage.csv。"
        )
        return 2
    print(f"逐行核对通过，输出 {summary['rows']} 行。请核对 output.csv 和 receipt.json。")
    return 0


def main():
    parser = argparse.ArgumentParser(
        description="本机 PostgreSQL 客户端执行与独立复算，使用经批准的 libpq 连接配置"
    )
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--source-dir", type=Path)
    sources.add_argument("--source-schema", help="已批准的取数视图模式名，限 contract.xlsx 内固定对象")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--date", help="报告日 YYYY-MM-DD，默认使用工程日期")
    args = parser.parse_args()
    try:
        return run(Path(__file__).resolve().parent, args)
    except ValueError as exc:
        print("未交付。" + str(exc)[:280], file=sys.stderr)
    except (
        KeyError,
        TypeError,
        IndexError,
        OSError,
        csv.Error,
        sqlite3.Error,
        subprocess.SubprocessError,
    ) as exc:
        print("未交付。请核对工程完整性、输入格式、数据库服务及权限。" + type(exc).__name__, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

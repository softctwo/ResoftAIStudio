"""Self-contained CLI included as run.py in a RegPilot ETL project. No network or product database."""

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import sys
from contextlib import closing, contextmanager
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import etl_runtime as runtime, mapping_engine as engine, mapping_rules as rules, volume_limits
else:
    from engine import etl_runtime as runtime, mapping_engine as engine, mapping_rules as rules, volume_limits


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1024 * 1024):
            h.update(block)
    return h.hexdigest()


@contextmanager
def read(binding):
    path = binding["path"]
    if not path.is_file() or path.is_symlink() or path.stat().st_size > runtime.MAX_OUTPUT:
        raise ValueError(binding["name"] + " 缺失、为符号链接或超过 128 MiB")
    binding["sha"] = digest(path)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = [h.strip() for h in next(reader, [])]
        limit = volume_limits.material_cols() + (1 if binding.get("view") else 0)
        if (
            not 1 <= len(header) <= limit
            or not all(header)
            or len({h.casefold() for h in header}) != len(header)
        ):
            raise ValueError(f"每个源文件第一行须为 1 至 {limit} 个非空且不重名的列")

        def records():
            count = 0
            while True:
                number = reader.line_num + 1
                row = next(reader, None)
                if row is None:
                    break
                if not any(v.strip() for v in row):
                    continue
                if len(row) != len(header) or any(
                    len(v) > 32767 or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", v) for v in row
                ):
                    raise ValueError(f"第 {number} 行列数、长度或控制字符异常")
                count += 1
                if count > 1000000:
                    raise ValueError("源表超过 100 万行")
                yield number, row
            if not count:
                raise ValueError("源表没有数据")

        yield header, records()
    if digest(path) != binding["sha"]:
        raise ValueError("联调过程中输入发生变化")


def lanes(design):
    # The day is supplied to the runner. Human evidence stays in the originating project.
    return [{k: v for k, v in s.items() if k not in ("where", "evidence")} for s in design.sources]


def composition(config, rows, date):
    if __package__:
        from . import compose_contract
    else:
        from engine import compose_contract
    spec = config["composition"]
    mappings = [(fid, source, r) for (fid, source), r in zip(spec["ids"], rows, strict=True)]
    design, issues = compose_contract.compile_scene(
        spec["data"],
        spec["fields"],
        mappings,
        spec["definitions"],
        [config["scene"], "", "", config["filter"]],
        date,
    )
    if not design or any(i["severity"] == "error" for i in issues):
        raise ValueError("组合场景未通过结构检查，请回到源工作簿核实")
    return design


def process(root, args):
    code = args.scene
    if not re.fullmatch("[0-9]{3,6}", code):
        raise ValueError("请使用目录序号，如 001")
    folder = root / "scenes" / code
    params = folder / "program.json"
    if not params.is_file() or params.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("未找到可执行场景，请查阅清单")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if digest(params) != manifest["hashes"]["scenes/" + code + "/program.json"]:
        raise ValueError("程序摘要不一致，需重新导出工程")
    config = json.loads(params.read_text(encoding="utf-8"))
    date = dt.date.fromisoformat(config["date"]).isoformat()
    rows = config["rows"]
    if not isinstance(rows, list) or not 2 <= len(rows) <= volume_limits.scene_fields():
        raise ValueError("字段数不符合要求")
    if config.get("composition"):
        design = composition(config, rows, date)
        sources = design.sources
    else:
        check, plans = engine._compile(rules.normalize(rows))
        if check["summary"]["errorCount"] or len(plans) != 1 or not any(f.key for f in plans[0].fields):
            raise ValueError("场景编译失败，请更新工作簿后重新导出")
        plan = plans[0]
        where, cols = runtime.predicate(config["filter"], plan.base, date)
        sources = runtime.dependencies(plan, cols)
        design = SimpleNamespace(plan=plan, where=where, sources=sources)
    links = []
    for i, s in enumerate(sources, 1):
        name = f"source_{i}.csv"
        links.append(dict(name=name, columns={c: c for c in s["fields"]}, path=args.source_dir / name))
    if args.out.exists():
        raise ValueError("输出目录已存在。每次执行请指定新目录，保留历史证据")
    args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
    proof = args.out / "proof.sqlite3"
    output = args.out / ".rows.partial"
    try:
        summary = runtime.run(read, design, links, proof, output, lambda *_: None)
        if summary["issues"]:
            target = args.out / "issues.csv"
            with (
                closing(sqlite3.connect(proof)) as db,
                target.open("w", encoding="utf-8-sig", newline="") as f,
            ):
                runtime.write_findings(db, f)
        else:
            target = args.out / "output.csv"
            output.replace(target)
        receipt = dict(
            version=manifest["version"],
            workbook=manifest["digest"],
            scene=config["scene"],
            date=date,
            checkedAt=dt.datetime.now(dt.timezone.utc).isoformat(),
            summary=summary,
            program=digest(params),
            sources={b["name"]: b["sha"] for b in links},
            results={p.name: digest(p) for p in (target, proof)},
        )
        (args.out / "receipt.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    finally:
        output.unlink(missing_ok=True)
    print(f"完成联调，输出 {summary['rows']} 行投影，发现 {summary['issues']} 项异常。请查看 {target.name}")
    return 2 if summary["issues"] else 0


def main():
    parser = argparse.ArgumentParser(
        description="按已导出的 IT-Mapping 程序校验本地 UTF-8 CSV，保留原始行与输出摘要"
    )
    parser.add_argument("--scene", required=True, help="工程目录中的场景序号")
    parser.add_argument("--source-dir", type=Path, required=True, help="含 source_1.csv 等文件的目录")
    parser.add_argument("--out", type=Path, required=True, help="尚未创建的结果目录")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        return process(Path(__file__).resolve().parent, args)
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error, csv.Error) as exc:
        print("无法执行联调", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

"""Check an independently supplied history correction against the original, scoped by reviewed evidence."""

from __future__ import annotations

from contextlib import closing
from decimal import Decimal, localcontext
import sqlite3
import tempfile
from pathlib import Path
from . import delta_scan, materials, reconciliation as rec, standard_spec as spec


def changes(service, project, base, update, docs, wanted):
    # Do not require the two history extracts to have the same physical order. Spill the key index
    # to a disposable SQLite file, keeping the project lock free and selected rows bounded.
    with (
        tempfile.TemporaryDirectory(dir=service.root / project, prefix=".baseline-") as directory,
        closing(sqlite3.connect(Path(directory) / "keys.db")) as scratch,
        localcontext() as context,
    ):
        context.prec = 80
        scratch.execute("PRAGMA journal_mode=OFF")
        scratch.execute("PRAGMA synchronous=OFF")
        scratch.execute(
            "CREATE TABLE original(k TEXT PRIMARY KEY, n INTEGER, content TEXT, amount TEXT, seen INTEGER DEFAULT 0) WITHOUT ROWID"
        )
        amount = base["value"]["right"]
        fields = [v["right"] for v in base["keys"]]
        old_headers = None
        count = 0
        modified = {}
        scale = rec.UNITS[base["units"]["right"]]
        for phase, cfg in enumerate([base, update]):
            with materials.table(service, project, docs[phase], cfg["right"]) as (headers, rows):
                if not phase:
                    old_headers = headers
                if headers != old_headers or amount not in headers or not set(fields).issubset(headers):
                    raise ValueError("更正材料须保留原表头、主键和报送字段")
                indexes = [headers.index(field) for field in fields]
                column = headers.index(amount)
                for line, row in rows:
                    parts = [rec._input_value(row[index], line) for index in indexes]
                    if not all(parts):
                        raise ValueError(f"第 {line} 行有空键，请先完成基准治理")
                    key = rec.dump(parts)
                    raw = row[column]
                    fingerprint = spec.digest([*row[:column], *row[column + 1 :]])
                    if not phase:
                        count += 1
                        try:
                            scratch.execute(
                                "INSERT INTO original(k,n,content,amount) VALUES(?,?,?,?)",
                                (key, line, fingerprint, raw),
                            )
                        except sqlite3.IntegrityError:
                            raise ValueError("原基准有重复业务键，请先按报送粒度核实") from None
                        continue
                    first = scratch.execute(
                        "SELECT n,content,amount,seen FROM original WHERE k=?", (key,)
                    ).fetchone()
                    if not first or first[3]:
                        raise ValueError(f"更正材料第 {line} 行有新增或重复的业务键")
                    if first[1] != fingerprint:
                        raise ValueError(f"更正材料第 {line} 行含金额以外的变化，请单独核实")
                    scratch.execute("UPDATE original SET seen=1 WHERE k=?", (key,))
                    if key not in wanted:
                        if raw != first[2]:
                            raise ValueError(f"更正材料第 {line} 行改变了调查范围外的金额")
                        continue
                    fact, expected = wanted[key]
                    num = rec.numeric(raw.strip())
                    old = rec.numeric(first[2].strip())
                    if num is None or old is None or old * scale != Decimal(fact["rv"]):
                        raise ValueError(f"第 {line} 行原始金额不一致或更正金额无效")
                    if num * scale != Decimal(expected):
                        raise ValueError(f"第 {line} 行更正后仍偏离独立复算，应按原凭据核实")
                    if num != old:
                        modified[fact["ref"]] = dict(
                            ref=fact["ref"],
                            before=rec.text(old * scale),
                            after=expected,
                            currency=fact["currency"],
                            original=first[0],
                            line=line,
                        )
        if scratch.execute("SELECT 1 FROM original WHERE seen=0 LIMIT 1").fetchone():
            raise ValueError("更正材料遗漏原有业务键，不允许靠删行消除差异")
        if not modified:
            raise ValueError("未发现经独立复算支持的历史金额更正")
        return dict(
            rows=count, unchanged=count - len(modified), adjustments=[modified[k] for k in sorted(modified)]
        )


def inspect(service, db, project, data, base, updated, sources):
    facts, proof = data["facts"], data["proof"]
    right = updated["right"]
    docs = [materials.get(db, project, cfg["right"]["id"]) for cfg in [base, updated]]
    new = docs[1]
    blocked = {v["sha"] for v in [*facts["run"]["docs"].values(), *proof.get("matches", []), *sources]}
    if updated["sameSource"] or new["sha"] in blocked or new.get("mergeId") or new.get("extractId"):
        raise ValueError("请另行提供获准更正的独立历史材料，不能使用原件、复算底稿或联调数据")
    if db.execute(
        """SELECT 1 FROM materials WHERE project=? AND sha=? AND
          (json_extract(meta,'$.extractId') IS NOT NULL OR json_extract(meta,'$.mergeId') IS NOT NULL)""",
        (project, new["sha"]),
    ).fetchone():
        raise ValueError("同内容已登记为项目联调产出，不能作为独立更正基准")
    if bool(facts["run"]["demo"]) is False and materials.is_exercise(db, project, new["sha"]):
        raise ValueError("正式调查不能使用合成练习材料")
    materials.require_current(db, project, right, base["date"])
    truth = {v["ref"]: v["expected"] for v in proof["math"]["items"]}
    wanted = {v["k"]: (v, truth.get(v["ref"])) for v in facts["items"]}
    if any(f["rc"] != 1 or f["rv"] is None or x is None for f, x in wanted.values()):
        raise ValueError("请逐笔核实基准行与独立复算金额")

    def verify():
        for doc in docs:
            materials.verify(service, project, doc)

    key = spec.digest(["trial-baseline-v1", project, facts["stamp"], proof["digest"], right, new["sha"]])
    return delta_scan.get(
        service, key, lambda: changes(service, project, base, updated, docs, wanted), verify
    )

"""Stress exact three-system aggregation. No external data or live project is accessed."""

from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import csv
from pathlib import Path
import sqlite3
import sys
import tempfile
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import compose_practice as sample, compose_proof, etl_runtime, etl_design  # noqa: E402


def main(n):
    if not 1 <= n <= 100000:
        raise ValueError("请在 1 至 100,000 之间指定客户数")
    design = etl_design.Workbook(sample.workbook(), 1, sample.DAY).scene(sample.ID).require()
    bindings = [
        dict(index=i, source={}, name=s["table"], sha=str(i), columns={f: f for f in s["fields"]})
        for i, s in enumerate(design.sources)
    ]

    def stream(i):
        for j in range(n):
            account = f"{j:010d}"
            prefix = ["001", account, sample.DAY, "CNY"]
            if not i:
                yield [*prefix, "小企业"]
            elif i == 1:
                yield ["001", account, "企业", sample.DAY]
            else:
                # Each customer has 2, 3 and 4 loans. Direct detail joins would yield 24 rows.
                amounts = {
                    2: ["10101", "20202"],
                    3: ["1000.77", "258.20", "1.33"],
                    4: ["0.025001", "0.018999", "0.000321", "0.000001"],
                }
                for k, value in enumerate(amounts[i]):
                    yield [*prefix, f"{account}-{i}-{k}", value]

    @contextmanager
    def read(b):
        i = b["index"]
        yield sample.COLUMNS[i], enumerate(stream(i), 2)

    with tempfile.TemporaryDirectory() as tmp:
        proof = Path(tmp) / "proof.sqlite3"
        out = Path(tmp) / "output.csv"
        start = perf_counter()
        s = etl_runtime.run(read, design, bindings, proof, out, lambda *_: None)
        seconds = perf_counter() - start
        if s["rows"] != n or s["issues"]:
            raise AssertionError(s["groups"][:1])
        total = 0
        with out.open(encoding="utf-8-sig", newline="") as f:
            for i, row in enumerate(csv.DictReader(f)):
                # 303.03 + 1260.30 + 443.22
                if (row["customer"], row["principal"], row["loan_count"]) != (f"{i:010d}", "2006.55", "9"):
                    raise AssertionError("核对失败，客户序号 " + str(i))
                total += 1
        with closing(sqlite3.connect(proof)) as db:
            db.row_factory = sqlite3.Row
            if total != n or db.execute("SELECT COUNT(*) FROM rp_inputs").fetchone()[0] != 9 * n:
                raise AssertionError("客户行数或原行贡献数不符")
            for j in {1, n // 2 + 1, n}:
                row = db.execute("SELECT * FROM records WHERE n=?", (j,)).fetchone()
                c = compose_proof.breakdown(db, design, dict(bindings=bindings), row)[0]
                if [t["subtotal"] for t in c["parts"]] != ["303.03", "1260.3", "443.22"]:
                    raise AssertionError("分路小计不符")
                if compose_proof.lines(db, c["parts"][-1], 25, 0)[-1]["line"] != 4 * j + 1:
                    raise AssertionError("最后一张借据行号不符")
        print(
            f"{n:,} outputs / {9 * n:,} contributions / {11 * n:,} inputs / {seconds:.3f}s ETL / "
            f"{proof.stat().st_size / 2**20:.1f} MiB proof / all totals matched"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--customers", type=int, default=10000)
    main(parser.parse_args().customers)

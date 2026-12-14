"""Test the portable composition contract, receipt integrity and intermediate evidence."""

from __future__ import annotations
import csv
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from . import compose_audit as audit, compose_practice as sample, etl_design
from . import etl_pg_package as package, etl_pg_runner as runner, pg_receipt as receipt


def workbook(raw=None):
    return etl_design.Workbook(raw or sample.workbook(), 1, sample.DAY)


class Contract(unittest.TestCase):
    def test_portable_targets_without_source_text(self):
        book = workbook()
        design, program, files, meta = package.project(book, sample.ID, "synthetic")
        self.assertEqual(meta["format"], "regpilot.pg.v2")
        self.assertEqual(len(program.views), 5)
        code = files["program.json"].decode("utf-8")
        for text in ["访谈稿 A01", "A02 按日快照", "K01", "A03 未偿本金"]:
            self.assertNotIn(text, code)
        data = json.loads(code)
        self.assertEqual(data["inputs"][2]["group"], "全行借据")
        self.assertNotIn("evidence", data["inputs"][1])
        preview = package.handle(book, "synthetic", {"scene": sample.ID}, "pgPreview")
        self.assertEqual(meta["program"], preview["program"])
        sql = program.files()
        self.assertTrue(sql["run.psql"].endswith("ROLLBACK;\n"))
        self.assertEqual(sql["03_transform.sql"].count("GROUP BY"), 3)
        self.assertIn("跨源流水重复", sql["02_inputs.sql"])
        self.assertNotIn("2026-11-30", sql["02_inputs.sql"])
        self.assertNotIn("ROUND(", sql["03_transform.sql"].upper())
        self.assertIn("FORCE_QUOTE", sql["run.psql"])
        for token in ("rp_files_ok", "rp_streams_ok", "rp_coverage_ok"):
            self.assertIn(token, sql["02_inputs.sql"])
        with self.assertRaisesRegex(ValueError, "重新预览"):
            package.handle(
                book, "synthetic", dict(scene=sample.ID, confirmed=True, program="0" * 64), "pgPackage"
            )
        request = dict(scene=sample.ID, confirmed=True, program=meta["program"])
        with (
            package.handle(book, "synthetic", request, "pgPackage").stream as f,
            zipfile.ZipFile(f) as z,
            tempfile.TemporaryDirectory() as tmp,
        ):
            self.assertIsNone(z.testzip())
            for row in z.read("SHA256SUMS").decode().splitlines():
                digest, name = row.split("  ")
                self.assertEqual(hashlib.sha256(z.read(name)).hexdigest(), digest)
            home = Path(tmp)
            z.extractall(home)
            work = home / "tmp"
            work.mkdir()
            verified, data = runner.verify(home, work)
            self.assertEqual(verified["program"], meta["program"])
            rebuilt = runner.compile_design(data, "2024-02-29")
            self.assertTrue(all("2024-02-29" in s["where"] for s in rebuilt.sources))
            self.assertEqual(rebuilt.plan.joins, design.plan.joins)
            data["inputs"][3]["group"] = ""
            with self.assertRaisesRegex(ValueError, "契约"):
                runner.compile_design(data, sample.DAY)
            for fn in ("compose_stage", "compose_audit", "compose_contract", "compose_sql"):
                path = home / "engine" / (fn + ".py")
                earlier = path.read_bytes()
                path.write_bytes(earlier + b"\n")
                with self.assertRaisesRegex(ValueError, "摘要"):
                    runner.verify(home, work)
                path.write_bytes(earlier)

    def test_deterministic_dependencies(self):
        raw = sample.workbook()
        book = workbook(raw)
        _, _, a, _ = package.project(book, sample.ID, "synthetic")
        raw["sheets"][4]["rows"][1:] = reversed(raw["sheets"][4]["rows"][1:])
        _, _, b, _ = package.project(workbook(raw), sample.ID, "synthetic")
        # Same used metadata set, even when the workbook has a different order and a different digest.
        for data in (a, b):
            self.assertEqual(len(json.loads(data["program.json"])["composition"]["definitions"]), 27)
        self.assertEqual(json.loads(a["program.json"])["inputs"], json.loads(b["program.json"])["inputs"])

    def test_subtotal_residual_that_cancels_is_still_a_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            local = [(2, 2, '["100","200"]'), (3, 2, '["200","300"]')]
            for data in (
                [["2", "2", '["101","200"]'], ["3", "2", '["199","300"]']],
                local[:-1],
                local[::-1],
                local + local[:1],
            ):
                with (folder / "totals.csv").open("w", encoding="utf-8", newline="") as f:
                    csv.writer(f).writerows(data)
                with self.assertRaisesRegex(ValueError, "小计复算"):
                    list(audit.aligned(folder, "totals", local, 2, 1, "小计"))


class External(unittest.TestCase):
    def setUp(self):
        self.design, _, _, meta = package.project(workbook(), sample.ID, "p")
        self.data = dict(
            format="regpilot.pg.receipt.v2",
            sourceMode="files",
            scene=sample.ID,
            state="matched",
            pgVersion="160016",
            projectKey=receipt.identity("p"),
            date=sample.DAY,
            completed="2026-11-30T15:00:00+08:00",
            version=1,
            workbook=meta["workbook"],
            program=meta["program"],
            metaTag=meta["metaTag"],
            sources=[
                dict(rows=n, file=f"source_{i + 1}.csv", sha="a" * 64) for i, n in enumerate([5, 5, 4, 3, 3])
            ],
            projected=4,
            excluded=1,
            verified=4,
            postgresIssues=0,
            referenceIssues=0,
            findings=dict(checkItems=0, engineDifferences=0, relatedKeys=0, sourcePositions=0),
            hashes={"output.csv": "0" * 64, "contributions.zip": "1" * 64},
            coverage=[
                dict(selected=n, groups=g, outside=x, matched=m)
                for n, g, x, m in [(4, 4, 0, 4), (4, 4, 1, 4), (4, 3, 0, 3), (2, 1, 0, 1), (3, 2, 0, 2)]
            ],
        )

    def read(self, data):
        info = receipt.parse("p", json.dumps(data))
        receipt.verify_coverage(info, self.design)
        return info

    def test_receipt_must_cover_exact_combination(self):
        self.assertEqual(self.data, self.read(self.data))
        for i, change in [
            (0, dict(outside=1)),
            (0, dict(selected=5)),
            (1, dict(matched=3)),
            (2, dict(outside=1)),
            (2, dict(groups=2)),
            (3, dict(groups=0)),
            (4, dict(matched=True)),
        ]:
            with self.subTest(lane=i, values=change):
                raw = deepcopy(self.data)
                raw["coverage"][i].update(change)
                with self.assertRaises(ValueError):
                    self.read(raw)
        for bad in (
            dict(coverage=[]),
            dict(coverage=None),
            dict(hashes={"output.csv": "0" * 64}),
            dict(coverage=self.data["coverage"][1:]),
        ):
            with self.assertRaises(ValueError):
                self.read(self.data | bad)
        bare = self.data | dict(format="regpilot.pg.receipt.v1", hashes={"output.csv": "0" * 64})
        bare.pop("coverage")
        with self.assertRaisesRegex(ValueError, "对应场景"):
            self.read(bare)

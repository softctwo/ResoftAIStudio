"""Regression cases for joint populations and independently known record counts."""

import base64
from copy import deepcopy
from unittest import TestCase
import zipfile

from . import mapping_excel, materials, quality_population as pop, test_quality_population as qa


def spec(*rows, fields=("org", "ccy")):
    return dict(
        basis="已核定的范围清单 rev7",
        fields=list(fields),
        entries=[
            {"codes": list(x[: len(fields)]), "expected": x[len(fields)] if len(x) > len(fields) else None}
            for x in rows
        ],
    )


def plan(*rows, **kw):
    return qa.plan(groups=[], roster=spec(*rows), **kw)


def extract(data):
    tabs = mapping_excel.read_workbook("验收.xlsx", base64.b64encode(data).decode())["sheets"]
    return next(t["rows"] for t in tabs if t["name"] == "应报组合")


class Tests(TestCase):
    setUp = qa.Audit.setUp
    op = qa.Audit.op
    base = qa.Audit.base
    confirmed = qa.Audit.confirmed
    pin = qa.Audit.pin
    exercise = qa.Audit.exercise
    call = qa.Audit.call
    source = qa.Audit.source
    finish = qa.Audit.finish
    prepare = qa.Audit.prepare
    execute = qa.Audit.execute

    def test_all_codes_present_but_missing_required_pairs_despite_identical_totals(self):
        # Same total, same marginal counts. A per-field list cannot detect the swap.
        text = "id,asof,org,ccy,amt\n1,20261130,0001,USD,0\n2,20261130,0002,CNY,1\n"
        loose = qa.plan(groups=[qa.group("org", "0001", "0002"), qa.group("ccy", "USD", "CNY")])
        self.assertTrue(self.prepare(text, plan=loose)[0]["digest"])
        body, stats = self.prepare(text, plan=plan(("0001", "CNY"), ("0002", "USD")))
        self.assertFalse(body["digest"])
        self.assertEqual((stats["included"], stats["outside"]), (0, 2))
        self.assertEqual(stats["roster"]["totals"]["absent"], 2)
        self.assertEqual(stats["reasons"][0]["reason"], "不在应报组合清单")
        # The total of the two expected combinations is correct, both cardinalities are wrong.
        body, stats = self.prepare(qa.GOOD, plan=plan(("0001", "CNY", 2), ("0002", "CNY", 0)))
        self.assertFalse(body["digest"])
        self.assertEqual(stats["roster"]["totals"], dict(ok=0, absent=0, short=1, over=1))
        self.assertEqual(stats["included"], 2)
        with self.assertRaises(ValueError):
            self.call("submit", **body)

    def test_zero_is_binding_and_missing_cannot_be_excused_by_other_day(self):
        p = plan(("0001", "USD", 1), ("0003", "USD", 0), ("0001", "CNY"), ("0002", "CNY", 1))
        body, stats = self.prepare(plan=p)
        self.assertEqual(stats["roster"]["totals"]["ok"], 4)
        self.assertEqual([v["rows"] for v in stats["roster"]["counts"]], [1, 0, 1, 1])
        self.assertEqual(stats["groups"], [])
        run = self.execute(body)
        self.assertEqual(run["summary"]["population"], stats)
        with (
            self.call("download", id=run["id"], confirmed=True).stream as stream,
            zipfile.ZipFile(stream) as z,
        ):
            proof = extract(z.read("测试底稿.xlsx"))
            self.assertEqual(proof[2], ["0003", "USD", "0", "0", "符合"])
            self.assertIn("至少 1", proof[3])
            self.assertNotIn("not_a_test", str(proof))
            self.assertIn("不在应报组合清单", z.read("范围外行号.csv").decode("utf8"))
        new = qa.GOOD + "401,20261130,0003,USD,0\n"
        locked, after = self.prepare(new, parent=run["id"])
        self.assertFalse(locked["digest"])
        self.assertEqual(after["roster"]["totals"]["over"], 1)
        changed = deepcopy(p)
        changed["population"]["roster"]["entries"][1]["expected"] = 1
        with self.assertRaisesRegex(ValueError, "沿用"):
            self.prepare(new, parent=run["id"], plan=changed)
        self.assertEqual(
            self.execute(self.prepare(qa.GOOD.replace("abc", "5"), parent=run["id"])[0])["summary"][
                "population"
            ],
            stats,
        )

    def test_bad_codes_cannot_be_hidden_by_exclusion_or_wrong_day(self):
        p = plan(("0001", "CNY"), ("0002", "CNY"), mode="strict")
        body, stats = self.prepare(qa.BAD + "A,20261129,0234, CNY,0\n", plan=p)
        self.assertFalse(body["digest"])
        self.assertEqual(stats["invalid"], 3)
        self.assertEqual(sum(r["rows"] for r in stats["reasons"]), 4)
        self.assertTrue(any(r["mask"] == 17 for r in stats["reasons"]))
        self.assertTrue(any("整份" in b for b in stats["blocks"]))
        self.assertNotIn("0234", str(stats))

    def test_three_columns_preserve_identity_and_header_order(self):
        roster = spec(("0001", "CNY", "100"), ("0002", "CNY", "200"), fields=("org", "ccy", "id"))
        p = qa.plan(groups=[], roster=roster)
        body, stats = self.prepare(plan=p)
        self.assertEqual(stats["included"], 2)
        self.assertEqual(stats["roster"]["totals"]["ok"], 2)
        prior = deepcopy(body)
        body["plan"]["population"]["roster"]["fields"].reverse()
        with self.assertRaises(ValueError):
            self.call("submit", **body)
        first = self.execute(prior)
        text = "\n".join(",".join(row.split(",")[::-1]) for row in qa.GOOD.splitlines()) + "\n"
        final = self.execute(self.prepare(text, parent=first["id"])[0])
        self.assertEqual(final["summary"]["population"], stats)

    # Negative cases must fail before a scan, even if every input row is outside.
    def test_incomplete_or_ambiguous_declarations(self):
        header = qa.GOOD.splitlines()[0].split(",")
        valid = spec(("0001", "CNY"))
        base = qa.sample(groups=[], roster=valid)
        self.assertEqual(pop.normalize(base, header), base)
        for bad in [
            None,
            0,
            valid | {"fields": ["org"]},
            valid | {"fields": ["org", "org"]},
            valid | {"fields": ["asof", "ccy"]},
            valid | {"fields": ["org", "missing"]},
            valid | {"entries": []},
            valid | {"entries": [None]},
            valid | {"basis": "xx"},
            valid | {"entries": [{"codes": ["0001"]}]},
            valid | {"entries": [dict(codes=["0001", "CNY"], fake=1)]},
            spec(("0001", "CNY", 0)),
            spec(("0001", "CNY"), ("0001", "CNY", 0)),
            spec(("0001", "CNY", materials.MAX_RECORDS), ("0002", "CNY")),
            spec(("1", " ")),
            spec(("1", "CNY ")),
            *[
                spec(("0001", "CNY", bad))
                for bad in [False, 1.0, 1.5, "1", -1, materials.MAX_RECORDS + 1, []]
            ],
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                pop.normalize(base | {"roster": bad}, header)
        with self.assertRaisesRegex(ValueError, "逐列覆盖"):
            pop.normalize(qa.sample(roster=valid), header)
        with self.assertRaisesRegex(ValueError, "固定报告日"):
            pop.normalize(base | dict(asOf="", roster=spec(("0001", "CNY", 1))), header)

    def test_rulebook_requires_confirmed_combination_manifest_and_evidence(self):
        d = self.base()
        roster = spec(("0100", "USD"), ("0102", "CNY"), fields=("机构号", "币种"))
        d["plan"]["population"] = dict(mode="select", roster=roster)
        stale = self.confirmed(d)
        roster["basis"] += " 补签"
        with self.assertRaisesRegex(ValueError, "预检|确认"):
            self.op("submit", **stale)
        published = self.op("submit", **self.confirmed(d))
        material = self.exercise()
        pin = self.pin(published)
        pre = self.call("check", book=pin, source=material)
        self.assertEqual(pre["population"]["included"], 15)
        self.assertEqual(
            pre["population"]["roster"]["counts"], [dict(rows=2, state="ok"), dict(rows=13, state="ok")]
        )
        run = self.execute(
            dict(
                source=material,
                book=pin,
                confirmed=True,
                digest=pre["digest"],
                populationProof=pre["populationProof"],
            )
        )
        self.assertEqual(run["config"]["plan"]["population"]["roster"], roster)
        with self.op("excel", id=published["id"]).stream as x:
            self.assertEqual(extract(x.read())[1], ["0100", "USD", "至少 1"])
        with self.op("word", id=published["id"]).stream as x, zipfile.ZipFile(x) as z:
            xml = z.read("word/document.xml").decode()
            self.assertIn("rev7 补签", xml)
            self.assertIn("机构号 × 币种", xml)

    def test_2000_explicit_combinations_limited_by_distinct_keys(self):
        spec2000 = spec(*[(f"{i:06}", "CNY", 1) for i in range(2000)])
        headers = ["org", "ccy", "asof"]
        base = qa.sample(groups=[], roster=spec2000)
        pop.normalize(base, headers)
        guard = pop.Population(headers, base)
        for i in range(1999):
            guard.check(i + 2, [f"{i:06}", "CNY", "20261130"])
        self.assertEqual(guard.summary()["roster"]["totals"]["absent"], 1)
        guard.check(2001, ["001999", "CNY", "20261130"])
        self.assertEqual(guard.summary()["blocks"], [])
        spec2000["entries"].append(dict(codes=["002000", "CNY"]))
        with self.assertRaisesRegex(ValueError, "2000"):
            pop.normalize(base, headers)

    # Downloadable practice data must stay outside project counts even after renaming.
    def test_distributed_excel_is_same_as_in_app_and_detected_as_synthetic(self):
        from . import materials
        from pathlib import Path
        import io

        with self.call("rosterSample").stream as stream:
            data = stream.read()
        self.assertEqual(
            data, (Path(__file__).resolve().parents[1] / "docs" / "Quality-Roster.xlsx").read_bytes()
        )
        x = materials.store(self.service, self.project, "renamed.xlsx", len(data), io.BytesIO(data))
        with self.service.db() as db:
            self.assertTrue(materials.is_exercise(db, self.project, x["sha"]))
        tabs = mapping_excel.read_workbook("practice.xlsx", base64.b64encode(data).decode())["sheets"]
        header, *rows = tabs[1]["rows"]
        manifest = spec(*[(a, b, int(n)) for a, b, n in rows], fields=header[:2])
        rule = pop.normalize(
            qa.sample(field="报告日", groups=[], mode="strict", roster=manifest), tabs[2]["rows"][0]
        )
        for i, tab in enumerate(tabs[2:]):
            columns, *lines = tab["rows"]
            check = pop.Population(columns, rule)
            for n, cells in enumerate(lines, 2):
                check.check(n, cells)
            s = check.summary()
            self.assertEqual(s["total"], 5)
            self.assertEqual(s["roster"]["totals"]["ok"], 4 if i else 0)
            self.assertEqual(s["roster"]["totals"]["short"], 0 if i else 2)
            self.assertEqual(s["roster"]["totals"]["over"], 0 if i else 2)


def test_adjacent_spaces_are_distinct_code_values_in_excel(self):
    from . import handover, quality_roster

    sample = spec(("A B", "CNY"), ("A  B", "CNY"), ("=17", "USD"))
    rows = extract(mapping_excel.write_workbook([quality_roster.sheet(handover._sheet, sample)]))
    self.assertEqual([r[0] for r in rows[1:]], ["A B", "A  B", "=17"])

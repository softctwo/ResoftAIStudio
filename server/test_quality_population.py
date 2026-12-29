"""Population guards bind prechecks, editions, actual record coverage, reruns and downloadable proof."""

from __future__ import annotations
from copy import deepcopy
from contextlib import closing
from unittest import TestCase
import base64
import json
import sqlite3
import zipfile

from . import quality_population as pop, mapping_excel, test_quality, test_rulebooks, quality

GOOD = """id,asof,org,ccy,amt
100,20261129,0001,CNY,old_bad
100,20261130,0001,CNY,1.5
200,20261130,0002,CNY,abc
200,20261130,0003,CNY,not_a_test
300,20261129,0003,USD,out
300,20261130,0001,USD,out
"""
BAD = GOOD + "400,20260229,0001,CNY,x\n500,20261130,,CNY,y\n"


def group(k, *codes, require=True):
    return dict(field=k, codes=list(codes), requireAll=require)


def sample(**changes):
    return (
        dict(
            mode="select",
            field="asof",
            asOf="2026-11-30",
            format="date8",
            groups=[group("org", "0001", "0002"), group("ccy", "CNY")],
        )
        | changes
    )


def plan(**changes):
    return test_quality.config(test_quality.rule(), test_quality.rule("unique", "id", id="Key")) | dict(
        population=sample(**changes)
    )


class Audit(TestCase):
    setUp = test_rulebooks.Workflow.setUp
    op = test_rulebooks.Workflow.op
    base = test_rulebooks.Workflow.base
    confirmed = test_rulebooks.Workflow.confirmed
    pin = test_rulebooks.Workflow.pin
    exercise = test_rulebooks.Workflow.exercise
    call = test_quality.Quality.call
    source = test_quality.Quality.source
    finish = test_quality.Quality.finish

    def prepare(self, text=GOOD, **kw):
        body = dict(source=self.source(text), confirmed=True) | kw
        if "parent" not in kw and "book" not in kw:
            body.setdefault("plan", plan())
        result = self.call("check", **body)
        return body | dict(digest=result["digest"], populationProof=result["populationProof"]), result[
            "population"
        ]

    def execute(self, body):
        r = self.finish(self.call("submit", **body)["id"])
        self.assertEqual(r["state"], "ready", r["step"])
        return r

    def test_strict_mode_blockers_no_blind_exclusion_and_coverage(self):
        payload, s = self.prepare(
            BAD, plan=plan(mode="strict", groups=[group("org", "0001", "0002", "0004"), group("ccy", "CNY")])
        )
        self.assertEqual([s[k] for k in ("total", "included", "invalid", "outside")], [8, 2, 2, 4])
        self.assertEqual(s["groups"][0]["missing"], ["0004"])
        self.assertEqual(sum(x["rows"] for x in s["reasons"]), s["outside"])
        self.assertEqual(len(s["blocks"]), 3)
        self.assertEqual(s["examples"]["invalid"][0]["line"], 8)
        self.assertEqual(payload["digest"], "")
        with self.assertRaises(ValueError):
            self.call("submit", **payload)
        with self.service.db() as db:
            self.assertEqual(
                db.execute("select count(*) from quality_runs where project=?", (self.project,)).fetchone()[
                    0
                ],
                0,
            )
        self.assertFalse(self.prepare(BAD)[0]["digest"])
        self.assertFalse(self.prepare(plan=plan(asOf="2026-12-31"))[0]["digest"])
        # All supplied codes appear, but only outside the day. The guard checks the intersection.
        missing = GOOD.replace("20261130,0002", "20261129,0002")
        self.assertEqual(self.prepare(missing)[1]["groups"][0]["missing"], ["0002"])
        self.assertFalse(self.prepare(missing)[0]["digest"])
        approved = plan(groups=[group("org", "0001", "0002", require=False), group("ccy", "CNY")])
        self.assertTrue(self.prepare(missing, plan=approved)[0]["digest"])

    def test_selection_applies_before_uniqueness_preserves_lines_and_verifies_internal_export(self):
        body, s = self.prepare()
        b = self.execute(body)
        self.assertEqual(b["summary"]["population"], s)
        self.assertEqual(b["issues"], 1)
        self.assertEqual(b["summary"]["rows"], 2)
        self.assertEqual(b["summary"]["counts"][1]["failed"], 0)
        self.assertEqual(b["summary"]["evaluated"], 4)
        f = self.root / self.project / "quality" / (b["id"] + ".sqlite3")
        with closing(sqlite3.connect(f)) as db:
            self.assertEqual(db.execute("select line from records order by line").fetchall(), [(3,), (4,)])
            self.assertEqual(
                db.execute("select line from excluded order by line").fetchall(), [(2,), (5,), (6,), (7,)]
            )
            self.assertEqual(db.execute("select line from hits").fetchall(), [(4,)])
        with self.call("download", id=b["id"], confirmed=True).stream as f, zipfile.ZipFile(f) as z:
            raw = z.read("范围外行号.csv").decode("utf-8-sig")
            self.assertEqual(len(raw.splitlines()), 5)
            self.assertNotIn("not_a_test", raw)
            self.assertIn("ccy", raw)
            self.assertEqual(json.loads(z.read("plan.json"))["summary"]["population"], s)
            tabs = mapping_excel.read_workbook(
                "质量.xlsx", base64.b64encode(z.read("测试底稿.xlsx")).decode()
            )["sheets"]
            codes = next(x for x in tabs if x["name"] == "范围代码覆盖")
            self.assertEqual(codes["rows"][1][1], "0001")
            self.assertIn("范围外汇总", {x["name"] for x in tabs})

    def test_weekly_aggregates_only_latest_without_exposing_fields(self):
        from . import report
        import datetime as dt

        parent = self.execute(self.prepare()[0])
        self.execute(self.prepare(GOOD.replace("abc", "1"), parent=parent["id"])[0])
        rows = quality.report_rows(self.service, self.project)
        blocks = []
        sections = []
        stats = {}
        report._quality_block(rows, dt.date.min, dt.date.max, blocks, sections, stats)
        self.assertEqual(stats["qualityRuns"], 2)
        self.assertEqual(stats["population"], dict(plans=1, sample=0, total=6, included=2, outside=4))
        self.assertIn("范围外", str(blocks))
        self.assertNotIn("0001", str(blocks).replace(rows[0]["family"][:8].upper(), ""))
        self.assertNotIn("ccy", str(blocks))
        self.assertNotIn("not_a_test", str(blocks))

    def test_payload_binds_preview_and_final_stream_even_when_bypassed(self):
        body, s = self.prepare()
        for change in [
            dict(populationProof=None),
            dict(populationProof="0" * 64),
            dict(plan=plan(asOf="2026-11-29")),
        ]:
            with self.assertRaises(ValueError):
                self.call("submit", **(body | change))
        # The worker must verify actual stream counts independently from the web client.
        cfg = quality._material(self.service, self.project, body)
        with self.service.db() as db:
            fingerprint = quality._review(db, self.project, body, cfg)
        wrong = pop.proof(s | dict(included=999))
        body.update(populationProof=wrong, digest=quality.bind(fingerprint, wrong))
        failed = self.finish(self.call("submit", **body)["id"])
        self.assertEqual(failed["state"], "failed")
        self.assertNotIn("population", failed.get("summary") or {})
        self.assertFalse((self.root / self.project / "quality" / (failed["id"] + ".sqlite3")).exists())

    # The approved population applies on all later executions.
    def test_pinned_rulebook_dynamic_day_and_version_proof(self):
        d = self.base()
        stale = self.confirmed(d)
        d["plan"]["population"] = dict(
            mode="select", field="起息日", format="date", groups=[group("机构号", "0101", "0102")]
        )
        with self.assertRaisesRegex(ValueError, "预检|确认"):
            self.op("submit", **stale)
        published = self.op("submit", **self.confirmed(d))
        material = self.exercise()
        valid = self.pin(published, "2026-01-03")
        bad = self.call("check", book=self.pin(published), source=material)
        self.assertEqual(bad["population"]["outside"], 60)
        self.assertEqual(bad["digest"], "")
        pre = self.call("check", book=valid, source=material)
        self.assertEqual(pre["population"]["included"], 30)
        plan = self.op("use", book=valid)["plan"]
        stripped = deepcopy(plan)
        stripped.pop("population")
        with self.assertRaisesRegex(ValueError, "不一致"):
            self.call("check", book=valid, source=material, plan=stripped)
        run = self.execute(
            dict(
                source=material,
                book=valid,
                plan=plan,
                confirmed=True,
                digest=pre["digest"],
                populationProof=pre["populationProof"],
            )
        )
        self.assertEqual(run["config"]["book"]["day"], "2026-01-03")
        self.assertEqual(run["summary"]["population"]["outside"], 30)
        from . import folio_evidence

        with self.service.db() as db:
            caption, _ = folio_evidence.rule_coverage(
                db,
                self.project,
                [dict(kind="rulebook", id=published["id"]), dict(kind="compliance", id=run["id"])],
            )
            self.assertIn("实际参检 30 行，范围外 30 行", caption)
        self.assertTrue(all(x["checked"] + x["skipped"] == 30 for x in run["summary"]["counts"]))
        with self.op("word", id=published["id"]).stream as x, zipfile.ZipFile(x) as z:
            xml = z.read("word/document.xml").decode()
            self.assertIn("随执行报告日", xml)
            self.assertIn("0101、0102", xml)
        with self.op("excel", id=published["id"]).stream as x:
            book = mapping_excel.read_workbook("发文.xlsx", base64.b64encode(x.read()).decode())
            self.assertIn("随执行报告日", str(book))
        d["plan"]["population"]["asOf"] = "2026-01-03"
        with self.assertRaisesRegex(ValueError, "执行时"):
            self.confirmed(d)

    def test_locked_retest_excludes_prior_anomaly_and_loses_key_coverage(self):
        first = self.execute(self.prepare()[0])
        fixed = GOOD.replace(
            "200,20261130,0002,CNY,abc", "200,20261129,0002,CNY,abc\n400,20261130,0002,CNY,0"
        )
        with self.assertRaisesRegex(ValueError, "必须沿用"):
            self.prepare(fixed, parent=first["id"], plan=plan(asOf="2026-11-29"))
        body, result = self.prepare(fixed, parent=first["id"])
        self.assertEqual(result["included"], 2)
        second = self.execute(body)
        self.assertEqual(second["summary"]["coverage"]["covered"], False)
        self.assertEqual(second["summary"]["changes"].get("缺行"), 1)
        self.assertEqual(second["issues"], 0)
        self.assertNotEqual(second["tickets"][0]["status"], "已关闭")
        with self.assertRaises(ValueError):
            test_quality.Quality.close(self, second)

    def test_validation_without_implicit_code_or_date_conversion(self):
        headers = ["id", "asof", "org", "ccy"]
        for v in [
            dict(mode="sql"),
            dict(mode="select"),
            sample(format="AMBIG"),
            sample(asOf="2026-02-29"),
            sample(groups=[group("org", " A")]),
            sample(groups=[group("org", 1)]),
            sample(groups=[group("org", "1", "1")]),
            sample(groups=[group("missing", "1")]),
            sample(groups=[group("org", "1"), group("org", "2")]),
            sample(groups=[group("asof", "1")]),
            sample(groups=[group("org", "2", require=1)]),
            sample(asOf=[]),
            sample(groups=[], field=""),
            sample(predicate="any"),
            sample(groups=[group("org", *(str(i) for i in range(5001)))]),
        ]:
            with self.subTest(v=str(v)[:60]), self.assertRaises(ValueError):
                pop.normalize(v, headers)
        for d in ("2026113", "2026-11-30", "20260229", " 20261130", "20261130 ", "2026W011", "2026０１０１"):
            self.assertEqual(pop.date(d, "date8"), "")
        self.assertEqual(pop.date("20240229", "date8"), "2024-02-29")
        self.assertEqual(pop.date("2024-02-29", "date"), "2024-02-29")
        self.assertFalse(self.prepare(GOOD.replace("0002", "2"))[0]["digest"])
        self.assertFalse(self.prepare(GOOD.replace("0001", " 0001"))[0]["digest"])
        with self.assertRaisesRegex(ValueError, "报告日"):
            self.prepare(plan=plan(asOf=""))

    # Bulk retest uses the exact same approved scope.
    def test_portfolio_retest_binds_day_and_cannot_fix_by_changing_population(self):
        from . import test_reruns

        bulk = test_reruns.Reruns()
        bulk.p, bulk.s = self.project, self.service
        first = self.execute(self.prepare()[0])
        key = first["config"]["source"]["id"]
        clean = self.source(GOOD.replace("abc", "1"))
        ready = bulk.prepare([first], {key: clean["id"]})
        job = bulk.wait(bulk.call("submit", **ready))
        self.assertEqual(job["state"], "completed")
        step = job["steps"][0]
        self.assertEqual(step["date"], "2026-11-30")
        detail = self.finish(step["child"])
        self.assertEqual(detail["summary"]["population"]["included"], 2)
        self.assertEqual(detail["issues"], 0)
        other = self.source(GOOD.replace("0002", "0003"))
        job = bulk.wait(bulk.call("submit", **bulk.prepare([detail], {clean["id"]: other["id"]})))
        self.assertNotEqual(job["state"], "completed")
        self.assertFalse(job["steps"][0]["child"])
        self.assertIn("送测范围不符", str(job))
        second = self.execute(
            self.prepare(GOOD.replace("20261130", "20261031"), plan=plan(asOf="2026-10-31"))[0]
        )
        with self.assertRaisesRegex(ValueError, "报告日期"):
            bulk.prepare([second, detail], {clean["id"]: other["id"]})

    def test_org_table_import_keeps_report_day_and_accepts_five_thousand_codes(self):
        rows = ["机构号,报告日"]
        rows += [f"{n:04d},20261130" for n in range(1, 5001)]
        rows.append("9001,20261129")
        source = self.source("\n".join(rows) + "\n")
        heads = self.call("scopeHeads", source=source)
        self.assertEqual(heads["headers"], ["机构号", "报告日"])
        loaded = self.call(
            "scopeCodes",
            source=source,
            field="机构号",
            dateField="报告日",
            format="date8",
            asOf="2026-11-30",
        )
        self.assertEqual(loaded["count"], 5000)
        self.assertEqual(loaded["codes"][0], "0001")
        self.assertEqual(loaded["codes"][-1], "5000")
        self.assertEqual(loaded["asOf"], "2026-11-30")
        self.assertNotIn("9001", loaded["codes"])
        wide = pop.normalize(
            dict(mode="select", field="", format="date8", asOf="", groups=[group("org", *loaded["codes"])]),
            ["id", "asof", "org", "ccy", "amt"],
        )
        self.assertEqual(len(wide["groups"][0]["codes"]), 5000)
        with self.assertRaisesRegex(ValueError, "5000"):
            pop.normalize(
                dict(
                    mode="select",
                    field="",
                    format="date8",
                    asOf="",
                    groups=[group("org", *[f"{n:04d}" for n in range(1, 5002)])],
                ),
                ["id", "asof", "org", "ccy", "amt"],
            )
        with self.assertRaisesRegex(ValueError, "报告日"):
            self.call("scopeCodes", source=source, field="机构号", dateField="报告日", format="date8", asOf="")
        dashed = self.source("机构号,报告日\n0001,2026-11-30\n0002,2026-11-29\n")
        picked = self.call(
            "scopeCodes",
            source=dashed,
            field="机构号",
            dateField="报告日",
            format="date",
            asOf="2026-11-30",
        )
        self.assertEqual(picked["codes"], ["0001"])
        self.assertEqual(picked["asOf"], "2026-11-30")

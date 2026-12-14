"""Bulk QA inspection must find movement hidden from both quality checks and grouped sums."""

from __future__ import annotations
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile
from . import compose_practice as p, mapping_store, quality_members as movement, team, workbench
from . import test_quality_members as members, test_quality_trace as cases, test_quality as qa


def scope(keys=None):
    return qa.config(
        qa.rule("range", "principal", "0|3000", id="QA-L01", message="演练本金区间"),
        qa.rule("range", "loan_count", "0|12", id="QA-L02", message="演练借据笔数区间"),
        qa.rule("nonnegative", "principal", id="QA-L03", message="演练非负检查"),
        keys=["org_id", "customer", "as_of", "ccy"] if keys is None else keys,
    )


def prepare(w, change=members.hidden, plan=None):
    mapping_store.save(w.service, w.project, p.workbook(), 0, "核实两轮变动")
    before = cases.compose(w.service, w.project)
    first = w.start(dict(id=before["id"]), plan or scope())
    after = cases.compose(w.service, w.project, inputs=members.inputs(change))
    return first, after


def exercise(w, change=members.hidden, plan=None):
    a, b = prepare(w, change, plan)
    return w.start(dict(id=b["id"]), parent=a["id"])


def seed(folder):
    root = Path(folder)
    if any(root.iterdir()):
        raise ValueError("仅供空白测试环境使用")
    svc = workbench.Workbench(root)
    try:
        w = qa.Quality()
        w.service = svc
        w.project = svc.projects()[0]["id"]
        exercise(w)
    finally:
        svc.workers.shutdown()


class Sweep(TestCase):
    setUp = qa.Quality.setUp
    start = qa.Quality.start
    prepare = qa.Quality.prepare
    call = qa.Quality.call
    finish = qa.Quality.finish
    source = qa.Quality.source

    def test_zero_to_zero_reports_one_hidden_change_on_four_keys_and_two_outputs(self):
        r = exercise(self)
        self.assertEqual(r["issues"], 0)
        self.assertFalse(r["tickets"])
        self.assertFalse(r["summary"]["changes"])
        audit = r["summary"]["sweep"]
        self.assertEqual(
            (audit["pairs"], audit["checked"], audit["changes"], audit["affected"]), (4, 8, 1, 1)
        )
        self.assertEqual(audit["counts"], dict(same=1, stable=1, quiet=1, offset=1, moved=0, held=0))
        self.assertEqual(audit["targets"]["principal"]["rule"], "QA-L01")
        self.assertEqual(audit["targets"]["loan_count"]["changes"], 0)
        data = self.call("sweepRows", id=r["id"], filter="quiet", query="0001", target="principal")
        self.assertEqual(data["total"], 1)
        args = dict(id=r["id"], composition=data["items"][0]["id"])
        proof = self.call("traceRow", **args)
        self.assertEqual([proof[k]["outcome"] for k in movement.SIDES], ["已检查 · 未命中"] * 2)
        self.assertEqual(proof["rule"]["id"], "QA-L01")
        changes = self.call("traceMoves", **args, target="principal", stamp=proof["stamp"])
        self.assertEqual(changes["offset"], "125")
        self.assertEqual({v["keys"][1] for v in changes["items"]}, {"K01", "K02"})
        self.assertFalse(self.call("rows", id=r["id"])["total"])
        self.assertEqual(self.call("sweepRows", id=r["id"], target="loan_count")["total"], 0)
        with self.call("download", id=r["id"], confirmed=True).stream as f, ZipFile(f) as z:
            text = z.read("两轮组成核对.csv").decode("utf-8-sig")
            self.assertEqual(len(text.splitlines()), 2)
            self.assertIn("QA-L01", text)
            self.assertIn("各路小计也未变", text)
            self.assertNotIn("K01", text)

    # A change identifier can only open the recorded tested field of this particular run.
    def test_no_client_override_or_arbitrary_qa_line(self):
        r = exercise(self)
        reader = team.Principal("r", "只读", False, {self.project: "reader"})
        args = dict(id=r["id"], composition=1)
        self.assertEqual(self.call("traceRow", reader, **args)["key"][1], "0001")
        self.assertEqual(self.call("sweepRows", reader, id=r["id"])["total"], 1)
        for extra in (
            dict(composition=True),
            dict(composition=0),
            dict(composition=2),
            dict(composition="1"),
            dict(condition="QA-L01"),
            dict(line=2),
            dict(hit=1),
            dict(parent="x"),
            dict(source="other"),
            dict(rule="QA-L02"),
            dict(field="loan_count"),
            dict(side="previous"),
            dict(id=r["parent"]),
        ):
            with self.subTest(params=extra), self.assertRaises(ValueError):
                self.call("traceRow", **(args | extra))
        for params in [
            dict(page=False),
            dict(page=0),
            dict(query="a\nb"),
            dict(filter="bad"),
            dict(target="org_id"),
        ]:
            with self.subTest(params=params), self.assertRaises(ValueError):
                self.call("sweepRows", id=r["id"], **params)
        for op in ("traceRow", "sweepRows"):
            with self.assertRaises(team.Denied):
                self.call(op, reader, project=self.other, **args)
        with self.assertRaises(ValueError):
            self.call("inspect", **args)
        with self.assertRaises(ValueError):
            self.call("sweepRows", id=r["parent"])

    def test_moved_counts_per_target_dedup_rules_and_reordered_keys(self):
        r = exercise(self, members.switch, scope(["ccy", "customer", "as_of", "org_id"]))
        a = r["summary"]["sweep"]
        self.assertEqual((a["affected"], a["checked"], a["changes"], a["counts"]["moved"]), (1, 8, 2, 2))
        items = self.call("sweepRows", id=r["id"], filter="moved")["items"]
        self.assertEqual({i["field"] for i in items}, {"principal", "loan_count"})
        for item in items:
            proof = self.call("traceRow", id=r["id"], composition=item["id"])
            self.assertEqual(proof["key"], ["CNY", "0001", p.DAY, "001"])
            data = self.call(
                "traceMoves", id=r["id"], composition=item["id"], stamp=proof["stamp"], target=item["field"]
            )
            for field in ("changed", "offset", "net", "counts"):
                self.assertEqual(data[field], item[field])

    def test_order_alone_does_not_count_as_change(self):
        def reorder(data):
            for i in (0, 2, 3):
                data[i].reverse()

        r = exercise(self, reorder)
        self.assertEqual(r["summary"]["sweep"]["checked"], 8)
        self.assertEqual(r["summary"]["sweep"]["changes"], 0)
        self.assertFalse(self.call("sweepRows", id=r["id"])["items"])

    def test_spelling_only_change_keeps_raw_evidence_but_zero_monetary_offset(self):
        def spell(data):
            data[3][0][-1] = "01000.77"

        r = exercise(self, spell)
        rows = self.call("sweepRows", id=r["id"], filter="stable")
        self.assertEqual(rows["total"], 1)
        a = rows["items"][0]
        self.assertEqual(a["counts"]["原文变化"], 1)
        self.assertEqual(a["offset"], "0")
        self.assertNotIn("offset", a["flags"])

    def test_removed_key_not_scored_as_movement_or_pass(self):
        def remove(data):
            data[0].pop(3)
            members.hidden(data)

        r = exercise(self, remove)
        a = r["summary"]["sweep"]
        self.assertEqual((a["checked"], a["pairs"], a["changes"]), (6, 3, 1))
        self.assertFalse(r["summary"]["coverage"]["covered"])
        self.assertEqual(r["summary"]["coverage"]["priorRows"], 4)

    def test_held_never_appears_as_checked_or_comparable(self):
        with patch.object(movement, "CAP", 5):
            r = exercise(self)
        a = r["summary"]["sweep"]
        self.assertEqual((a["checked"], a["pairs"], a["changes"], a["counts"]["held"]), (6, 4, 0, 2))
        self.assertEqual(a["affected"], 0)
        results = self.call("sweepRows", id=r["id"], filter="held")
        self.assertEqual(results["total"], 2)
        for item in results["items"]:
            self.assertIn("超过", item["reason"])
            self.assertEqual(item["flags"], ["held"])
            with self.assertRaisesRegex(ValueError, "超出核对范围"):
                self.call("traceRow", id=r["id"], composition=item["id"])

    def test_incompatible_plan_still_reports_ordinary_quality_evidence(self):
        r = exercise(self, plan=scope(["customer", "ccy"]))
        self.assertIn("主键列不同", r["summary"]["sweep"]["reason"])
        self.assertEqual(r["rows"], 4)
        with self.assertRaises(ValueError):
            self.call("sweepRows", id=r["id"])

    def test_manual_prior_does_not_gain_lineage_by_matching_file_bytes(self):
        mapping_store.save(self.service, self.project, p.workbook(), 0, "原样上传演练")
        before = cases.compose(self.service, self.project)
        with self.service.db() as db:
            doc = qa.materials.get(db, self.project, before["id"])
        raw = qa.materials.verify(self.service, self.project, doc).read_bytes()
        first = self.start(self.source(raw.decode("utf-8")), scope())
        last = cases.compose(self.service, self.project, inputs=members.inputs(members.hidden))
        r = self.start(dict(id=last["id"]), parent=first["id"])
        self.assertIn("上轮", r["summary"]["sweep"]["reason"])
        self.assertEqual(r["issues"], 0)

    def test_cannot_use_retest_to_mix_project_and_practice(self):
        first, _ = prepare(self)
        out = cases.compose(
            self.service,
            self.project,
            inputs=[p.csv_bytes([p.COLUMNS[i], *p.stress_rows(i, 3)]) for i in range(5)],
        )
        with self.assertRaisesRegex(ValueError, "不可混用"):
            self.prepare(dict(id=out["id"]), parent=first["id"])

    def test_missing_raw_file_blocks_extra_verification_not_primary_check(self):
        import hashlib

        first, last = prepare(self)
        data = members.inputs(members.hidden)[2]
        path = self.root / self.project / "inputs" / hashlib.sha256(data).hexdigest()
        self.assertEqual(path.read_bytes(), data)
        path.write_bytes(bytes(len(data)))
        r = self.start(dict(id=last["id"]), parent=first["id"])
        self.assertIn("校验值", r["summary"]["sweep"]["reason"])
        self.assertEqual(r["issues"], 0)
        self.assertEqual(r["rows"], 4)
        with self.assertRaises(ValueError):
            self.call("sweepRows", id=r["id"])

    def test_cancellation_cannot_publish_partial_results(self):
        from . import batches, quality_sweep

        first, last = prepare(self)
        with patch.object(quality_sweep, "delta", side_effect=batches.Cancelled):
            t = self.call("submit", **self.prepare(dict(id=last["id"]), parent=first["id"]))
            r = self.finish(t["id"])
        self.assertEqual(r["state"], "cancelled")
        folder = self.root / self.project / "quality"
        self.assertFalse(list(folder.glob(t["id"] + ".*")))
        with self.assertRaises(ValueError):
            self.call("sweepRows", id=t["id"])

    def test_pagination_by_immutable_record_and_case_insensitive_search(self):
        mapping_store.save(self.service, self.project, p.workbook(), 0, "分页")

        def data(i, change):
            rows = list(p.stress_rows(i, 31))
            if i == 2 and change:
                for row in rows:
                    row[-1] = "22601" if row[-2].endswith("-0") else "7702"
            return p.csv_bytes([p.COLUMNS[i], *rows])

        parent = ""
        for edited in (False, True):
            out = cases.compose(self.service, self.project, inputs=[data(i, edited) for i in range(5)])
            r = self.start(dict(id=out["id"]), None if parent else scope(), parent)
            parent = r["id"]
        self.assertEqual(r["summary"]["sweep"]["checked"], 62)
        a, b = (self.call("sweepRows", id=parent, page=i, filter="offset", query="cny") for i in (1, 2))
        self.assertEqual((a["total"], len(a["items"]), len(b["items"])), (31, 25, 6))
        self.assertEqual(len({v["id"] for v in a["items"] + b["items"]}), 31)
        item = self.call("sweepRows", id=parent, query="0000000030")["items"][0]
        self.assertEqual(item["id"], b["items"][-1]["id"])
        self.assertEqual(self.call("traceRow", id=parent, composition=item["id"])["key"][1], "0000000030")

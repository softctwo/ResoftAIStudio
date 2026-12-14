"""Compare actual raw, filtered contributions across two complete QA and ETL revisions."""

from __future__ import annotations

from base64 import b64encode
from io import BytesIO
from pathlib import Path
from unittest import TestCase
from zipfile import ZipFile

from . import compose_practice as p, mapping_excel, mapping_store, quality_members as m, team, workbench
from . import test_quality as qa, test_quality_trace as t


def hidden(samples):
    # Same six IDs and three channel totals. Two CREDIT loan principals differ by 125 CNY.
    credit = samples[2]
    credit[0][-1], credit[1][-1] = "22601", "7702"
    credit[0], credit[1] = credit[1], credit[0]


def switch(samples):
    # Two IDs change source, two are single-sided, one has a different numeric spelling.
    samples[2][1][-2] = "K04"
    samples[3][1][-2] = "K02"
    samples[3][0][-1] = "01000.77"
    samples[4][0][-2] = "00991"


def inputs(change=None):
    data = p.samples()
    if change:
        change(data)
    return [p.csv_bytes([head, *rows]) for head, rows in zip(p.COLUMNS, data, strict=True)]


def exercise(w, change=hidden, target="principal", *, book=None):
    mapping_store.save(w.service, w.project, book or p.workbook(), 0, "合成逐笔核对")
    first = t.compose(w.service, w.project)
    last = t.compose(w.service, w.project, inputs=inputs(change))
    limit = "0|1900" if target == "principal" else "0|5"
    plan = qa.config(
        qa.rule("range", target, limit, id="CHK-07", message="检查超过测试阈值的借据组成（合成演练）"),
        keys=first["etlKeys"],
    )
    prior = w.start(dict(id=first["id"]), plan)
    return w.start(dict(id=last["id"]), parent=prior["id"])


def seed(folder):
    root = Path(folder)
    if any(root.iterdir()):
        raise ValueError("仅用于临时空白目录")
    svc = workbench.Workbench(root)
    try:
        w = qa.Quality()
        w.service = svc
        w.project = svc.projects()[0]["id"]
        exercise(w)
        exercise2 = svc.new_project("跨系统核对")["id"]
        w.project = exercise2
        exercise(w, switch)
    finally:
        svc.workers.shutdown()


class Members(TestCase):
    setUp = t.Trace.setUp
    prepare = t.Trace.prepare
    finish = t.Trace.finish
    start = t.Trace.start
    call = t.Trace.call
    row = t.Trace.row
    source = t.Trace.source
    composed = t.Trace.composed

    def request(self, run, target="principal"):
        request = dict(id=run["id"], hit=self.row(run)["id"])
        proof = self.call("traceRow", **request)
        return request | dict(stamp=proof["stamp"], target=target), proof

    def test_full_totals_hide_a_same_source_offset_and_row_reordering(self):
        args, trace = self.request(exercise(self))
        self.assertEqual(trace["fields"][0]["changes"], [])
        self.assertFalse(trace["pairing"]["principal"])
        d = self.call("traceMoves", **args)
        self.assertEqual(d["totals"], ["2002.00", "2002.00"])
        self.assertEqual((d["paired"], d["changed"], d["total"]), (6, 2, 2))
        self.assertEqual(
            [d[k] for k in ("positive", "negative", "offset", "net")], ["125", "-125", "125", "0"]
        )
        self.assertEqual(
            [(r["keys"][1], r["previous"]["line"], r["current"]["line"], r["change"]) for r in d["items"]],
            [("K01", 2, 3, "125"), ("K02", 3, 2, "-125")],
        )
        self.assertEqual(d["counts"]["未变"], 4)
        self.assertEqual(d["counts"]["贡献变化"], 2)
        self.assertNotIn("loan_count", str(d))
        self.assertEqual(d["refs"][0]["totals"], ["303.03"] * 2)
        self.assertEqual(d["items"][1]["current"]["raw"], "7702")
        d2 = self.call("traceMoves", **args, query="k02", ref=2)
        self.assertEqual(d["comparison"], d2["comparison"])
        self.assertEqual([x["change"] for x in d2["items"]], ["-125"])
        self.assertEqual(d2["offset"], "125")

    def test_same_group_switch_is_distinct_from_single_sided_keys_or_new_spelling(self):
        args, _ = self.request(exercise(self, switch))
        d = self.call("traceMoves", **args)
        self.assertEqual(
            d["counts"], {"贡献变化": 0, "同键换源": 2, "仅本轮": 1, "仅上轮": 1, "原文变化": 1, "未变": 2}
        )
        self.assertEqual(d["offset"], "306.19")
        self.assertEqual(
            [d[k] for k in ("matchedOffset", "matchedNet", "added", "removed")],
            ["56.18", "0", "250.01", "-250.01"],
        )
        self.assertEqual(d["net"], "0")
        by_id = {r["keys"][1]: r for r in d["items"]}
        self.assertEqual(by_id["K02"]["previous"]["ref"], 2)
        self.assertEqual(by_id["K02"]["current"]["ref"], 4)
        self.assertEqual(by_id["K02"]["change"], "56.18")
        self.assertIsNone(by_id["00991"]["previous"])
        self.assertIsNone(by_id["K05"]["current"])
        self.assertEqual(by_id["K03"]["change"], "0")
        for ref in (2, 4):
            r = self.call("traceMoves", **args, ref=ref, filter="同键换源")
            self.assertEqual(r["total"], 2)
            self.assertEqual(r["comparison"], d["comparison"])
        x = self.call("traceMoves", **args, filter="全部")
        self.assertEqual(x["total"], 7)

    def test_no_link_between_systems_without_an_explicit_cohort(self):
        book = p.workbook()
        for s in book["sheets"]:
            if s["name"] == "取数来源":
                for r in s["rows"][1:]:
                    r[-2] = ""
        args, _ = self.request(exercise(self, switch, book=book))
        d = self.call("traceMoves", **args)
        self.assertEqual(d["counts"]["同键换源"], 0)
        self.assertEqual(d["counts"]["仅本轮"], 3)
        self.assertEqual(d["counts"]["仅上轮"], 3)
        self.assertFalse(any(r["group"] for r in d["items"]))

    def test_count_reconciles_by_unique_loan_key_not_amount_and_includes_zero_move(self):
        args, _ = self.request(exercise(self, switch, "loan_count"), "loan_count")
        d = self.call("traceMoves", **args)
        self.assertEqual(d["unit"], "笔")
        self.assertEqual(d["counts"]["同键换源"], 2)
        self.assertEqual(d["counts"]["原文变化"], 0)
        self.assertEqual(d["offset"], "1")
        self.assertEqual(d["net"], "0")
        self.assertEqual(d["totals"], ["6", "6"])
        self.assertNotIn("1000.77", str(d))
        self.assertTrue(any(row["change"] == "0" for row in d["items"]))

    def test_unchanged_key_and_missing_channel(self):
        run = self.composed()
        final = self.composed(parent=run["id"])
        args = dict(id=final["id"], hit=self.row(final, q="0002")["id"])
        trace = self.call("traceRow", **args)
        d = self.call("traceMoves", **args, stamp=trace["stamp"], target="principal")
        self.assertEqual(d["total"], 0)
        self.assertEqual(d["paired"], 2)
        self.assertEqual(d["refs"][1]["states"], ["无明细按零"] * 2)
        self.assertEqual(d["refs"][1]["counts"], [0, 0])
        self.assertEqual(d["refs"][1]["totals"], ["0", "0"])

    def test_internal_whole_file_always_checks_permissions_and_both_digests(self):
        args, proof = self.request(exercise(self))
        reader = team.Principal("r", "只读", False, {self.project: "reader"})
        tester = team.Principal("t", "经办", False, {self.project: "tester"})
        d = self.call("traceMoves", reader, **args, query="K02")
        full = args | dict(confirmed=True, comparison=d["comparison"])
        with self.assertRaises(team.Denied):
            self.call("traceMovesFile", reader, **full)
        with self.assertRaises(team.Denied):
            self.call("traceMoves", reader, project=self.other, **args)
        for value in [dict(confirmed=False), dict(comparison="x"), dict(stamp="x")]:
            with self.subTest(override=value), self.assertRaises(ValueError):
                self.call("traceMovesFile", tester, **(full | value))
        file = self.call("traceMovesFile", tester, **full)
        with file.stream as f:
            data = f.read()
        with ZipFile(BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            for name in z.namelist():
                if name.startswith("xl/worksheets/"):
                    self.assertNotIn(b"<f>", z.read(name))
        sheets = {
            s["name"]: s["rows"]
            for s in mapping_excel.read_workbook(file.filename, b64encode(data).decode())["sheets"]
        }
        self.assertEqual(list(sheets), ["核对范围", "来源勾稽", "逐笔对照", "核实清单", "归档证据"])
        self.assertEqual(len(sheets["逐笔对照"]), 7)
        self.assertIn("K06", str(sheets["逐笔对照"]))
        self.assertIn("业务核算岗", str(sheets["核实清单"]))
        self.assertNotIn("K01", str(sheets["核实清单"]))
        self.assertIn(d["comparison"], str(sheets["核对范围"]))
        self.assertIn(proof["previous"]["fileSha"], str(sheets["归档证据"]))
        sha = d["refs"][0]["sources"][0]["sha"]
        path = self.service.root / self.project / "inputs" / sha
        path.write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.call("traceMovesFile", tester, **full)

    def test_reject_unbound_rule_material_wrong_target_and_unreviewed_stamp(self):
        args, _ = self.request(exercise(self))
        for bad in (
            dict(target="loan_count"),
            dict(target=None),
            dict(parent="a"),
            dict(field="new"),
            dict(material="x"),
            dict(stamp=""),
            dict(ref=9999),
            dict(ref=True),
            dict(page=False),
            dict(page=2),
            dict(filter="额外"),
            dict(query="a\nb"),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.call("traceMoves", **(args | bad))

    def test_one_sided_selection_cannot_compare(self):
        args, proof = self.request(self.composed())
        self.assertTrue(proof["pairing"]["principal"])
        with self.assertRaisesRegex(ValueError, "两轮"):
            self.call("traceMoves", **args)

    def test_paging_and_whole_summary(self):
        def expand(data):
            key = data[2][0][:4]
            for i in range(60):
                data[2].append([*key, str(i).zfill(5), "1"])

        args, _ = self.request(exercise(self, expand))
        pages = [self.call("traceMoves", **args, page=i) for i in [1, 2, 3]]
        self.assertEqual([len(p["items"]) for p in pages], [25, 25, 10])
        self.assertEqual(len({p["comparison"] for p in pages}), 1)
        self.assertEqual(len({tuple(row["keys"]) for x in pages for row in x["items"]}), 60)
        self.assertEqual(pages[2]["net"], "0.6")

    # Security, scope and precision cases share the same two-round sandbox.
    def test_advice_only_ranks_derived_categories_over_local_interface(self):
        from . import local_model
        from unittest.mock import patch

        args, _ = self.request(exercise(self, switch))
        before = self.call("traceMoves", **args)
        args.update(comparison=before["comparison"])
        tester = team.Principal("t", "测试", False, {self.project: "tester"})
        reader = team.Principal("r", "只读", False, {self.project: "reader"})
        with (
            patch.object(local_model, "_generate", return_value=dict(first="仅本轮")) as spy,
            patch.object(local_model, "status", return_value=dict(model="local")),
        ):
            with self.assertRaises(team.Denied):
                self.call("traceOrder", reader, **args)
            with self.assertRaisesRegex(ValueError, "重新核实"):
                self.call("traceOrder", tester, **(args | dict(comparison="invalid")))
            self.assertEqual(spy.call_count, 0)
            ranked = self.call("traceOrder", tester, **args)
            self.assertEqual(spy.call_count, 1)
            self.assertEqual(
                spy.call_args.args[1],
                {"各类核对项数": {"同键换源": 2, "仅上轮": 1, "仅本轮": 1, "原文变化": 1}},
            )
            self.assertEqual(ranked["items"][0]["category"], "仅本轮")
            self.assertEqual(ranked["comparison"], before["comparison"])
        with patch.object(local_model, "_generate", return_value=dict(first="伪造定责")):
            review = self.call("traceOrder", tester, **args)
            self.assertTrue(review["warning"])
            self.assertEqual(review["items"], before["checklist"])
        self.assertEqual(
            self.call("traceMoves", id=args["id"], hit=args["hit"], target="principal", stamp=args["stamp"]),
            before,
        )

    def test_more_than_one_contribution_from_one_lane_cannot_switch_by_guess(self):
        terms = [
            dict(group="G", lane=0, row=2, op="求和", identity=["id"]),
            dict(group="g", lane=1, row=3, op="求和", identity=["id"]),
        ]
        self.assertEqual(m.scopes(terms), {2: "g", 3: "g"})
        terms.append(terms[1] | dict(row=4))
        self.assertEqual(m.scopes(terms), {2: "", 3: "", 4: ""})

    def test_scalar_spine_and_profile_deductions_preserve_their_own_grain(self):
        book = p.workbook()
        sheets = {s["name"]: s["rows"] for s in book["sheets"]}
        for idx in (0, 1):
            alias, system, table, _ = p.SOURCE[idx]
            sheets["源字段目录"].append([system, table, "deduct", "扣减本金", "DECIMAL(15,2)"])
            sheets["字段组成"].append([p.ID, "F07", alias, "deduct", "单值", "减", "元", "元", "核对扣减"])

        def create(values):
            sources = p.inputs()
            for i in (0, 1):
                data = [p.COLUMNS[i] + ["deduct"], *[r + [values[i]] for r in p.samples()[i]]]
                sources[i] = p.csv_bytes(data)
            return t.compose(self.service, self.project, inputs=sources)

        mapping_store.save(self.service, self.project, book, 0, "主表、属性和逐笔扣减")
        original = create(["1.01", "100.13"])
        first = self.start(
            dict(id=original["id"]), qa.config(qa.rule("blank", "principal"), keys=original["etlKeys"])
        )
        second = self.start(dict(id=create(["10.01", "91.13"])["id"]), parent=first["id"])
        args, _ = self.request(second)
        data = self.call("traceMoves", **args)
        self.assertEqual(data["totals"], ["1900.86", "1900.86"])
        self.assertEqual((data["paired"], data["offset"]), (8, "9"))
        self.assertEqual([r["change"] for r in data["items"]], ["-9", "9"])
        self.assertEqual([r["keys"] for r in data["items"]], [["001", "0001", p.DAY, "CNY"], ["001", "0001"]])
        self.assertEqual(data["items"][1]["previous"]["amount"], "-100.13")

    def test_blank_miss_propagates_without_imputing_an_output_differential(self):
        book = p.workbook()
        sheets = {s["name"]: s["rows"] for s in book["sheets"]}
        sheets["取数来源"][4][9] = "留空"
        for row in sheets["目标字段"][1:]:
            if row[1] in ("F07", "F08"):
                row[6] = "N"
        mapping_store.save(self.service, self.project, book, 0, "无小微贷时留空")
        original = t.compose(self.service, self.project)
        first = self.start(
            dict(id=original["id"]), qa.config(qa.rule("required", "principal"), keys=original["etlKeys"])
        )

        def add(data):
            data[3].append(["001", "0002", p.DAY, "CNY", "K10", "10.00"])

        revised = t.compose(self.service, self.project, inputs=inputs(add))
        second = self.start(dict(id=revised["id"]), parent=first["id"])
        selection = dict(id=second["id"], hit=self.row(second, q="0002")["id"])
        trace = self.call("traceRow", **selection)
        result = self.call("traceMoves", **selection, target="principal", stamp=trace["stamp"])
        self.assertFalse(result["full"])
        self.assertEqual(result["net"], "10")
        self.assertEqual(result["totals"], ["", "1715.61"])
        self.assertIsNone(result["refs"][1]["totals"][0])

    def test_stable_sort_clipping_and_caps(self):
        from unittest.mock import patch

        args, _ = self.request(exercise(self))
        with patch.object(m, "KEY_BYTES", 1), self.assertRaisesRegex(ValueError, "逐笔键值"):
            self.call("traceMoves", **args)
        with patch.object(m, "CAP", 5):
            args, proof = self.request(self.call("detail", id=args["id"]))
            self.assertIn("超过", proof["pairing"]["principal"])
            with self.assertRaisesRegex(ValueError, "超过"):
                self.call("traceMoves", **args)
        with patch.object(m, "CAP", 1):
            self.assertTrue(self.call("inspect", id=args["id"], hit=args["hit"])["previous"]["origin"])

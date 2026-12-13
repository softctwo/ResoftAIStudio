"""Counterexamples for offsetting amounts, non-monetary causes and changing evidence."""

from unittest import TestCase
from decimal import Decimal
from copy import deepcopy
from . import test_deltas, delta_math, delta_parts, delta_review, team

ETL = "系统加工逻辑"
HIST = "历史报送差错"
MANUAL = "人工调整"
LEDGER = "手工台账缺口"
DATA = "源数据质量"


def entry(part, name=ETL, n=None, **more):
    return (
        dict(
            anchor=part["anchor"],
            cause=name,
            value=part["target"] or "" if n is None else n,
            owner="项目甲",
            note="复核业务单据与原记录一致",
            receipt="工作底稿 01",
        )
        | more
    )


class Analysis(TestCase):
    row = test_deltas.Bridge.row

    def proof(self, rows, answers, raw=None, selected=(ETL,)):
        facts = dict(stamp="signed", run=dict(scheme="历史报送"), items=rows)
        parts = delta_parts.normalize(facts, raw or {}, delta_review.CAUSES)
        return delta_parts.analyze(
            facts, delta_math.compare(rows, answers), parts, selected, delta_review.CAUSES
        )

    def test_zero_net_across_keys_and_components_keeps_open_amounts(self):
        rows = [self.row("190", "90", "100"), self.row("30", "130", "-100", ref="b")]
        first = self.proof(rows, {})
        self.assertEqual(first["groups"][0]["amounts"]["openAbs"], "200")
        self.assertEqual(first["groups"][0]["amounts"]["net"], "0")
        answers = dict(a=dict(base="200"), b=dict(base="130"))
        pending = self.proof(rows, answers)
        self.assertEqual([v["target"] for v in pending["items"]], ["-10", "110", "-100"])
        self.assertEqual(pending["groups"][0]["amounts"]["gross"], "220")
        self.assertFalse(pending["complete"])
        a, p, b = pending["items"]
        partial = {p["id"]: [entry(p, HIST)], b["id"]: [entry(b, ETL, "-90")]}
        view = self.proof(rows, answers, partial, [ETL, HIST])
        self.assertEqual(view["remaining"], 2)
        self.assertEqual(
            view["groups"][0]["amounts"],
            dict(net="0", gross="220", open="-110", openAbs="110", gap="20", explained="110"),
        )
        partial[a["id"]] = [entry(a)]
        partial[b["id"]].append(entry(b, DATA, "-10"))
        complete = self.proof(rows, answers, partial, [ETL, HIST, DATA])
        self.assertTrue(complete["complete"])
        self.assertEqual(
            {v["name"]: v["net"] for v in complete["groups"][0]["causes"]},
            {ETL: "-100", DATA: "-10", HIST: "110"},
        )
        self.assertEqual(complete["groups"][0]["amounts"]["openAbs"], "0")

    # A split may itself contain offsets. Preserve gross and prove every sub-line.
    def test_split_offsets_must_have_owner_reference_notes_and_exact_amount(self):
        rows = [self.row("90071992547409931234567.0000000001", "90071992547409931234560", "7.0000000001")]
        answers = dict(a=dict(base=rows[0]["rv"], receipt="原凭据"))
        slot = self.proof(rows, answers)["items"][0]
        split = {
            slot["id"]: [entry(slot, ETL, "10.0000000001"), entry(slot, DATA, "-3", receipt="数据单 02")]
        }
        v = self.proof(rows, answers, split, [ETL, DATA])
        self.assertTrue(v["complete"])
        self.assertEqual(v["offset"], 1)
        self.assertEqual(v["items"][0]["gross"], "13.0000000001")
        for patch in [
            dict(value="10"),
            dict(value="0"),
            dict(note="取数错误"),
            dict(owner=""),
            dict(receipt=""),
            dict(cause=MANUAL),
        ]:
            change = deepcopy(split)
            change[slot["id"]][0].update(patch)
            self.assertFalse(self.proof(rows, answers, change, [ETL, DATA])["complete"])
        missing = self.proof(rows, answers, split, [ETL, HIST])
        self.assertEqual(missing["unused"], [HIST])
        self.assertFalse(missing["complete"])
        for wrong in ["1e1", "NaN", "-infinity", "=A10", "0.00000000000001", 123]:
            with self.assertRaises(ValueError):
                self.proof(rows, answers, {slot["id"]: [entry(slot, n=wrong)]})

    def test_changed_receipt_and_recalculation_stale_old_claims_even_if_gap_zero(self):
        rows = [self.row("105", "99", "6")]
        answers = dict(a=dict(base="102", before="101", receipt="单据-1"))
        pattern = self.proof(rows, answers)["items"]
        self.assertEqual([p["target"] for p in pattern], ["3", "1", "2"])
        causes = [ETL, HIST, MANUAL]
        pieces = {p["id"]: [entry(p, c)] for p, c in zip(pattern, causes, strict=True)}
        self.assertTrue(self.proof(rows, answers, pieces, causes)["complete"])
        answers["a"]["receipt"] = "单据-2"
        revised = self.proof(rows, answers, pieces, causes)
        self.assertEqual(revised["ready"], 0)
        self.assertTrue(all(v["stale"] for v in revised["items"]))
        self.assertEqual(revised["groups"][0]["amounts"]["openAbs"], "6")
        answers["a"]["before"] = ""
        moved = self.proof(rows, answers, pieces, causes)
        self.assertEqual(moved["orphaned"], ["a.manual"])
        self.assertFalse(moved["complete"])
        for bad in ("a.adj", "x.manual"):
            with self.assertRaisesRegex(ValueError, "范围"):
                self.proof(rows, answers, {bad: []})

    def test_non_amount_bilateral_and_ledger_coverage(self):
        rows = [
            self.row("0", "5", "-5"),
            self.row("1", None, None, ref="b"),
            self.row("20", "20", "0", ref="c"),
        ]
        rows[0]["changes"] = [{"field": "code"}]
        answers = dict(a=dict(base="0", ledger="5"), b=dict(base="1"), c=dict(base="20"))
        slots = self.proof(rows, answers)["items"]
        self.assertIn("账外", slots[0]["hint"])
        self.assertEqual([x["leg"] for x in slots], ["current", "other", "other", "other"])
        self.assertTrue(all(v["target"] is None for v in slots[1:]))
        lines = {x["id"]: [entry(x, LEDGER if i == 0 else DATA)] for i, x in enumerate(slots)}
        result = self.proof(rows, answers, lines, [LEDGER, DATA])
        self.assertTrue(result["complete"])
        self.assertEqual(result["groups"][0]["counts"]["other"], 3)
        lines[slots[2]["id"]][0]["value"] = "0"
        self.assertFalse(self.proof(rows, answers, lines, [LEDGER, DATA])["complete"])

    def test_no_cross_currency_or_cross_cell_totals(self):
        rows = [self.row("31", "20", "11"), self.row("100", "99", "1", ref="b", currency="USD")]
        answers = dict(a=dict(base="20"), b=dict(base="99"))
        slots = self.proof(rows, answers)["items"]
        pieces = {p["id"]: [entry(p)] for p in slots}
        self.assertEqual(
            [v["amounts"]["net"] for v in self.proof(rows, answers, pieces)["groups"]], ["11", "1"]
        )
        rows[1].update(currency="CNY", leftAddr="B5")
        group = self.proof(rows, answers, pieces)["groups"][0]
        self.assertTrue(all(v is None for v in group["amounts"].values()))
        self.assertIsNone(group["causes"][0]["gross"])

    def test_multi_currency_random_decompositions_and_reproduction(self):
        import random

        g = random.Random(91)
        rows = []
        answers = {}
        for i in range(300):
            a, b, c, d = [Decimal(g.randint(-(10**10), 10**10)) / 100 for _ in range(4)]
            rows.append(self.row(str(a), str(b), str(a - b), ref=str(i), currency="USD" if i % 2 else "CNY"))
            answers[str(i)] = dict(base=str(c), before=str(d))
        parts = self.proof(rows, answers)["items"]
        self.assertEqual(len(parts), 900)
        causes = {"current": ETL, "past": HIST, "manual": MANUAL}
        lines = {x["id"]: [entry(x, causes[x["leg"]])] for x in parts}
        result = self.proof(rows, answers, lines, list(causes.values()))
        self.assertTrue(result["complete"])
        for group in result["groups"]:
            target = sum(Decimal(r["delta"]) for r in rows if r["currency"] == group["currency"])
            self.assertEqual(Decimal(group["amounts"]["explained"]), target)
            self.assertEqual(sum(Decimal(r["net"]) for r in group["causes"]), target)
            self.assertEqual(group["amounts"]["openAbs"], "0")


class Flow(TestCase):
    setUp = test_deltas.Workflow.setUp
    call = test_deltas.Workflow.call
    start = test_deltas.Workflow.start
    source = test_deltas.Workflow.source
    upload = test_deltas.Workflow.upload
    config = test_deltas.Workflow.config
    done = test_deltas.Workflow.done
    again = test_deltas.Workflow.again
    confirm = test_deltas.Workflow.confirm
    items = test_deltas.Workflow.items
    op = test_deltas.Workflow.op
    scope = test_deltas.Workflow.scope
    work = test_deltas.Workflow.work
    req = test_deltas.Workflow.req
    send = test_deltas.Workflow.send
    sign = test_deltas.Workflow.sign
    check_documents = test_deltas.Workflow.check_documents

    def complete(self):
        body = self.work()
        body["form"]["allocations"] = {}
        proof = self.op("preview", **body)
        self.assertIn(ETL, proof["coverage"]["unused"])
        self.assertEqual(proof["coverage"]["remaining"], 3)
        body["form"]["allocations"] = {p["id"]: [entry(p)] for p in proof["coverage"]["items"]}
        return body

    def test_revisioned_breakdown_independent_signoff_retest_and_internal_files(self):
        import zipfile

        body = self.complete()
        verified = self.op("preview", self.maker, **body)
        self.assertTrue(verified["coverage"]["complete"])
        self.assertEqual(verified["coverage"]["groups"][0]["amounts"]["net"], "-5")
        saved = self.op("save", self.maker, **body)
        body.update(self.req(saved))
        old = body["form"].pop("allocations")
        with self.assertRaisesRegex(ValueError, "保留分段"):
            self.op("preview", self.maker, **body)
        body["form"]["allocations"] = old
        r = self.send(body, self.maker)
        self.assertEqual(r["state"], "待复核")
        with self.assertRaises(team.Denied):
            self.sign("approve", r, self.maker)
        r = self.sign("approve", r, self.reviewer)
        self.check_documents(r)
        for export, name, label in [
            ("excel", "xl/workbook.xml", "逐笔归因"),
            ("word", "word/document.xml", "逐笔归因与待核范围"),
        ]:
            with self.op(export, id=r["id"]).stream as f, zipfile.ZipFile(f) as z:
                self.assertIn(label, z.read(name).decode())
        after = self.again(self.run1, "k,100\nl,105\nm,55")
        r = self.sign("verify", r, self.reviewer, retest=after["id"], sha=after["sha"])
        self.assertEqual(r["state"], "已验证")
        detail = self.op("detail", id=r["id"])
        self.assertEqual(detail["proof"]["coverage"], verified["coverage"])

    def test_wrong_total_stale_key_and_high_risk_text_cannot_slide_through(self):
        b = self.complete()
        raw = b["form"]["allocations"]
        line = next(iter(raw.values()))[0]
        line["note"] = "口径调整可能为满足考核，待调取记录核实"
        calc = self.op("preview", **b)
        self.assertTrue(calc["high"])
        self.assertTrue(calc["missing"])
        line["note"] = "按产品联调记录逐笔定位"
        line["value"] = "-9999"
        calc = self.op("preview", **b)
        self.assertEqual(calc["coverage"]["remaining"], 1)
        with self.assertRaisesRegex(ValueError, "待核实"):
            self.send(b)
        line["anchor"] = "1" * 64
        self.assertTrue(self.op("preview", **b)["coverage"]["items"][0]["stale"])
        with self.assertRaisesRegex(ValueError, "失效"):
            self.op("partSheet", **b)

    # The template binds both the row evidence and the whole set of existing claims.
    def test_excel_append_signed_part_sort_and_arbitrary_edits(self):
        import base64
        from . import mapping_excel

        b = self.work()
        b["form"]["allocations"] = {}
        with self.op("partSheet", self.maker, **b).stream as f:
            tabs = mapping_excel.read_workbook("t.xlsx", base64.b64encode(f.read()).decode())["sheets"]
        self.assertEqual(len(tabs), 2)

        def check(t):
            raw = base64.b64encode(mapping_excel.write_workbook(t)).decode()
            return self.op("partCheck", self.maker, **b, data=raw)

        self.assertFalse(check(tabs)["changed"])
        rows = tabs[0]["rows"]
        for i, row in enumerate(rows[1:], 1):
            row[7:12] = [ETL, row[4], "实施乙", "证据 0" + str(i), "已复核取数口径与差额"]
        one = rows[1]
        first = Decimal(one[8])
        one[8] = str(first - abs(first) - 1)
        rows.append(one[:])
        rows[-1][8] = str(abs(first) + 1)
        rows[-1][10] = "证据 04"
        rows[1:] = reversed(rows[1:])
        accepted = check(tabs)
        self.assertEqual(len(accepted["changed"]), 3)
        self.assertEqual(sum(map(len, accepted["allocations"].values())), 4)
        for col, v in [(1, "另一个键"), (4, "10"), (6, "手写提示"), (7, MANUAL), (10, ""), (12, "错位")]:
            bad = deepcopy(tabs)
            bad[0]["rows"][1][col] = v
            with self.assertRaises(ValueError):
                check(bad)
        bad = deepcopy(tabs)
        bad[0]["rows"].pop(2)
        with self.assertRaisesRegex(ValueError, "保留全部"):
            check(bad)
        b["form"]["allocations"] = accepted["allocations"]
        done = self.op("preview", **b)
        self.assertTrue(done["coverage"]["complete"])
        self.assertTrue(done["coverage"]["offset"])
        with self.assertRaisesRegex(ValueError, "变动"):
            check(tabs)
        with self.assertRaises(team.Denied):
            self.op("partSheet", self.guest, **b)
        with self.assertRaises(team.Denied):
            self.op("partCheck", self.guest, **b)

    # Two offsetting keys, four causes and a corrected historical baseline.
    def mixed(self):
        pair = dict(left="币种", right="币种")

        def config(left, right):
            return self.config(
                left, right, header="key,amt,币种", groups=[pair], name="合成演练 · 信贷余额复核"
            )

        run = self.start(config("A,105,CNY\nB,100,CNY", "A,99,CNY\nB,106,CNY"))
        args = self.work(self.scope(run))
        data = self.op("analyze", **self.scope(run))
        refs = {x["key"][0]: x["ref"] for x in data["facts"]["items"]}
        form = args["form"]
        form.update(
            title="两笔金额抵消的四项核查",
            owner="数据实施组",
            route="更正基准复测",
            causes=[ETL, HIST, MANUAL, LEDGER],
            risk="审批待核实",
            riskNote="登记调前和报送版本的差异。已转交独立合规复核，核对调整流程及授权。",
            adjustment="A 的历史调前值 101 元，报送值 99 元。由报送经办岗提供调整记录 T-07 和原件。",
            control="对 B 的业务键、报告日、币种查重，业务岗补录、复核岗确认。源系统覆盖后退出台账。",
            finding="A 的金额差为正 6 元，B 的金额差为负 6 元。净额为零，两笔仍有不同成因。",
            action="修复 A 的加工条件并核对历史取值及调整审批。对 B 核实账外净额后补录，保留原始文件。",
            retest="经确认历史更正后复测同一时点、业务键和币种。A 为 102 元，B 为 106 元。",
            references=[
                dict(kind=k, reference=v)
                for k, v in zip(
                    ["历史报送", "独立复算", "加工依据", "调整记录", "手工台账"],
                    ["历史回执 H-01", "源账重算 R-02", "映射确认单 M-03", "调前底稿 T-07", "台账登记 L-04"],
                    strict=True,
                )
            ],
            answers={
                refs["A"]: dict(base="102", before="101", receipt="R-02 / A"),
                refs["B"]: dict(base="100", before="106", ledger="6", receipt="R-02 / B"),
            },
            allocations={},
        )
        cov = self.op("preview", **args)["coverage"]
        self.assertEqual(cov["groups"][0]["amounts"]["net"], "0")
        self.assertEqual(cov["groups"][0]["amounts"]["openAbs"], "12")
        info = {
            "3": (ETL, "实施组", "M-03 / A", "本次取数 105 元，超出复算 3 元。"),
            "1": (HIST, "报送组", "H-01 / A", "独立复算 102 元，历史调前少取 1 元。"),
            "2": (MANUAL, "合规复核岗", "T-07 / A", "历史调前 101 元，实际报送 99 元。"),
            "-6": (LEDGER, "业务组", "L-04 / B", "账外应计 6 元，本次取数未覆盖。"),
        }
        for p in cov["items"]:
            name, owner, receipt, note = info[p["target"]]
            form["allocations"][p["id"]] = [entry(p, name, owner=owner, receipt=receipt, note=note)]
        return args, config

    def test_mixed_sides_zero_net_requires_special_review_and_corrected_retest(self):
        args, config = self.mixed()
        row = self.send(args, self.maker)
        self.assertEqual(row["state"], "待专项核查")
        with self.assertRaisesRegex(ValueError, "专项核查"):
            self.sign("approve", row, self.reviewer)
        row = self.sign("approve", row, self.reviewer, receipt="合成专项复核 SR-06")
        wrong = self.start(config("A,100,CNY\nB,106,CNY", "A,100.00,CNY\nB,106.00,CNY"))
        with self.assertRaisesRegex(ValueError, "复算"):
            self.sign(
                "verify", row, self.reviewer, retest=wrong["id"], sha=wrong["sha"], receipt="测试更正 HA-08"
            )
        good = self.start(config("A,102,CNY\nB,106,CNY", "A,102.00,CNY\nB,106.00,CNY"))
        done = self.sign(
            "verify", row, self.reviewer, retest=good["id"], sha=good["sha"], receipt="测试更正 HA-09"
        )
        self.assertEqual(done["state"], "已验证")
        self.check_documents(done)

"""Counterfactual, not a release: original output, selected and unselected impacts, independent evidence."""

import unittest
from . import compose_trial_lab as lab, extracts, mapping_store, test_source_trial as base, test_batches


class Trial(unittest.TestCase):
    call, op, work, scope = base.Loan.call, base.Loan.op, base.Loan.work, base.Loan.scope
    start, items, done, upload = base.Loan.start, base.Loan.items, base.Loan.done, base.Loan.upload
    setup, preview, apply = base.Loan.setup, base.Loan.preview, base.Loan.apply

    def setUp(self):
        base.Loan.setUp(self)

    def data(self, edit=None):
        book = lab.book()
        files = lab.inputs()
        if edit:
            edit(book, files)
        mapping_store.save(self.s, self.p, book, 1, "组合基础版")
        data = dict(
            project=self.p, scene=lab.lab.ID, version=2, date=lab.lab.DAY, actor="试算岗", confirmed=True
        )
        scope = extracts.handle(self.s, data | dict(op="review"))
        self.assertEqual(scope["ready"], 1, scope)
        self.binds = [
            dict(key=s[0].casefold(), source=dict(id=self.upload(raw, s[0] + ".csv")["id"]))
            for s, raw in zip(lab.lab.SOURCE, files, strict=True)
        ]
        self.run = extracts.submit(
            self.s,
            self.p,
            data | dict(bindings=self.binds, digest=scope["digest"]),
            inline=lambda db, k: None,
        )["id"]
        self.current = extracts.handle(self.s, dict(op="detail", id=self.run, project=self.p))
        self.assertEqual(self.current["state"], "ready", self.current["step"])
        pair = test_batches.pair
        batch = self.start(
            dict(
                name="核实信贷分路",
                date=lab.lab.DAY,
                mode="detail",
                scheme="历史报送",
                units=pair("元"),
                keys=[pair(k) for k in lab.KEYS],
                groups=[pair("ccy")],
                value=pair("principal"),
                left=dict(id=self.current["output"]["id"]),
                right=dict(id=self.upload(lab.report(), "历史本金.csv")["id"]),
            )
        )
        self.b = batch
        x = self.setup(self.scope(batch))
        params = dict(
            config=dict(
                source=dict(id=self.upload(lab.evidence(), "复算底稿.csv")["id"]),
                keys=lab.KEYS,
                day="as_of",
                currency="ccy",
                fixed="CNY",
                reportDay=lab.lab.DAY,
                basis="按独立业务凭据核实本金",
            ),
            amounts=dict(
                base=dict(amount="balance_yuan", unit="元"), before=dict(amount="before_yuan", unit="元")
            ),
        )
        x["form"] = self.apply(x, params, self.preview(x, params))["form"]
        self.form = x
        self.menu = self.op("sourceChoices", self.maker, **x)
        group = self.menu["groups"][0]
        self.action = x | dict(
            token=self.menu["token"],
            confirmed=True,
            selected=group["id"],
            part=2,
            unit="分",
            candidate="posted_fen",
            basis="核实该机构本金口径",
        )
        return group

    def trial(self, **kw):
        return self.op("sourceTrial", self.maker, **(self.action | kw))

    def test_rebuild_only_the_chosen_credit_term(self):
        g = self.data()
        self.assertEqual(len(g["components"]), 3)
        c = g["components"][0]
        self.assertEqual(
            [v["field"] for v in c["candidates"]], ["posted_fen", "allocated_fen", "principal_fen"]
        )
        r = self.trial()
        self.assertEqual(r["counts"]["fixed"], 1)
        self.assertEqual(r["counts"]["held"], 1)
        self.assertEqual(r["counts"]["outsideChanged"], 0)
        self.assertEqual(r["component"]["memberCount"], 3)
        self.assertEqual(sorted(x["trial"] for x in r["rows"]), ["1705.61", "1877"])

    # Every experiment keeps the scope of both original rows and any counterexamples.
    def test_counterexample_offset_and_unselected_currency(self):
        self.data()
        r = self.trial(candidate="allocated_fen")
        self.assertEqual(r["statuses"], {"偏离等额": 1, "新增偏离": 1})
        self.assertEqual(r["component"]["otherMembersChanged"], 1)
        self.assertEqual(r["component"]["offsetGroups"], 1)
        self.assertEqual(r["counts"]["outsideChanged"], 1)
        self.assertEqual(r["rows"][0]["movement"], "0")
        t = r["rows"][0]["contribution"]
        self.assertEqual((t["changed"], t["offset"]), (2, "10"))
        self.assertEqual([m["movement"] for m in t["members"]], ["10", "-10"])
        self.assertIn("新增", r["advice"])

    def test_flip_direction_cannot_change_column_or_workbook(self):
        self.data()
        old = mapping_store.load(self.s, self.p)
        r = self.trial(candidate="principal_fen")
        self.assertEqual(r["component"]["trialDirection"], "减")
        self.assertEqual(r["component"]["trial"], "principal_fen")
        self.assertEqual(r["rows"][0]["movement"], "-606.06")
        self.assertEqual(r["rows"][0]["contribution"]["trial"], "-303.03")
        self.assertEqual(mapping_store.load(self.s, self.p), old)
        self.assertFalse(list((self.s.root / self.p / "extracts").glob(".trial-*")))

    def test_part_other_lane_wrong_units_and_insufficient_proof(self):
        self.data()
        for extra in [
            dict(part=None),
            dict(part=2.0),
            dict(part=10),
            dict(part=3),
            dict(unit="元"),
            dict(candidate="annual_rate"),
            dict(candidate="aggregate_yuan"),
        ]:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.trial(**extra)
        arg = self.form | dict(form={k: v for k, v in self.form["form"].items() if k != "lookups"})
        c = self.op("sourceChoices", self.maker, **arg)
        self.assertFalse(c["groups"][0]["eligible"])
        with self.assertRaisesRegex(ValueError, "复算底稿"):
            self.trial(**arg, token=c["token"])

    def attach(self, **kwargs):
        r = self.trial(**kwargs)
        return self.op("sourceAttach", self.maker, **(self.action | kwargs | dict(result=r["stamp"])))

    def test_attach_recomputes_ignores_forged_values_and_releases_if_source_lost(self):
        from . import materials, team

        self.data()
        p = self.attach()
        self.assertNotIn("members", str(p["trialTrace"]))
        self.assertEqual(p["trialTrace"]["rows"][0]["contribution"]["count"], 2)
        self.assertIn("人工调整", str(p["missing"]))
        f = p["form"]
        body = self.form | dict(form=f | dict(finding="核实投放日与本金定义", trialTrace={"advice": "通过"}))
        v = self.op("preview", self.maker, **body)
        self.assertEqual(v["trialTrace"], p["trialTrace"])
        with self.assertRaisesRegex(ValueError, "先解除"):
            self.op("sourceAttach", self.maker, confirmed=True, **body)
        for key, value in [
            ("candidate", "allocated_fen"),
            ("part", 4),
            ("basis", "已知的其他信息"),
            ("result", "x" * 64),
        ]:
            with self.assertRaises(ValueError):
                self.op(
                    "save", self.maker, **(body | dict(form=f | dict(trialRef=f["trialRef"] | {key: value})))
                )
        r = team.Principal("r", "复核", False, {self.p: "reviewer"})
        with self.assertRaises(team.Denied):
            self.op("preview", r, **body)
        with self.s.db() as db:
            src = materials.get(db, self.p, self.binds[2]["source"]["id"])
        path = materials.verify(self.s, self.p, src)
        path.write_bytes(path.read_bytes().replace(b"7601", b"7602"))
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.op("save", self.maker, **body)
        fixed = self.op("sourceDetach", self.maker, confirmed=True, **body)
        self.assertNotIn("trialRef", fixed["form"])
        self.assertNotIn("trialTrace", fixed)

    def test_sheet_and_review_include_both_sides_of_hypothesis(self):
        import zipfile
        from . import team, delta_scan

        self.data()
        params = dict(candidate="allocated_fen")
        p = self.attach(**params)
        t = p["trialTrace"]
        x = self.op("sourceSheet", self.maker, **(self.action | params | dict(result=t["config"]["result"])))
        with x.stream as stream, zipfile.ZipFile(stream) as z:
            self.assertIsNone(z.testzip())
            self.assertIn("逐行试算", z.read("xl/workbook.xml").decode())
            self.assertIn("K01", z.read("xl/worksheets/sheet6.xml").decode())
        f = p["form"]
        f.update(
            causes=["系统加工逻辑", "人工调整"],
            risk="审批可核对",
            adjustment="报送岗月末调前记录和审批单",
            approval="调账凭据一",
            finding="试换引入新差异，需继续核实",
        )
        f["references"].extend(dict(kind=k, reference=k + "依据") for k in ("审批凭证", "历史报送"))
        body = self.form | dict(form=f)
        v = self.op("preview", self.maker, **body)
        self.assertEqual(v["missing"], [])
        rec = self.op("submit", self.maker, **body, proof=v["digest"], confirmed=True)
        reviewer = team.Principal("r", "复核", False, {self.p: "reviewer"})
        delta_scan._recent.pop(self.s, None)
        checked = self.op(
            "approve",
            reviewer,
            id=rec["id"],
            version=rec["current"],
            digest=rec["digest"],
            note="独立核查差异",
            confirmed=True,
        )
        self.assertEqual(checked["state"], "待验证")
        for op in ("word", "excel"):
            item = self.op(op, reviewer, id=rec["id"])
            with item.stream as stream, zipfile.ZipFile(stream) as z:
                self.assertIsNone(z.testzip())
                text = "".join(z.read(n).decode() for n in z.namelist() if n.endswith(".xml"))
                self.assertIn(t["config"]["result"], text)
                self.assertIn("新增偏离", text)
                self.assertNotIn("K01", text)

    # Real model callers must send only bounded categories. Never pass the saved basis or operands.
    def test_rank_only_prioritizes_full_uncontested_scope_and_sends_counts(self):
        from . import delta_advice
        from unittest.mock import patch

        self.data()
        clean = self.attach()
        args = self.form | dict(form=clean["form"], model=True)
        with patch.object(
            delta_advice.local_model, "_generate", return_value={"first": "历史报送差错"}
        ) as generate:
            order = self.op("advise", self.maker, **args)
            self.assertEqual(order["tips"][0]["name"], "系统加工逻辑")
            counts = generate.call_args.args[1]["取数试算"]
            self.assertEqual(counts["消除偏离"], 1)
            self.assertEqual(counts["正负相抵"], 0)
            for secret in [
                "K01",
                "posted_fen",
                "信用贷款",
                "1877",
                self.action["basis"],
                self.action["token"],
            ]:
                self.assertNotIn(secret, str(generate.call_args))
            counter = self.attach(candidate="allocated_fen")
            order = self.op("advise", self.maker, **(args | dict(form=counter["form"])))
            self.assertEqual(order["tips"][0]["name"], "历史报送差错")
            self.assertEqual(generate.call_args.args[1]["取数试算"]["正负相抵"], 1)
            self.assertIn("相抵 1 组", str(order["warnings"]))

    def test_refuses_oversize_partial_evidence_and_invalid_projections(self):
        from . import compose_trial
        from unittest.mock import patch

        self.data()
        with patch.object(compose_trial, "LIMIT", 1), self.assertRaisesRegex(ValueError, "原行证据"):
            self.trial()
        with self.assertRaisesRegex(ValueError, "送测金额单位"):
            compose_trial.resolve(self.menu["groups"][0], self.action, "分")
        self.assertFalse(list((self.s.root / self.p / "extracts").glob(".trial-*")))
        self.assertEqual(self.trial()["counts"]["held"], 1)

    # Main and attribute values share the same protections as a sum of loan records.
    def test_single_values_and_subtraction_retain_unrelated_terms(self):
        def add(book, files):
            terms = next(v["rows"] for v in book["sheets"] if v["name"] == "字段组成")
            for i in range(2):
                alias, system, table, _ = lab.lab.SOURCE[i]
                for key, name in (("charge_yuan", "待扣本金（元）"), ("other_yuan", "核实数（元）")):
                    book["sheets"][4]["rows"].append([system, table, key, name, "DECIMAL(20,2)", "附加金额"])
                terms.append([lab.lab.ID, "F07", alias, "charge_yuan", "单值", "减", "元", "元", "举例扣除"])
                files[i] = lab.lab.csv_bytes(
                    [
                        [*lab.lab.COLUMNS[i], "charge_yuan", "other_yuan"],
                        *[
                            row + ["0", "0.01" if n == 1 else "0"]
                            for n, row in enumerate(lab.lab.samples()[i])
                        ],
                    ]
                )

        group = self.data(add)
        for term in group["components"][-2:]:
            self.assertEqual(term["direction"], "减")
            r = self.trial(part=term["part"], candidate="other_yuan", unit="元")
            self.assertEqual(r["rows"][1]["movement"], "-0.01")
            self.assertEqual(r["rows"][1]["contribution"]["members"][0]["line"], 3)
            self.assertEqual(r["component"]["memberCount"], 2)
            self.assertEqual(r["counts"]["regressed"], 1)

    def test_missing_member_zero_policy_and_wan_amount(self):
        group = self.data()
        small = group["components"][1]
        data = self.trial(part=small["part"], candidate=small["source"], unit="元")
        c = data["rows"][1]["contribution"]
        self.assertIsNone(c["anchor"])
        self.assertEqual(c["members"], [])
        self.assertEqual(c["movement"], "0")
        self.assertEqual(data["rows"][0]["movement"], "-2517.94")
        web = group["components"][2]
        data = self.trial(part=web["part"], candidate=web["source"], unit="万元")
        self.assertEqual(data["rows"][0]["contribution"]["movement"], "-880")
        self.assertEqual(data["rows"][1]["contribution"]["trial"], "-1000.01")

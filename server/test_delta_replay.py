"""The real ETL runner must explain both outputs from the same input without writing a project job."""

import unittest
from . import test_batches as batch, test_delta_mapping as trace

HEADER = "NOTE_NO,BRANCH_ID,PRIN_FEN,CURRENCY,MANUAL_AMT,LEDGER_DAY,BUSINESS_TYPE"
BASE = "01, B1 ,400,cny,0,2026-11-30,SELF"


class Replay(unittest.TestCase):
    setUp = trace.Lineage.setUp
    op = trace.Lineage.op
    work = trace.Lineage.work
    scope = trace.Lineage.scope
    sign = trace.Lineage.sign
    send = trace.Lineage.send
    req = trace.Lineage.req
    start = trace.Lineage.start
    config = trace.Lineage.config
    source = trace.Lineage.source
    upload = trace.Lineage.upload
    call = trace.Lineage.call
    items = trace.Lineage.items
    done = trace.Lineage.done
    confirm = trace.Lineage.confirm
    meeting = trace.Lineage.meeting
    alter = trace.Lineage.alter
    attach = trace.Lineage.attach
    plan = trace.Lineage.plan

    def setup(self, first="01,400,B1", second="01,4,B2", change="rule", both=True, version=1):
        self.meeting()
        if change:
            self.alter(change)
        cfg = self.config(
            first,
            second,
            "LOAN_ID,BALANCE,ORG_NO",
            keys=[batch.pair("LOAN_ID")],
            value=batch.pair("BALANCE"),
            fields=[batch.pair("ORG_NO")],
        )
        b = self.work(self.scope(self.start(cfg)))
        link = self.plan(b, version)
        menu = self.op("mapIndex", **b, version=version)
        if both and "字段1" in menu["fit"]:
            link["links"].append(dict(topic="字段1", target=menu["fit"]["字段1"]["target"]))
        self.mapping = self.attach(b, link)["mapTrace"]
        return b

    def choose(self, d=BASE, dual=True):
        return dict(
            dual=dual,
            keys=["LOAN_ID"],
            unit="元",
            currency="",
            basis="当期源系统日终快照 A12",
            date="2026-11-30",
            mapping=self.mapping["stamp"],
            bindings=[dict(key="ods_loan", source=self.source(d, "合成信贷.csv", HEADER))],
        )

    def check(self, b, cfg):
        data = self.op("replayCheck", **b, config=cfg)
        proof = self.op("replayApply", **b, config=cfg, token=data["token"], confirmed=True)
        self.assertEqual(proof["replayTrace"]["stamp"], data["stamp"])
        b["form"] = proof["form"]
        return data

    def test_two_outputs_same_input_exact_raw_values_and_exclusions(self):
        b = self.setup()
        plan = self.op("replayPlan", **b, dual=True)
        self.assertTrue(plan["canCompare"], plan["reason"])
        data = self.check(b, self.choose(BASE + "\n02, B2 ,500,cny,0,2026-11-29,SELF"))
        self.assertEqual(data["counts"], {"关联版本吻合基准": 1, "两版无变化": 1})
        a, c = data["results"]
        self.assertEqual([v["value"] for v in a["values"]], ["4", "400"])
        self.assertEqual(
            c["values"][1]["sources"][0], dict(table="ODS_LOAN", line=2, field="BRANCH_ID", raw=" B1 ")
        )
        self.assertEqual(data["editions"][0]["excluded"], 1)
        self.assertTrue(all(len(v["sqlStamp"]) == 64 for v in data["editions"]))

    # A verified revision is read without executing new code on behalf of an approver.
    def test_approval_rechecks_bytes_and_keeps_readonly_snapshot(self):
        from unittest.mock import patch
        from . import materials, team
        from zipfile import ZipFile

        b = self.setup()
        cfg = self.choose()
        with self.assertRaises(team.Denied):
            self.op("replayCheck", self.guest, **b, config=cfg)
        data = self.check(b, cfg)
        self.assertFalse(list(self.s.root.glob(".replay-*")))
        row = self.send(b, self.maker)
        self.assertFalse(list(self.s.root.glob(".replay-*")))
        source = cfg["bindings"][0]["source"]
        with self.assertRaisesRegex(ValueError, "材料已用于"):
            materials.drop(self.s, self.p, source["id"])
        with self.s.db() as db:
            p = materials._path(self.s, self.p, materials.get(db, self.p, source["id"]))
            self.assertEqual(db.execute("SELECT count(*) FROM extract_runs").fetchone()[0], 0)
        raw = p.read_bytes()
        p.write_bytes(raw.replace(b"400", b"401"))
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.sign("approve", row, self.reviewer)
        p.write_bytes(raw)
        with patch(
            "server.delta_replay.execute", side_effect=AssertionError("editor snapshot must not be rerun")
        ):
            approved = self.sign("approve", row, self.reviewer)
            evidence = self.op("detail", id=approved["id"])
            self.assertEqual(evidence["proof"]["replayTrace"]["stamp"], data["stamp"])
            for op in ("word", "excel"):
                result = self.op(op, id=row["id"])
                with ZipFile(result.stream) as z:
                    self.assertIsNone(z.testzip())
                    if op == "excel":
                        for sheet in ("回放计划", "ETL回放", "输入快照", "回放源行"):
                            self.assertIn(sheet, z.read("xl/workbook.xml").decode())
                    else:
                        self.assertIn("同源快照", z.read("word/document.xml").decode())

    def test_hold_when_duplicates_wrong_period_or_key(self):
        b = self.setup()
        for text, reason in [
            (BASE + "\n" + BASE, "同键多条"),
            (BASE.replace("2026-11-30", "20261130"), "未命中"),
            (BASE.replace("01,", "1,"), "未命中"),
        ]:
            cfg = self.choose(text)
            data = self.op("replayCheck", **b, config=cfg)
            self.assertEqual(data["ready"], 0)
            self.assertEqual(data["results"][0]["values"][0]["error"], reason)
            with self.assertRaisesRegex(ValueError, "尚无可核实"):
                self.op("replayApply", **b, config=cfg, token=data["token"], confirmed=True)

    def test_single_edition_and_duplicate_replay_guard(self):
        b = self.setup(change=None)
        plan = self.op("replayPlan", **b, dual=True)
        self.assertEqual(len(plan["editions"]), 1)
        cfg = self.choose(dual=False)
        data = self.check(b, cfg)
        self.assertEqual(data["counts"], {"同基准": 1, "同本次": 1})
        with self.assertRaisesRegex(ValueError, "请先解除"):
            self.op("mapDetach", **b, confirmed=True)
        clean = self.op("replayDetach", **b, confirmed=True)
        self.assertNotIn("replayTrace", clean)
        self.assertIn("mapTrace", clean)

    # Two-dimensional identity and a join to a different vendor with a raw-null fallback.
    def test_cross_system_priority_uses_actual_child_table_and_composite_join(self):
        from . import test_meeting_links

        m = test_meeting_links.MultiMeeting()
        m.s, m.p = self.s, self.p
        m.input = m.op("sample", multi=True)
        m.op("submit", **m.approve(m.ready()))
        cfg = self.config(
            "B1,01,4,003",
            "B1,01,4,002",
            "ORG_NO,LOAN_ID,BALANCE,CONTACT",
            keys=[batch.pair("ORG_NO"), batch.pair("LOAN_ID")],
            value=batch.pair("BALANCE"),
            fields=[batch.pair("CONTACT")],
        )
        b = self.work(self.scope(self.start(cfg)))
        menu = self.op("mapIndex", **b)
        mp = dict(
            version=1, scene=menu["scene"], links=[dict(topic="字段1", target=menu["fit"]["字段1"]["target"])]
        )
        trace = self.attach(b, mp)["mapTrace"]
        mapped = trace["items"][0]["mapping"]
        self.assertEqual(mapped["relatedSystem"], "示例客户系统")
        self.assertEqual(
            mapped["join"], ["ODS_LOAN.BRANCH_ID, ODS_LOAN.CUST_ID", "DIM_CLIENT.ORG, DIM_CLIENT.CLIENT_NO"]
        )
        opts = self.op("replayPlan", **b, dual=False)
        self.assertEqual([s["system"] for s in opts["sources"]], ["示例信贷系统", "示例客户系统"])
        first = self.source(
            "01,B1,400,cny,,C3,2026-11-30,SELF",
            "主表.csv",
            "NOTE_NO,BRANCH_ID,PRIN_FEN,CURRENCY,TEL,CUST_ID,LEDGER_DAY,BUSINESS_TYPE",
        )
        child = self.source("12,123,B2,C3\n12,003,B1,C3", "关联.csv", "SECTOR,TEL,ORG,CLIENT_NO")
        choice = dict(
            dual=False,
            unit="",
            currency="",
            date="2026-11-30",
            keys=["ORG_NO", "LOAN_ID"],
            mapping=trace["stamp"],
            basis="合成多表联调回放",
            bindings=[dict(key="ods_loan", source=first), dict(key="dim_client", source=child)],
        )
        data = self.check(b, choice)
        point = data["results"][0]["values"][0]
        self.assertEqual(point["state"], "同本次")
        self.assertEqual(point["substitution"], "空值替代")
        self.assertIsNone(point["sources"][0]["raw"])
        self.assertEqual((point["sources"][1]["line"], point["sources"][1]["raw"]), (3, "003"))

    # Tolerance, units and currency are properties of the original reconciliation.
    def test_currency_and_tolerance_are_respected(self):
        self.meeting()
        cfg = self.config(
            "01,400,B1,CNY",
            "01,4.01,B2,CNY",
            "LOAN_ID,BALANCE,ORG_NO,币种",
            keys=[batch.pair("LOAN_ID")],
            value=batch.pair("BALANCE"),
            fields=[batch.pair("ORG_NO")],
            groups=[batch.pair("币种")],
            tolerance="0.01",
        )
        b = self.work(self.scope(self.start(cfg)))
        self.mapping = self.attach(b, self.plan(b))["mapTrace"]
        self.assertTrue(self.op("replayPlan", **b, dual=False)["currency"])
        opts = self.choose(dual=False)
        with self.assertRaisesRegex(ValueError, "币种"):
            self.op("replayCheck", **b, config=opts)
        opts["currency"] = "CCY"
        result = self.op("replayCheck", **b, config=opts)
        self.assertEqual(result["counts"], {"同基准": 1})
        self.assertEqual(result["tolerance"], "0.01")
        changed = self.op("replayCheck", **b, config=opts | dict(unit="分"))
        self.assertEqual(changed["counts"], {"均不符": 1})
        wrong = self.choose(BASE.replace("cny", "usd"), dual=False) | dict(currency="CCY")
        blocked = self.op("replayCheck", **b, config=wrong)
        self.assertEqual(blocked["ready"], 0)
        self.assertEqual(blocked["results"][0]["values"][0]["error"], "币种不符")

    def test_request_workbook_wrong_version_or_changed_sheet_title(self):
        from . import mapping_excel as mx, materials
        import base64
        from io import BytesIO

        b = self.setup()
        x = self.op("replayTemplate", **b, dual=True)
        book = mx.read_workbook("blank.xlsx", base64.b64encode(x.stream.read()).decode())["sheets"]
        book[0]["rows"].append(BASE.split(","))

        def upload():
            data = mx.write_workbook(book)
            doc = materials.store(self.s, self.p, "回填.xlsx", len(data), BytesIO(data))
            return [dict(key="ods_loan", source=dict(id=doc["id"], sheet="源表01"))]

        cfg = self.choose() | dict(bindings=upload())
        result = self.op("replayCheck", **b, config=cfg)
        self.assertEqual(result["ready"], 2)
        with self.assertRaisesRegex(ValueError, "版本或报告日"):
            self.op("replayCheck", **b, config=cfg | dict(dual=False))
        for row in book[-1]["rows"]:
            if row[0] == "源表01":
                row[1] = "其他来源"
        with self.assertRaisesRegex(ValueError, "原始顺序"):
            self.op("replayCheck", **b, config=cfg | dict(bindings=upload()))

    def test_check_token_and_revision_are_required_and_model_sees_counts_only(self):
        from unittest.mock import patch
        from . import local_model

        b = self.setup()
        cfg = self.choose()
        data = self.op("replayCheck", **b, config=cfg)
        with self.assertRaisesRegex(ValueError, "请先核实"):
            self.op(
                "replayApply",
                **b,
                config=cfg | dict(basis="更新换代的取数凭证"),
                token=data["token"],
                confirmed=True,
            )
        self.check(b, cfg)
        with patch.object(local_model, "_generate", return_value={"first": "人工调整"}) as spy:
            ranked = self.op("advise", **b, model=True)
        self.assertIn("同源回放", str(spy.call_args))
        for v in ["信贷", "基准材料", "ODS_LOAN", "LOAN_ID", "LEDGER_DAY", self.p, cfg["basis"]]:
            self.assertNotIn(v, str(spy.call_args))
        self.assertEqual(ranked["tips"][0]["name"], "日期或版本差异")
        self.assertIn("1 处分别重现", " ".join(ranked["warnings"]))
        b["form"]["replayRef"]["stamp"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "回放条件"):
            self.op("save", **b)

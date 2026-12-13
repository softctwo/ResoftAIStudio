"""Bring genuine rule hits (including reconciled values) into the existing investigation lifecycle."""

from unittest.mock import patch
import json
from copy import deepcopy
from unittest import TestCase
from zipfile import ZipFile
from . import (
    test_deltas as delta,
    test_quality_twins as fixture,
    test_quality as qa,
    test_delta_fields as fields,
)
from . import delta_store, team, test_wire as wire, local_model


class QualityInvestigation(TestCase):
    op = delta.Workflow.op
    work = delta.Workflow.work
    send = delta.Workflow.send
    req = delta.Workflow.req
    sign = delta.Workflow.sign
    check_documents = delta.Workflow.check_documents

    def setUp(self):
        self.t = fixture.Twins()
        self.t.setUp()
        self.addCleanup(self.t.doCleanups)
        self.s = self.t.service
        self.p = self.t.project
        self.maker = team.Principal("writer", "核实人", False, {self.p: "tester"})
        self.review = self.t.signer

    def origin(self, batch=None, a=None, b=None):
        batch = batch or self.t.batch("01,-1.24\n02,9", "02,9\n01,-1.24")
        pair = self.t.pair(batch, a, b)
        v = self.t.call("twinReview", **pair)
        return dict(run=batch["id"], view="results", keys=['["01"]'], quality=pair | dict(token=v["token"]))

    def test_field_same_as_independent_response_and_different_from_both_sides(self):
        plan = qa.config(qa.rule("enum", "num", "B|C"))
        p = self.origin(self.t.w.execute(self.t.w.plan("01,A\n02,B", "02,B\n01,A")), plan)
        body = self.work(p)
        guide = self.op("fieldMenu", **body)
        self.assertEqual(guide["choices"][0]["left"], "num")
        for raw, expected in (("B", "两侧偏离"), ("A", "两侧符合应报")):
            source = fields.FieldTrace.input(self.t.w, "01,20261130," + raw)
            cfg = fields.FieldTrace.make(self, base=source)
            test = deepcopy(body)
            result = fields.FieldTrace.attach(self, test, cfg)
            self.assertEqual(result["fieldTrace"]["records"][0]["state"], expected)
            if raw == "A":
                self.assertIn("核实规则适用性", result["fieldTrace"]["signals"])
                self.assertTrue(any("勿直接要求改数" in s for s in result["alerts"]))

    # Verify that equal rows by themselves can neither open an investigation nor prove a fix.
    def test_one_bad_key_links_every_matched_rule_and_cannot_be_fabricated(self):
        plan = qa.config(qa.rule("nonnegative", "num"), qa.rule("range", "num", "0|100", id="B"))
        p = self.origin(a=plan)
        task = self.op("analyze", **p)
        facts = task["facts"]
        item = facts["items"][0]
        self.assertEqual(item["reason"], "一致")
        self.assertEqual(item["delta"], "0")
        self.assertEqual(len(item["quality"]), 2)
        self.assertEqual(len(facts["links"]), 4)
        self.assertTrue(all(q["same"] for q in item["quality"]))
        for bad in [
            p | dict(quality=None),
            {k: v for k, v in p.items() if k != "quality"},
            p | dict(quality=p["quality"] | dict(token="bad")),
            p | dict(quality=p["quality"] | dict(rules=["B"])),
            p | dict(keys=['["02"]']),
            p | dict(run=self.t.batch()["id"]),
            p | dict(view="rollups"),
            p | dict(project=self.t.other),
        ]:
            with self.assertRaises(ValueError):
                self.op("analyze", **bad)
        with self.assertRaises(team.Denied):
            self.op("analyze", self.t.reader, **p)
        body = self.work(p)
        form = body["form"]
        form["answers"] = {}
        self.assertTrue(any("主金额命中" in v for v in self.op("preview", **body)["missing"]))
        form["route"] = "历史更正回执"
        form["causes"] = ["历史报送差错"]
        self.assertTrue(any("本次报文也有" in v for v in self.op("preview", **body)["missing"]))
        saved = self.op("save", self.maker, **body)
        self.assertEqual(len(self.op("detail", id=saved["id"])["tickets"]), 4)
        with self.assertRaisesRegex(ValueError, "已有调查"):
            self.op("save", self.maker, **body)
        path = self.s.root / self.p / "quality" / (p["quality"]["peer"] + ".sqlite3")
        with path.open("ab") as handle:
            handle.write(b"tamper")
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.op("save", self.maker, **self.req(saved), **body)

    def received(self):
        p = self.origin()
        body = self.work(p)
        form = body["form"]
        form.update(causes=["系统加工逻辑", "历史报送差错"], route="更正基准复测")
        form["references"].append(dict(kind="历史报送", reference="签收和原历史文件"))
        for answer in form["answers"].values():
            answer["base"] = "5"
        self.assertEqual(self.op("preview", **body)["missing"], [])
        sent = self.send(body, self.maker)
        approved = self.sign("approve", sent, self.review)
        return approved

    def test_same_value_corrected_baseline_requires_both_actual_rechecks_and_stable_pair(self):
        approved = self.received()
        key = approved["id"]
        linked = self.op("detail", id=key)["tickets"]
        self.assertEqual(len(linked), 2)
        with self.s.db() as db:
            for ticket in linked:
                self.assertEqual(delta_store.control(db, self.p, ticket=ticket["id"]), 1)

        def check(batch):
            return self.op("corrected", id=key, retest=batch["id"])

        def accept(batch, token):
            return self.sign(
                "verify",
                approved,
                self.review,
                retest=batch["id"],
                sha=batch["sha"],
                receipt="已核对更正凭据",
                qualityToken=token,
            )

        unchanged = self.t.batch("01,-4\n02,9", "02,9\n01,-4")
        self.t.pair(unchanged)
        self.assertEqual(check(unchanged)["counts"], {"仍偏离复算": 1})
        corrected = self.t.batch("01,5\n02,9", "02,9\n01,5")
        self.assertEqual(check(corrected)["counts"], {"待补质量复测": 1})
        self.t.start(self.t.pick(corrected), fixture.money())
        self.assertEqual(check(corrected)["quality"]["holds"], ["缺少基准同口径质量测试"])
        self.t.start(self.t.pick(corrected, "right"), qa.config(qa.rule("money", "num")))
        self.assertFalse(check(corrected)["clear"])
        with self.assertRaisesRegex(ValueError, "覆盖"):
            accept(corrected, "")
        self.t.start(self.t.pick(corrected, "right"), fixture.money())
        v = check(corrected)
        self.assertTrue(v["clear"])
        old = v["quality"]["token"]
        self.t.start(self.t.pick(corrected), fixture.money())
        with self.assertRaisesRegex(ValueError, "复测依据"):
            accept(corrected, old)
        final = accept(corrected, check(corrected)["quality"]["token"])
        self.assertEqual(final["state"], "已验证")
        self.check_documents(final)
        with self.op("excel", id=key).stream as handle, ZipFile(handle) as book:
            xml = book.read("xl/workbook.xml").decode()
            for name in ["双侧质量命中", "质量测试依据", "验证时质量复测"]:
                self.assertIn(name, xml)
        with self.op("word", id=key).stream as handle, ZipFile(handle) as book:
            self.assertIn("双侧质量核查", book.read("word/document.xml").decode())
        with self.s.db() as db:
            for ticket in linked:
                self.assertEqual(delta_store.control(db, self.p, ticket=ticket["id"]), 0)

    def test_rule_can_remain_fail_or_be_skipped_despite_zero_wire_difference(self):
        p = self.origin()
        d = self.op("analyze", **p)
        from . import delta_facts

        for raw, state in (("-1.23", "仍有质量命中"), ("6", "未再检出")):
            next = self.t.batch(f"01,{raw}\n02,9", f"02,9\n01,{raw}")
            self.t.pair(next)
            with self.s.db() as db:
                result = delta_facts.compare_later(
                    self.s, db, self.p, d["facts"], verify=True, replacement=next["id"], proof=d["proof"]
                )
            self.assertEqual(result["counts"], {state: 1})
        plan = qa.config(qa.rule("enum", "num", "Y", skipBlank=True))
        p = self.origin(self.t.w.execute(self.t.w.plan("01,N\n02,Y", "02,Y\n01,N")), plan)
        d = self.op("analyze", **p)
        next = self.t.w.execute(self.t.w.plan("01,\n02,Y", "02,Y\n01,"))
        self.t.pair(next, plan)
        with self.s.db() as db:
            result = delta_facts.compare_later(
                self.s, db, self.p, d["facts"], verify=True, replacement=next["id"], proof=d["proof"]
            )
        self.assertFalse(result["clear"])
        self.assertEqual(result["counts"], {"质量未全检": 1})
        self.assertEqual(result["items"][0]["qualityChecks"][0]["left"], "跳过空值")

    def test_discrepancy_and_rule_ticket_together_and_duplicate_key_block(self):
        p = self.origin(self.t.batch("01,-1\n02,0", "02,0\n01,9"))
        d = self.op("analyze", **p)["facts"]
        self.assertTrue(d["items"][0]["flag"])
        self.assertEqual(len(d["links"]), 2)
        self.assertEqual(d["items"][0]["quality"][0]["right"]["state"], "已检未命中")
        for batch in (
            self.t.batch("01,-1\n01,-1", "02,0\n01,9"),
            self.t.batch("01,-1", "02,0"),
            self.t.w.execute(
                self.t.w.plan(
                    "01,-1,CNY",
                    "01,?,USD",
                    header="id,num,ccy",
                    columns=[
                        wire.column("id", "key"),
                        wire.column("num", "money"),
                        wire.column("ccy", "currency"),
                    ],
                )
            ),
        ):
            with self.assertRaisesRegex(ValueError, "业务键和币种"):
                self.op("analyze", **self.origin(batch))

    # The model can only prioritize fixed categories; evidence outranks speculative advice.
    def test_ranking_only_gets_fixed_counts_and_never_the_material_identifiers(self):
        plan = qa.config(
            qa.rule("enum", "num", "ApprovedNeverSend", id="ConfidentialRule", message="privateMessage")
        )
        run = self.t.w.execute(
            self.t.w.plan("01,secretValue\n02,ApprovedNeverSend", "02,ApprovedNeverSend\n01,secretValue")
        )
        b = self.work(self.origin(run, plan))
        cfg = fields.FieldTrace.make(self, base=fields.FieldTrace.input(self.t.w, "01,20261130,secretValue"))
        fields.FieldTrace.attach(self, b, cfg)
        with patch.object(local_model, "_generate", return_value={"first": "源数据质量"}) as model:
            result = self.op("advise", **b, model=True)
        payload = model.call_args.args[1]
        self.assertEqual(payload["双侧质量命中"], {"双方同值": 1})
        self.assertEqual(result["tips"][0]["name"], "统计口径差异")
        text = json.dumps(model.call_args.args, ensure_ascii=False)
        for forbidden in (
            "ConfidentialRule",
            "privateMessage",
            "secretValue",
            "ApprovedNeverSend",
            run["id"],
        ):
            self.assertNotIn(forbidden, text)

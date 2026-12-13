"""Real paired QA results through grouped sampling, file verification and active investigations."""

from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from . import quality_sample as sample, team, standard_spec as spec
from . import test_quality as qa, test_delta_quality as fixture, test_wire as wire


class Sample(TestCase):
    def setUp(self):
        self.flow = fixture.QualityInvestigation()
        self.flow.setUp()
        self.addCleanup(self.flow.doCleanups)
        self.t = self.flow.t
        self.call = self.t.call

    def args(self, batch=None, plan=None):
        p = self.flow.origin(batch, plan)
        return p["quality"] | dict(limit=30)

    def test_order_balances_real_groups_and_respects_duplicates_and_scopes(self):
        batch = self.t.batch(
            "01,-1.24\n02,-2.31\n03,8.22\n04,4.57\n00,\n05,-1.00\n06,-1\n06,0\n,-1",
            "03,-7\n02,-4\n04,3.2\n00,-1\n06,-2\n01,-1.24",
        )
        args = self.args(batch)
        v = self.call("twinSample", **args)
        self.assertEqual(v["matched"], 8)
        self.assertEqual(v["skipped"], dict(ambiguous=3, absent=1, currency=0))
        self.assertEqual((v["covered"], v["eligible"], v["selected"], v["available"]), (4, 4, 4, 4))
        self.assertEqual({i["k"] for i in v["items"]}, {'["00"]', '["01"]', '["02"]', '["03"]'})
        self.assertEqual(v, self.call("twinSample", **(args | dict(id=args["peer"], peer=args["id"]))))
        a = self.call("twinSample", **args, part="blank", q="00")
        self.assertEqual(a["items"][0]["k"], '["00"]')
        b = self.call("twinSample", **args, result="same")
        self.assertEqual([i["k"] for i in b["items"]], ['["01"]'])
        c = self.call("twinSample", **args, part="absent")
        self.assertEqual((c["matched"], c["available"], c["items"]), (1, 0, []))
        with self.assertRaisesRegex(ValueError, "变化"):
            self.call("twinSampleFile", **args, part="blank", stamp=v["stamp"], confirmed=True)

    def test_order_covers_deviations_and_keeps_leading_zero_and_case(self):
        rank = sample.ranker('P"1', "报文")
        for k in ['["001","乙"]', '["1","乙"]', '["a b","A\\\\\\""]']:
            self.assertEqual(rank(k), spec.digest(['P"1', "报文", "results", k])[:18].upper())
        left = "\n".join(f"{i:04},-1" for i in range(61))
        right = "\n".join(f"{i:04}," + ("-1" if i < 60 else "1") for i in reversed(range(61)))
        params = self.args(self.t.batch(left, right))
        x = self.call("twinSample", **(params | dict(limit=1)))
        self.assertEqual(x["items"][0]["k"], '["0060"]')
        b = self.call("twinSample", **params)
        self.assertEqual(len(b["items"]), 30)
        self.assertEqual([r["selected"] for r in b["groups"]], [1, 29])
        self.assertEqual(len({r["k"] for r in b["items"]}), 30)
        self.assertEqual(b, self.call("twinSample", **params))

    def test_proof_covers_all_hits_and_excludes_prior_investigations_before_export(self):
        plan = qa.config(
            qa.rule("nonnegative", "num", level="提示"), qa.rule("range", "num", "0|100", id="B")
        )
        origin = self.flow.origin(self.t.batch("01,-1\n02,-3", "02,-3\n01,-1"), plan)
        args = origin["quality"] | dict(limit=1)
        before = self.call("twinSample", **args)
        k = before["items"][0]["k"]
        origin["keys"] = [k]
        self.assertEqual((before["selected"], before["cost"], before["covered"]), (2, 2, 2))
        self.assertEqual(before["groups"][before["items"][0]["group"]]["level"], "阻断")
        one = self.call("twinSample", **args, rule="A01")
        self.assertEqual((one["selected"], one["cost"], one["covered"]), (1, 2, 1))
        # The next key would exceed the finding budget even though only one rule is visible.
        with patch.object(sample, "MAX_FINDINGS", 3):
            v = self.call("twinSample", **(args | dict(limit=2)), rule="A01")
            self.assertTrue(v["stopped"])
            self.assertEqual((v["cost"], len(v["items"])), (2, 1))
        file = args | dict(confirmed=True, stamp=before["stamp"])
        with self.call("twinSampleFile", **file).stream as stream, ZipFile(stream) as book:
            self.assertIn(before["stamp"].encode(), book.read("xl/worksheets/sheet1.xml"))
            self.assertEqual(book.read("xl/worksheets/sheet2.xml").count(b"<row "), 3)
            self.assertEqual(book.read("xl/worksheets/sheet3.xml").count(b"<row "), 2)
        saved = self.flow.op("save", self.flow.maker, **self.flow.work(origin))
        self.assertEqual(len(self.flow.op("detail", id=saved["id"])["facts"]["items"][0]["quality"]), 2)
        after = self.call("twinSample", **args)
        self.assertEqual(after["held"], 2)
        self.assertNotEqual(after["items"][0]["k"], k)
        with self.assertRaisesRegex(ValueError, "已有调查"):
            self.call("twinSampleFile", **file)
        with self.assertRaises(team.Denied):
            self.call("twinSampleFile", self.t.reader, **file)

    def test_controls_dual_currency_and_project_and_integrity(self):
        batch = self.t.w.execute(
            self.t.w.plan(
                a="1,?,CNY",
                b="1,?,USD",
                header="id,num,cur",
                columns=[
                    wire.column("id", "key"),
                    wire.column("num", "money"),
                    wire.column("cur", "currency"),
                ],
            )
        )
        args = self.args(batch)
        v = self.call("twinSample", **args)
        self.assertEqual((v["skipped"]["currency"], v["items"]), (1, []))
        for bad in [dict(limit=n) for n in (None, True, 0, 301, "3", 1.5)] + [
            dict(token=""),
            dict(rule="other"),
            dict(project=self.t.other),
        ]:
            with self.assertRaises(ValueError):
                self.call("twinSample", **(args | bad))
        with self.assertRaisesRegex(ValueError, "导出"):
            self.call("twinSampleFile", **args, stamp=v["stamp"])
        with (self.t.service.root / self.t.project / "quality" / (args["peer"] + ".sqlite3")).open(
            "ab"
        ) as file:
            file.write(b"tamper")
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.call("twinSample", **args)

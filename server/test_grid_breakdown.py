"""Trace reordered Excel metrics to ordinary detail tables and amount-bearing wire records."""

import csv
import hashlib
import io
import json
from unittest import TestCase
from zipfile import ZipFile
from . import (
    batches,
    grid_breakdown as bridge,
    test_batches as ordinary,
    test_report_grids as g,
    test_wire as wire,
)

DAY = "2026-09-30"
CELL = '["0017","EX01","02","A","CNY"]'
pair = ordinary.pair


class Breakdowns(TestCase):
    call = g.Matrices.call
    upload = g.Matrices.upload
    done = g.Matrices.done
    fixture = g.Matrices.fixture
    run_grid = g.Matrices.run_grid
    config = ordinary.BatchTests.config
    source = ordinary.BatchTests.source
    plan = wire.WireTest.plan
    execute = wire.WireTest.execute

    def setUp(self):
        g.Matrices.setUp(self)
        self.run_id = self.run_grid(plan=self.fixture())["id"]
        self.focus = dict(
            id=self.run_id,
            k=CELL,
            org="g0",
            currency="g1",
            filters=[dict(id="g2", values=["个人"])],
            note="按合成明细的贷款分类核实本金口径",
        )

    def sample(self):
        return self.done(self.call("gridSample", id=self.run_id, confirmed=True))["id"]

    def ordinary(self, a, b, *, demo=4, **kw):
        args = dict(groups=[pair(x) for x in ("机构号", "币种", "分类")], date=DAY) | kw
        cfg = self.config(a, b, "key,amt,机构号,币种,分类", **args)
        return self.done(batches.submit(self.s, self.p, dict(actor="测试", config=cfg), demo))["id"]

    def compute(self, detail, **kw):
        return self.call("gridExplain", detail=detail, **(self.focus | kw))

    def test_three_parts_and_six_distinct_types_reproduce_signed_difference(self):
        x = self.sample()
        options = self.call("gridMembers", id=self.run_id)
        self.assertTrue(options["example"])
        self.assertEqual([it["id"] for it in options["items"]], [x])
        v = self.compute(x)
        self.assertEqual(
            [v[k] for k in ["initialGap", "net", "priorGap", "report", "gross"]],
            ["200", "-1100", "-100", "-1000", "31700"],
        )
        self.assertEqual([s["included"] for s in v["sides"]], [4, 4])
        self.assertEqual([s["excluded"] for s in v["sides"]], [3, 3])
        self.assertFalse(v["balanced"])
        self.assertEqual(v["warnings"], [])
        self.assertEqual(v["cell"]["left"]["addr"], "C7")
        self.assertEqual(v["cell"]["right"]["addr"], "D7")
        self.assertEqual(
            {it["label"]: it["net"] for it in v["buckets"]},
            {
                "同键增加": "500",
                "同键减少": "-1400",
                "仅本次有": "10000",
                "仅基准有": "-9000",
                "转入范围": "4800",
                "转出范围": "-6000",
            },
        )
        sample = next(it for it in v["buckets"] if it["label"] == "转入范围")["items"][0]
        self.assertEqual(sample["states"], ["纳入", "范围外"])
        self.assertEqual(sample["amounts"], ["4800", None])
        self.assertTrue(all(sample["lines"]))

    def test_exact_sums_no_tolerance_hidden_and_equal_net_does_not_prove_match(self):
        key = self.ordinary("01,435000.00000001,0017,CNY,个人\n", "01,436000.00000001,0017,CNY,个人\n")
        data = self.compute(key)
        self.assertEqual(
            (data["net"], data["initialGap"], data["priorGap"]), ("-1000", "-0.00000001", "0.00000001")
        )
        self.assertFalse(data["balanced"])
        clean = self.ordinary("01,435000,0017,CNY,个人\n", "01,436000,0017,CNY,个人\n")
        self.assertTrue(self.compute(clean)["balanced"])

    def test_invalid_ambiguous_scope_and_duplicates_do_not_contribute_or_imply_zero(self):
        key = self.ordinary(
            "a,0,0017,CNY,个人\na,4,0017,CNY,企业\nb,3,0017,CNY,\nc,10,0017,CNY,个人\n,7,0017,CNY,个人\n",
            "a,1,0017,CNY,个人\na,1,0017,CNY,个人\nb,2,0017,CNY,个人\nc,,0017,CNY,个人\n",
        )
        item = self.compute(key)
        self.assertEqual(item["blocked"], 4)
        self.assertEqual(item["blockers"], dict(范围字段缺失=1, 业务键重复=1, 业务键缺失=1, 明细金额无效=1))
        self.assertIsNone(item["initialGap"])
        self.assertTrue(item["warnings"])
        self.assertIsNone(item["buckets"][0]["net"])
        self.assertTrue(all(i["delta"] is None for i in item["buckets"][0]["items"]))
        empty = self.compute(key, filters=[dict(id="g2", values=["其他"])])
        self.assertTrue(empty["warnings"])
        self.assertIsNone(empty["priorGap"])
        self.assertIsNone(item["net"])
        self.assertTrue(all(empty[k] is None for k in ("net", "gross", "left", "right")))
        zero = self.ordinary("a,0,0017,CNY,个人\n", "a,0.00,0017,CNY,个人\n")
        measured = self.compute(zero)
        self.assertTrue(all(measured[k] == "0" for k in ("net", "gross", "left", "right")))

    def test_wire_uses_original_values_and_ordinary_identifier(self):
        columns = [
            wire.column(n, k)
            for n, k in zip(
                ("借据号", "机构号", "币种", "贷款类别", "本金余额", "报送日期"),
                ("key", "text", "currency", "text", "money", "day"),
                strict=True,
            )
        ]
        body = dict(
            name="个人贷款报文",
            date=DAY,
            scheme="历史报送",
            units=dict(left="分", right="元"),
            columns=columns,
        )
        for side in ("left", "right"):
            body[side] = dict(id=self.upload(bridge.example(side), side + ".csv")["id"])
        x = self.execute(body)
        v = self.compute(x["id"], org="f0", currency="g0", filters=[dict(id="f1", values=["个人"])])
        self.assertTrue(v["detail"]["wire"])
        self.assertEqual((v["left"], v["right"], v["blocked"]), ("434800", "435900", 0))

    def test_eligibility_project_day_grid_validity_and_same_scheme(self):
        args = ("a,45,0017,CNY,个人\n", "a,49,0017,CNY,个人\n")
        x = self.sample()
        for bad in [
            self.ordinary(*args, demo=0),
            self.ordinary(*args, date="2025-09-30"),
            self.ordinary(*args, scheme="跨制度"),
            self.run_id,
        ]:
            with self.assertRaisesRegex(ValueError, "请选择同项目"):
                self.compute(bad)
        with self.assertRaisesRegex(ValueError, "本批次|此批次"):
            self.compute(x, project=self.q)
        with self.assertRaisesRegex(ValueError, "空缺"):
            self.compute(x, k='["0017","EX01","03","B","CNY"]')
        self.assertEqual([r["id"] for r in self.call("gridMembers", id=self.run_id)["items"]], [x])

    def test_scope_must_not_override_detected_currency_or_duplicate_selected_columns(self):
        x = self.sample()
        for edit in (
            dict(currency="file"),
            dict(currency="g2"),
            dict(org="file"),
            dict(filters=None),
            dict(org="f0"),
            dict(note="未核实"),
            dict(filters=[dict(id="g0", values=["0018"])]),
            dict(filters=[dict(id="g2", values=["个人", "个人"])]),
            dict(filters=[dict(id="g2", values=[""])]),
            dict(filters=[dict(id="g2", values=["个人"], sql="any")]),
        ):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                self.compute(x, **edit)
        v = self.compute(
            x, filters=[dict(id="g2", values=["个人", "公司"]), dict(id="k0", values=["A", "B"])]
        )
        self.assertEqual(v["keys"], 2)

    def test_export_matches_results_binds_scope_and_rechecks_digests(self):
        key = self.sample()
        v = self.compute(key)
        args = dict(detail=key, confirmed=True, token=v["token"]) | self.focus
        with self.call("gridContributions", **args).stream as f, ZipFile(f) as z:
            data = json.loads(z.read("取值与范围.json"))
            self.assertEqual(data, v)
            table = list(csv.reader(io.StringIO(z.read("逐键贡献.csv").decode("utf-8-sig"))))
            self.assertEqual(len(table), 7)
            self.assertEqual({json.loads(v[0])[0] for v in table[1:]}, set("ABCDEF"))
            for entry in json.loads(z.read("清单.json"))["files"]:
                self.assertEqual(hashlib.sha256(z.read(entry["name"])).hexdigest(), entry["sha256"])
        for change in (dict(filters=[]), dict(confirmed=False), dict(note="更改适用口径后需要再次确认")):
            with self.assertRaises(ValueError):
                self.call("gridContributions", **(args | change))
        with batches.result(self.s, self.p, key).open("ab") as f:
            f.write(b"tamper")
        with self.assertRaisesRegex(ValueError, "校验值不一致"):
            self.compute(key)

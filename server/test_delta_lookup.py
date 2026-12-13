"""End-to-end proof joins against local CSV, XLSX and versioned workflow archives."""

import zipfile
from copy import deepcopy
from unittest import TestCase

from . import test_deltas as fixtures, materials, team, mapping_excel


class Lookup(TestCase):
    setUp = fixtures.Workflow.setUp
    call = fixtures.Workflow.call
    start = fixtures.Workflow.start
    source = fixtures.Workflow.source
    upload = fixtures.Workflow.upload
    config = fixtures.Workflow.config
    done = fixtures.Workflow.done
    again = fixtures.Workflow.again
    confirm = fixtures.Workflow.confirm
    items = fixtures.Workflow.items
    op = fixtures.Workflow.op
    scope = fixtures.Workflow.scope
    work = fixtures.Workflow.work
    req = fixtures.Workflow.req
    send = fixtures.Workflow.send
    sign = fixtures.Workflow.sign
    check_documents = fixtures.Workflow.check_documents

    def setup(self, scope=None):
        data = self.work(scope)
        data["form"].update(answers={}, references=[dict(kind="加工依据", reference="映射确认单-07")])
        return data

    def cfg(self, raw="k,10000\nl,10500\nm,5500", **opts):
        return (
            dict(
                source=self.source(raw, "独立核实.csv"),
                keys=["key"],
                amount="amt",
                kind="base",
                unit="分",
                reportDay="2026-11-30",
                fixed="CNY",
                basis="取数流水 L-26 本期人民币",
            )
            | opts
        )

    def see(self, b, config):
        return self.op("proofScan", self.maker, **b, config=config)

    def apply(self, b, cfg, keys=None):
        view = self.see(b, cfg)
        refs = keys if keys is not None else [r["ref"] for r in view["rows"] if r["ready"]]
        row = self.op(
            "proofApply", self.maker, **b, config=cfg, token=view["token"], selection=refs, confirmed=True
        )
        b["form"] = row["form"]
        return view

    def test_exact_lines_persist_recheck_material_and_disallow_edits(self):
        b = self.setup()
        cfg = self.cfg()
        v = self.apply(b, cfg)
        self.assertEqual(v["states"], {"可带入": 3})
        p = self.op("preview", **b)
        self.assertEqual(p["math"]["counts"]["balanced"], 3)
        self.assertEqual(p["missing"], [])
        proof = p["matches"][0]
        self.assertEqual({r["line"]: r["value"] for r in proof["rows"]}, {2: "100", 3: "105", 4: "55"})
        self.assertEqual(proof["config"]["basis"], cfg["basis"])
        with self.assertRaisesRegex(ValueError, "已经关联"):
            self.see(b, cfg)
        for mode in ("value", "remove", "header", "receipt", "selection", "proof"):
            tmp = deepcopy(b)
            form = tmp["form"]
            one = next(iter(form["answers"].values()))
            binding = form["lookups"]["base"]
            if mode == "value":
                one["base"] = "10"
            if mode == "remove":
                one.pop("base")
            if mode == "header":
                binding["config"]["source"]["header"] = 2
            if mode == "receipt":
                form["references"].pop()
            if mode == "selection":
                binding["selection"].append("else")
            if mode == "proof":
                binding["stamp"] = "changed"
            with self.assertRaises(ValueError):
                self.op("save", self.maker, **tmp)
        record = self.send(b, self.maker)
        doc = materials.list_files(self.s, self.p)
        original = next(r for r in doc if r["id"] == cfg["source"]["id"])
        self.assertEqual(original["uses"], 1)
        with self.assertRaisesRegex(ValueError, "原始"):
            materials.drop(self.s, self.p, original["id"])
        file = materials.verify(self.s, self.p, original)
        source = file.read_bytes()
        file.write_bytes(b"edited")
        with self.assertRaisesRegex(ValueError, "校验"):
            self.sign("approve", record, self.reviewer)
        file.write_bytes(source)
        state = self.sign("approve", record, self.reviewer)
        self.assertEqual(state["state"], "待验证")
        snap = self.op("detail", id=record["id"])
        self.assertEqual(snap["proof"]["matches"], p["matches"])
        self.check_documents(state)

        for op in ("word", "excel"):
            doc = self.op(op, id=state["id"])
            with doc.stream as stream, zipfile.ZipFile(stream) as z:
                raw = "".join(z.read(k).decode() for k in z.namelist() if k.endswith(".xml"))
                for word in [
                    "独立核实.csv",
                    "匹配来源",
                    "匹配原行",
                    "独立复算底数",
                    cfg["basis"],
                    proof["sha"],
                ]:
                    self.assertIn(word, raw)
                if op == "excel":
                    for word in ["底稿带入", "10500", proof["stamp"], "原行号"]:
                        self.assertIn(word, raw)
                else:
                    self.assertIn("复算底稿与取数依据", raw)

    def test_duplicate_foreign_period_missing_large_amount_and_explicit_zero(self):
        b = self.setup()
        cfg = self.cfg("k,10001\nk,10001\nl,1.5e3\nz,200\n,10")
        v = self.see(b, cfg)
        self.assertEqual(v["states"], {"重复键": 1, "底稿缺失": 1, "金额无效": 1})
        self.assertEqual(v["stats"]["outside"], 1)
        self.assertEqual(v["stats"]["empty"], 1)
        self.assertTrue(all("value" not in r for r in v["rows"]))
        self.assertEqual(next(r["lines"] for r in v["rows"] if r["error"] == "重复键"), [2, 3])
        with self.assertRaisesRegex(ValueError, "选中"):
            self.apply(b, cfg, [v["rows"][0]["ref"]])
        view = self.apply(b, self.cfg("k,900719925474099312345678.12345678\nl,+0.0000\nm,-1.1"))
        self.assertEqual(
            {r["value"] for r in view["rows"]}, {"9007199254740993123456.7812345678", "0", "-0.011"}
        )
        self.assertEqual(self.op("preview", **b)["math"]["counts"]["balanced"], 3)

    def test_mixed_days_filter_explicit_invalid_currency_date_and_leading_zeros(self):
        b = self.setup()
        src = self.source(
            "k,10000,20261130,CNY\nk,100,20261031,CNY\nl,10500,2026/11/30,USD\nm,5500,2026-02-30,CNY",
            "取数.csv",
            "key,amt,数据日期,币种",
        )
        cfg = self.cfg(source=src)
        with self.assertRaisesRegex(ValueError, "日期"):
            self.see(b, cfg)
        cfg["day"] = "数据日期"
        with self.assertRaisesRegex(ValueError, "币种"):
            self.see(b, cfg)
        cfg["currency"] = "币种"
        self.assertEqual(self.see(b, cfg)["states"], {"重复键": 1, "币种不符": 1, "日期无效": 1})
        cfg["onlyDay"] = True
        found = self.apply(b, cfg)
        self.assertEqual(found["states"], {"可带入": 1, "币种不符": 1, "日期无效": 1})
        self.assertEqual(found["stats"]["filtered"], 1)
        self.assertEqual(len(b["form"]["answers"]), 1)
        trial = self.setup(self.scope(self.start(self.config("001,1\n1,2", "001,3\n1,4"))))
        active = self.apply(trial, self.cfg("1,7"))
        self.assertEqual(active["states"], {"可带入": 1, "底稿缺失": 1})

    # Sort differently than the investigation and map both dimensions explicitly.
    def test_two_column_xlsx_group_currency_and_committed_run_key(self):
        pair = fixtures.test_batches.pair
        args = self.config(
            "A,1,CNY,001\nA,2,USD,002",
            "A,3,CNY,001\nA,5,USD,002",
            header="key,amt,币种,业务条线",
            keys=[pair("业务条线"), pair("key")],
            groups=[pair("币种")],
        )
        run = self.start(args)
        b = self.setup(self.scope(run))
        rows = [
            ["合成练习"],
            ["编号", "行别", "金额", "报告期", "currency"],
            ["A", "002", "5", "2026-11-30 00:00:00", "USD"],
            ["A", "001", "3", "2026-11-30", "CNY"],
        ]
        content = mapping_excel.write_workbook([dict(name="复算", rows=rows, headerRow=2)])
        doc = self.upload(content, "复算.xlsx")
        cfg = self.cfg(
            source=dict(id=doc["id"], header=2, sheet="复算"),
            keys=["行别", "编号"],
            amount="金额",
            unit="元",
            day="报告期",
            currency="currency",
        )
        for patch in [
            dict(keys=["编号"]),
            dict(keys=["编号", "编号"]),
            dict(keys=["金额", "行别"]),
            dict(unit="亿"),
            dict(reportDay="2026-11-29"),
            dict(basis=""),
        ]:
            with self.assertRaises(ValueError):
                self.see(b, cfg | patch)
        self.assertEqual(self.see(b, cfg | dict(keys=["编号", "行别"]))["states"], {"底稿缺失": 2})
        v = self.apply(b, cfg)
        self.assertEqual({r["line"]: r["currency"] for r in v["rows"]}, {3: "USD", 4: "CNY"})
        self.assertEqual(len(self.op("preview", **b)["math"]["groups"]), 2)

    def test_no_overwrite_stale_approval_and_non_destructive_detach(self):
        b = self.setup()
        cfg = self.cfg()
        v = self.see(b, cfg)
        refs = [r["ref"] for r in v["rows"]]
        b["form"]["answers"][refs[0]] = dict(base="101", receipt="手工核实")
        b["form"]["answers"][refs[1]] = dict(base=v["rows"][1]["value"], receipt="手工核实")
        with self.assertRaisesRegex(ValueError, "预检"):
            self.op(
                "proofApply", self.maker, **b, config=cfg, selection=refs, confirmed=True, token=v["token"]
            )
        with self.assertRaisesRegex(ValueError, "冲突"):
            self.apply(b, cfg, refs)
        r = self.apply(b, cfg)
        self.assertEqual(r["states"], {"同值补证": 1, "金额冲突": 1, "可带入": 1})
        self.assertEqual(b["form"]["answers"][refs[0]]["base"], "101")
        self.assertEqual(b["form"]["answers"][refs[1]]["receipt"], "手工核实")
        p = self.op("preview", **b)
        detach = dict(kind="base", confirmed=True, proof=p["digest"])
        cleared = self.op("proofDetach", **b, **detach)["form"]
        self.assertEqual(cleared["answers"][refs[0]]["base"], "101")
        self.assertEqual(cleared["answers"][refs[1]]["receipt"], "手工核实")
        self.assertEqual(cleared["answers"][refs[1]]["base"], v["rows"][1]["value"])
        self.assertNotIn(refs[2], cleared["answers"])
        self.assertFalse(cleared["lookups"])

    def test_four_distinct_inputs_dependent_removal_and_classified_evidence(self):
        b = self.setup()
        extra = self.cfg("k,1\nl,-2\nm,3", kind="ledger")
        self.assertEqual(self.see(b, extra)["states"], {"缺独立底数": 3})
        for cfg in (
            self.cfg(),
            extra,
            self.cfg("k,21\nl,20\nm,22", kind="scope"),
            self.cfg("k,5\nl,40\nm,50", kind="before"),
        ):
            self.apply(b, cfg)
        p = self.op("preview", **b)
        self.assertEqual(len(p["matches"]), 4)
        self.assertEqual(p["math"]["counts"]["manual"], 3)
        self.assertIn("调整记录", {x["kind"] for x in p["form"]["references"]})
        self.assertTrue(any("人工" in v for v in p["missing"]))
        with self.assertRaisesRegex(ValueError, "底数"):
            self.op("proofDetach", **b, kind="base", confirmed=True, proof=p["digest"])
        for k in ("ledger", "base", "scope", "before"):
            if k == "base":
                continue
            p = self.op("preview", **b)
            b["form"] = self.op("proofDetach", **b, kind=k, confirmed=True, proof=p["digest"])["form"]
        self.assertEqual(self.op("preview", **b)["missing"], [])

    def test_reuse_one_material_with_distinct_columns_but_not_same_values(self):
        b = self.setup()
        src = self.source("k,100,20\nl,104,50\nm,55,-10", "对账表.csv", "key,amt,credit")
        cfg = self.cfg(source=src)
        self.apply(b, cfg)
        with self.assertRaisesRegex(ValueError, "重复计算"):
            self.apply(b, cfg | dict(kind="ledger"))
        self.apply(b, cfg | dict(kind="ledger", amount="credit"))
        proof = self.op("preview", **b)
        self.assertEqual(len(proof["matches"]), 2)
        self.assertEqual({r["ledger"] for r in proof["math"]["items"]}, {"0.2", "0.5", "-0.1"})

    def test_project_bound_denied_to_reader_and_reject_identical_files(self):
        b = self.setup()
        saved = self.cfg()
        for op in ("proofScan", "proofApply", "proofDetach"):
            with self.assertRaises(team.Denied):
                self.op(op, self.guest, **b, config=saved)
        with self.assertRaisesRegex(ValueError, "副本"):
            self.see(b, self.cfg("k,98\nl,107\nm,50"))
        other = self.s.new_project("项目乙")["id"]
        foreign = self.upload("key,amt\nk,100", project=other)
        with self.assertRaisesRegex(ValueError, "当前项目"):
            self.see(b, self.cfg(source=dict(id=foreign["id"])))
        with self.assertRaisesRegex(ValueError, "币种"):
            self.see(b, saved | dict(fixed=""))

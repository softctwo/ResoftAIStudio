"""Offline round trip, including the exact contract between blind and scope stages."""

import base64
import copy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from scripts import loan_scope
from scripts.mapping_lab import benchmark as lab
from scripts.scenario_lab import experiment as ex, forms, loans, replay, worker
from . import mapping_excel as excel


def read(file):
    return excel.read_workbook(
        "book.xlsx", base64.b64encode(file.read_bytes()).decode()
    )["sheets"]


class Study(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.ref = self.dir / "ref"
        self.root = self.dir / "plan"
        self.inputs = self.dir / "人工"
        self.inputs.mkdir()
        self.output = self.dir / "generated"
        source = self.dir / "dictionary.csv"
        page = self.dir / "贷款借据余额明细.csv"
        loan_scope.save(source, loan_scope.dictionary())
        loan_scope.save(
            page,
            loan_scope.reference(
                9, [(0, "信贷"), (1, "自营"), (1, "联合"), (2, "在线")]
            ),
        )
        lab.prepare(page, self.ref, source)
        ex.plan(self.ref / "metadata.json", self.root)
        self.doc, self.asks = ex.read_plan(self.root)
        self.key = self.doc["targets"][0]["id"]

    def test_header_cannot_read_field_lines_sql_or_notes(self):
        for s in (
            "来源表：\nLOAN_A 甲 A\nCUSTOMER 乙 B\n关联关系：\nELSE B",
            "1、表清单\nLOAN_A 表\nCUSTOMER 乙表\n2、关联\nSELECT Other FROM BAD",
        ):
            self.assertEqual(["loan_a", "customer"], replay.header(s))
        for s in ("删除旧表\nDROP", "SELECT x FROM t", "来源表：\n科目账 X"):
            self.assertFalse(replay.header(s))

    def test_worker_rejects_hidden_inputs_and_preserves_silent_targets(self):
        forged = copy.deepcopy(self.doc)
        forged["targets"][0]["fields"][0]["answer"] = "x"
        for doc, stage in (
            (forged, "questions"),
            (dict(self.doc, answers={}), "interview"),
            (dict(self.doc, replies={}), "questions"),
            (dict(self.doc, replies={"X": {}}), "interview"),
        ):
            with self.assertRaises(ValueError):
                worker.run(doc, stage)
        revised = worker.run(dict(self.doc, replies={}), "interview")
        self.assertEqual(revised["results"], lab.load(self.root, "agent")["results"])

    def test_returned_excel_to_private_full_ledger(self):
        count = forms.forms(self.root, self.dir / "forms")
        self.assertEqual(count, 1)
        sheets = read(self.dir / "forms" / "I001.xlsx")
        meta = sheets[0]["rows"]
        for i, v in enumerate(
            ["每借据一行", "按借据和来源去重", "范围声明测试 01", "业务岗", "待确认"], 3
        ):
            meta[i][1] = v
        rows = sheets[1]["rows"]
        ids = {r[1]: r[0] for r in sheets[5]["rows"][1:]}
        for row in rows[1:]:
            row[4:] = ["纳入", "仅范围", row[3] + "在用"]
            if row[2] == ids["合成小微"]:
                split = ["R04", *row[1:3], "联合小微", "纳入", "仅范围", "只取联合贷"]
                row[6] = "自营贷款"
        rows.append(split)
        target = self.inputs / "I001.xlsx"
        target.write_bytes(excel.write_workbook(sheets))
        with self.assertRaisesRegex(ValueError, "确认"):
            forms.responses(self.root, self.inputs)
        meta[7][1] = "确认"
        target.write_bytes(excel.write_workbook(sheets))
        evidence = forms.responses(self.root, self.inputs)
        self.assertEqual(evidence["kind"], "专家确认")
        with self.assertRaises(ValueError):
            ex.submit(self.root, dict(evidence, plan="bad"), self.output)
        ex.submit(self.root, evidence, self.output)
        results = ex.score(self.root, self.output, self.ref)
        multi = results["multi/all"]
        self.assertEqual(36, multi["after"]["strict_hit"])
        self.assertEqual(9, multi["paired"]["strict_gained"])
        self.assertFalse(multi["fieldDecisions"])
        # Eight physical columns per portfolio, plus one shared customer attribute.
        self.assertEqual(3 * 8 + 1, multi["relations"]["distinct"])
        self.assertEqual(0, multi["relations"]["distinctGain"])
        report = read(self.output / "Mapping-访谈前后逐字段.xlsx")
        self.assertEqual(37, len(report[5]["rows"]))
        self.assertEqual(9, sum(r[6] == "新增命中" for r in report[5]["rows"]))
        self.assertIn("专家确认", str(report[0]))
        (self.output / "revised.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "封存"):
            ex.assess(self.root, self.output, self.ref)

    def test_replay_is_never_a_named_confirmation(self):
        data = loans.reply(self.root, loans.POLICIES[4])
        data["kind"] = "专家确认"
        with self.assertRaises(ValueError):
            ex.submit(self.root, data, self.output)
        data["kind"] = "历史范围回放"
        route = data["records"][self.key]["reply"]["routes"][0]
        route["rules"].append(dict(fid="x", kind="置空", value=""))
        with self.assertRaisesRegex(ValueError, "不接受字段"):
            ex.submit(self.root, data, self.output)

    def test_same_metadata_four_policies_do_not_choose_from_gold(self):
        results = loans.run(self.dir / "loans")
        self.assertEqual(6, len(results))
        self.assertEqual([3, 3, 3, 3], [v["before"]["pred"] for v in results[2:]])
        self.assertEqual([3, 2, 4, 1], [v["after"]["pred"] for v in results[2:]])
        self.assertEqual([9, 0, 0, 0], [v["before"]["whole_hit"] for v in results[2:]])
        self.assertEqual([9] * 4, [v["after"]["whole_hit"] for v in results[2:]])

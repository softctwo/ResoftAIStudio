"""Follow actual CSV line starts through a confirmed merge and independent ETL evidence."""

from unittest import TestCase

from . import materials, test_extract_merge as tm, test_extracts as ts


class Trace(TestCase):
    setUp = tm.Merges.setUp
    upload = tm.Merges.upload
    op = tm.Merges.op
    done = tm.Merges.done
    prepare = ts.ExtractTests.prepare
    start = ts.ExtractTests.start
    lab = tm.Merges.lab
    demo = tm.Merges.demo
    submit_lab = tm.Merges.submit_lab
    plan = tm.Merges.plan
    run_check = tm.Merges.run_check
    publish = tm.Merges.publish

    def test_loan_case_cross_checks_amount_column_group_and_source_anchors(self):
        result = self.publish(self.lab())
        doc = result["output"]
        self.assertEqual(doc["etlKeys"], ["account_id", "as_of"])
        self.assertEqual(doc["etlDate"], "2026-11-30")
        row = self.op("outputTrace", material=doc["id"], line=9)
        self.assertEqual(row["scene"], "LOAN_B")
        self.assertEqual(row["merge"]["id"], result["id"])
        self.assertEqual(row["merge"]["review"], result["review"])
        self.assertEqual(row["id"], result["config"]["parts"][1]["id"])
        self.assertEqual([row[k] for k in ("pos", "seq", "version", "line")], [8, 2, 2, 9])
        self.assertEqual(row["businessKey"], ["000008", "2026-11-30"])
        field = row["fields"][4]
        self.assertEqual(
            [field[k] for k in ("rule", "sourceField", "value", "rowNo")],
            ["分转元", "balance_fen", "8126.36", 12],
        )
        src = row["sources"][0]
        self.assertEqual(src["line"], 9)
        columns = {v["column"]: v["value"] for v in src["columns"]}
        self.assertEqual(columns["balance_fen"], "812636")
        self.assertNotIn("principal_fen", columns)
        with self.assertRaisesRegex(ValueError, "当前项目"):
            self.op("outputTrace", material=doc["id"], line=9, project=self.q)
        with self.assertRaisesRegex(ValueError, "直接产出"):
            self.op("outputTrace", material=result["config"]["sources"][0]["spec"]["id"], line=9)
        with self.assertRaisesRegex(ValueError, "起始行"):
            self.op("outputTrace", material=doc["id"], line=18)
        path = self.s.root / self.p / "inputs" / src["sha"]
        path.write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.op("outputTrace", material=doc["id"], line=9)

    def test_single_run_fallback_binding_and_multiline_source_and_output(self):
        plan = self.op("plan", scene="S01")
        fields = plan["sources"][0]["fields"]
        base = dict(ID_TYPE="A", PHONE="", OPEN_DATE="20261129", CAP_FEN="12345", CCY="cny")
        raw = ",".join(fields) + ",备注\n" + ",".join(base.get(k, "01") for k in fields) + ',"禁止\n输出"\n'
        raw += (
            ",".join((base | dict(CUST_ID="02", PHONE="second")).get(k, "02") for k in fields)
            + ",备注不参与\n"
        )
        a = self.upload(raw)
        b = self.upload('CUST_ID,电话\n01,"two\nlines"\n02,backup\n')
        run = self.start(
            scene="S01",
            digest=self.op("review")["digest"],
            bindings=[
                dict(key="t_cust", source=dict(id=a["id"])),
                dict(key="t_addr", source=dict(id=b["id"]), columns=dict(MOBILE="电话")),
            ],
        )
        doc = run["output"]
        self.assertTrue(materials.verify(self.s, self.p, doc).exists())
        first = self.op("outputTrace", material=doc["id"], line=2)
        self.assertIsNone(first["merge"])
        self.assertEqual(first["fields"][7]["applied"], "empty")
        self.assertEqual(first["fields"][7]["value"], "two\nlines")
        self.assertEqual(first["fields"][7]["relatedField"], "MOBILE")
        self.assertNotIn("禁止", str(first))
        with self.assertRaisesRegex(ValueError, "起始行"):
            self.op("outputTrace", material=doc["id"], line=3)
        second = self.op("outputTrace", material=doc["id"], line=4)
        self.assertEqual(second["seq"], 2)
        self.assertEqual(second["fields"][7]["value"], "second")
        self.assertFalse(second["fields"][7]["applied"])
        self.assertEqual([s["line"] for s in second["sources"]], [4, 4])
        self.assertIn(dict(field="MOBILE", column="电话", value="backup"), second["sources"][1]["columns"])

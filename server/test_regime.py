"""一表通与可信区口径样板、报送时效和资源层规则测试。全部使用合成数据。"""

import base64
import io
import tempfile
import unittest

from . import access, mapping_engine, mapping_excel, regime, regime_catalog as catalog, regime_check as check
from . import standard_spec as spec
from . import workbench


class RegimeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.service = workbench.Workbench(tmp.name)
        self.addCleanup(self.service.workers.shutdown)
        self.project = self.service.new_project("口径演练组")["id"]

    def run_op(self, op, **args):
        return regime.handle(self.service, dict(project=self.project, op=op) | args)

    def test_catalog_covers_public_tables_and_sources(self):
        index = catalog.index()
        ybt = next(item for item in index["items"] if item["id"] == "ybt-2.0")
        trusted = next(item for item in index["items"] if item["id"] == "trusted-2.0")
        self.assertEqual(ybt["tables"], 90)
        self.assertGreaterEqual(ybt["fields"], 2300)
        self.assertEqual(trusted["tables"], 9)
        self.assertIn("一表通", index["crossSample"])
        self.assertIn("1104", index["crossSample"])
        org = catalog.table("ybt-2.0", "T_1_1")
        self.assertEqual(org["label"], "机构信息")
        self.assertEqual(org["schedule"]["national"]["sla"], "T+3")
        self.assertTrue(any(field[0] == "SFJJGDM" for field in org["fields"]))
        self.assertTrue(any("2.0" in source for source in ybt["sources"]))
        flags = {field[0]: field[4] for field in org["fields"]}
        for n in range(2, 16):
            self.assertEqual(flags[f"A0100{n:02d}"], "Y")
        self.assertEqual(flags["A010001"], "Y")
        self.assertEqual(flags["A010016"], "N")
        self.assertEqual(flags["A010018"], "N")
        pending = catalog.effective_fields(
            dict(label="合成待核实表", fields=[["SYN_C", "合成条件项", "VARCHAR(8)", "N", "C"], ["SYN_X", "合成未声明项", "VARCHAR(8)", "N"]])
        )
        self.assertEqual([row[4] for row in pending], ["C", "C"])

    def test_standard_workbook_roundtrip(self):
        book = catalog.standard_workbook("ybt-2.0", ["T_1_1", "T_1_2", "T_8_1"])
        encoded = base64.b64encode(book).decode()
        tables = spec.from_file(None, dict(name="标准接口.xlsx", encoded=encoded))
        self.assertEqual([t["table"] for t in tables], ["T_1_1", "T_1_2", "T_8_1"])
        self.assertGreaterEqual(len(tables[0]["fields"]), 20)
        required = {field[0]: field[4] for field in tables[0]["fields"]}
        self.assertEqual(required["A010002"], "Y")
        self.assertEqual(required["A010016"], "N")
        full = catalog.standard_workbook("ybt-2.0")
        parsed = spec.from_file(None, dict(name="全量.xlsx", encoded=base64.b64encode(full).decode()))
        self.assertEqual(len(parsed), 90)

    def test_mapping_and_interview_templates(self):
        mapping = mapping_excel.read_workbook(
            "mapping.xlsx", base64.b64encode(catalog.mapping_workbook("ybt-2.0", ["T_1_1"])).decode()
        )
        names = [sheet["name"] for sheet in mapping["sheets"]]
        for required in ("目标表目录", "目标字段", "取数场景", "字段映射", "报送安排", "访谈提纲"):
            self.assertIn(required, names)
        fields = next(sheet["rows"] for sheet in mapping["sheets"] if sheet["name"] == "目标字段")
        flags = {row[2]: row[6] for row in fields[1:]}
        self.assertEqual(flags["A010002"], "Y")
        self.assertEqual(flags["A010016"], "N")
        interview = mapping_excel.read_workbook(
            "interview.xlsx",
            base64.b64encode(catalog.interview_workbook("trusted-2.0", ["T_CD_LEDGER_DATA"])).decode(),
        )
        self.assertEqual(interview["sheets"][0]["name"], "接口目录")
        text = "\n".join(cell for sheet in interview["sheets"] for row in sheet["rows"] for cell in row)
        self.assertIn("T_CD_LEDGER_DATA", text)
        self.assertNotIn("电话", text)
        org_interview = mapping_excel.read_workbook(
            "interview-org.xlsx",
            base64.b64encode(catalog.interview_workbook("ybt-2.0", ["T_1_1"])).decode(),
        )
        org_fields = next(sheet["rows"] for sheet in org_interview["sheets"] if sheet["name"] == "字段确认")
        org_flags = {row[1]: row[5] for row in org_fields[1:]}
        self.assertEqual(org_flags["A010002"], "Y")
        self.assertEqual(org_flags["A010016"], "N")

    def test_schedule_timeliness(self):
        ok = check.schedule_check(
            [dict(table="T_1_1", dataDate="2026-11-30", submitDate="2026-12-03", load="全量", freq="按日")],
            "全国性银行",
        )
        self.assertEqual(ok["issues"], 0)
        late = check.schedule_check(
            [dict(table="T_1_1", dataDate="2026-11-30", submitDate="2026-12-04")],
            "全国性银行",
        )
        self.assertGreaterEqual(late["issues"], 1)
        local = check.schedule_check(
            [dict(table="T_1_1", dataDate="2026-11-30", submitDate="2026-12-02")],
            "地方法人机构",
        )
        self.assertGreaterEqual(local["issues"], 1)
        skipped = check.schedule_check(
            [dict(code="5.4", dataDate="2026-11-30", submitDate="2026-12-01")],
            "全国性银行",
        )
        self.assertTrue(any("不报送" in item["message"] for item in skipped["findings"]))

    def test_resource_rules_and_reconcile(self):
        pack = check.samples()
        clean = check.inspect_resource(check.csv_text(pack["current"]), check.csv_text(pack["staff"]))
        self.assertEqual(clean["issues"], 0)
        broken = check.inspect_resource(check.csv_text(pack["broken"]), check.csv_text(pack["staff"]))
        self.assertGreaterEqual(broken["issues"], 3)
        rules = {item["rule"] for item in broken["findings"]}
        self.assertIn("JYA01-6", rules)
        self.assertIn("JYA01-38", rules)
        compared = check.reconcile(check.csv_text(pack["current"]), check.csv_text(pack["history"]))
        self.assertEqual(compared["issues"], 2)
        self.assertEqual(len(compared["added"]), 1)
        self.assertEqual(compared["changed"][0]["fields"], ["A010005"])

    def test_mapping_journey_and_http_ops(self):
        report = mapping_engine.run(check.demo_mapping_rows(), 3)
        self.assertEqual(report["issues"], 0)
        journey = self.run_op("journey")
        self.assertEqual(journey["path"], "源表联调 → 资源层规则检查 → 历史差异回查")
        self.assertGreater(journey["inspect"]["issues"], 0)
        self.assertGreater(journey["reconcile"]["issues"], 0)
        download = self.run_op("download", kind="standard", catalog="ybt-2.0", tables=["T_1_1"])
        with download.stream:
            content = download.stream.read()
        self.assertTrue(content.startswith(b"PK"))
        sample = self.run_op("download", kind="sample")
        with sample.stream:
            text = sample.stream.read().decode()
        self.assertIn("A010001", text)
        self.assertIn("示例法人机构", text)

    def test_synthetic_path_results_carry_unclosable_drill_mark(self):
        journey = self.run_op("journey")
        self.assertTrue(journey["drill"])
        self.assertFalse(journey["drillClosable"])
        self.assertIn("合成演练", journey["drillMark"])
        self.assertIn("不能作为客户数据已核对依据", journey["drillMark"])
        inspected = self.run_op("inspect")
        self.assertTrue(inspected["drill"])
        self.assertFalse(inspected["drillClosable"])
        self.assertEqual(inspected["drillMark"], journey["drillMark"])
        compared = self.run_op("reconcile")
        self.assertTrue(compared["drill"])
        self.assertFalse(compared["drillClosable"])
        self.assertEqual(compared["drillMark"], journey["drillMark"])

    def test_project_csv_inspect_is_not_marked_as_synthetic_drill(self):
        pack = check.samples()
        inspected = self.run_op(
            "inspect",
            org=check.csv_text(pack["current"]),
            staff=check.csv_text(pack["staff"]),
        )
        self.assertFalse(inspected.get("drill"))
        self.assertNotIn("drillMark", inspected)
        compared = self.run_op(
            "reconcile",
            current=check.csv_text(pack["current"]),
            history=check.csv_text(pack["history"]),
        )
        self.assertFalse(compared.get("drill"))
        self.assertNotIn("drillMark", compared)
        partial = self.run_op("inspect", org=check.csv_text(pack["current"]))
        self.assertTrue(partial["drill"])
        self.assertFalse(partial["drillClosable"])

    def test_official_pack_does_not_clear_synthetic_drill_mark(self):
        self.run_op(
            "import",
            pack=dict(
                title="合成正式口径",
                source="项目组确认的合成口径",
                versionDate="2026-06-30",
                catalog="ybt-2.0",
            ),
        )
        journey = self.run_op("journey")
        self.assertTrue(journey["drill"])
        self.assertFalse(journey["drillClosable"])
        self.assertIn("合成演练", journey["drillMark"])

    def test_index_via_handle(self):
        index = self.run_op("index")
        self.assertEqual(len(index["tables"]), 90)
        detail = self.run_op("table", catalog="trusted-2.0", table="T_CD_LEDGER_DATA")
        self.assertEqual(detail["table"], "T_CD_LEDGER_DATA")
        resource = self.run_op("table", catalog="trusted-2.0", table="1.1")
        self.assertEqual(resource["table"], "T_1_1")

    def test_role_mapping(self):
        for op, role in (
            ("index", "read"),
            ("table", "read"),
            ("schedule", "read"),
            ("inspect", "read"),
            ("reconcile", "read"),
            ("journey", "read"),
            ("download", "internal"),
            ("status", "read"),
            ("import", "mapping"),
        ):
            self.assertEqual(access.action("/api/regime", dict(op=op))[0], role)

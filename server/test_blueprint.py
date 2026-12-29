"""From a synthetic wide interview workbook through multi-scenario SQL and data testing."""

import base64
import csv
import io
import json
import sqlite3
import unittest
from contextlib import closing

from server import analysis_tools, blueprint, mapping_excel, mapping_store


def csv_file(name, rows):
    stream = io.StringIO()
    csv.writer(stream).writerows(rows)
    return dict(name=f"{name}.csv", encoded=base64.b64encode(stream.getvalue().encode()).decode())


def exercise():
    first = ["过滤条件：渠道甲", "源系统", "表英文名称", "字段英文名称", "加工逻辑", "默认值", "源类型"]
    second = ["过滤条件：渠道乙", *[f"{column}.1" for column in first[1:]]]
    fields = [
        [
            "1",
            "request_id",
            "申请编号",
            "VARCHAR2(20)",
            "PK",
            "f",
            "按甲渠道筛选",
            "甲",
            "DEMO_A a",
            "a.req_no",
            "直取",
            "",
            "VARCHAR2(20)",
            "按乙渠道筛选",
            "乙",
            "DEMO_B b",
            "b.ref_no",
            "直取",
            "",
            "VARCHAR2(20)",
        ],
        [
            "2",
            "label",
            "名称",
            "VARCHAR2(20)",
            "",
            "f",
            "",
            "甲",
            "DEMO_A a",
            "a.tag",
            "TRIM(a.tag)",
            "",
            "VARCHAR2(20)",
            "",
            "乙",
            "DEMO_B b",
            "b.code",
            "转小写",
            "",
            "VARCHAR2(20)",
        ],
        [
            "3",
            "balance",
            "申请金额",
            "NUMBER(18,2)",
            "",
            "f",
            "",
            "甲",
            "DEMO_A a",
            "a.fee",
            "分转元",
            "",
            "INTEGER",
            "",
            "乙",
            "DEMO_B b",
            "b.amount",
            "分转元",
            "",
            "INTEGER",
        ],
        [
            "4",
            "kind",
            "渠道标识",
            "CHAR(1)",
            "",
            "f",
            "",
            "",
            "",
            "",
            "常量",
            "A",
            "",
            "",
            "",
            "",
            "",
            "常量",
            "B",
            "",
        ],
        [
            "5",
            "batch",
            "批次日",
            "INT",
            "PK",
            "f",
            "",
            "",
            "",
            "",
            "当期日期",
            "20260131",
            "",
            "",
            "",
            "",
            "",
            "当期日期",
            "20260131",
            "",
        ],
    ]
    return [
        csv_file(
            "接口目录",
            [["接口说明"], ["领域", "备注", "目标表", "表中文名"], ["演练", "", "RPT_DEMO", "教学样表"]],
        ),
        csv_file(
            "教学样表",
            [["编号", "字段名称", "中文名称", "类型", "主键", "是否可空", *first, *second], *fields],
        ),
    ]


def scenario(tabs, scene):
    """Resolve foreign keys in the same way as the desktop spreadsheet editor."""

    def records(name):
        rows = tabs[name]
        return [dict(zip(rows[0], row)) for row in rows[1:]]

    targets = {r["表ID"]: r["目标表"] for r in records("目标表目录")}
    fields = {r["字段ID"]: r for r in records("目标字段")}
    sources = {(r["源系统"], r["源表"], r["源字段"]): r for r in records("源字段目录")}
    scenarios = {r["场景ID"]: r for r in records("取数场景")}
    rules = []
    for i, row in enumerate(records("字段映射"), 2):
        if row["场景ID"] != scene:
            continue
        f = fields[row["字段ID"]]
        definition = sources.get((row["源系统"], row["源表"], row["源字段"]), {})
        rules.append(
            dict(
                sheet="字段映射",
                rowNo=i,
                targetTable=targets[f["表ID"]],
                targetField=f["目标字段"],
                targetType=f["数据类型"],
                key=f["主键"],
                required=f["必填"],
                sourceTable=row["源表"],
                sourceField=row["源字段"],
                sourceType=definition.get("数据类型", ""),
                rule=row["加工逻辑"],
                defaultValue=row["默认值"],
                filter=scenarios[scene]["过滤条件"],
            )
        )
    return rules


def execute(rows, count="4"):
    snapshot = dict(format="mapping-v1", rows=rows, scope="虚构场景字段投影")
    return mapping_store.execute(dict(mapping=json.dumps(snapshot, ensure_ascii=False), count=count))


class BlueprintTests(unittest.TestCase):
    def test_two_scenarios_roundtrip_and_execute_separately(self):
        raw = mapping_excel.read_csv_sheets(exercise())
        sheets = blueprint.convert(raw)["sheets"]
        self.assertEqual(len(sheets), len(blueprint.LAYOUT) + 2)
        encoded = base64.b64encode(mapping_excel.write_workbook(sheets)).decode()
        reloaded = blueprint.convert(mapping_excel.read_workbook("exercise.xlsx", encoded))
        tabs = {sheet["name"]: sheet["rows"] for sheet in reloaded["sheets"]}
        self.assertEqual(len(tabs["目标字段"]), 6)
        self.assertEqual(len(tabs["字段映射"]), 11)
        self.assertEqual(tabs["目标表目录"][1][1], "RPT_DEMO")
        self.assertEqual(tabs["字段映射"][6][-2:], ["教学样表", "2"])
        self.assertEqual([r[2] for r in tabs["取数场景"][1:]], ["渠道甲", "渠道乙"])
        for i, letter in enumerate(("A", "B"), 1):
            with self.subTest(scene=i):
                fields = scenario(tabs, tabs["取数场景"][i][0])
                checked = mapping_store.inspect(fields)
                self.assertEqual(checked["summary"]["errorCount"], 0)
                self.assertEqual(len(checked["eligible"]), 5)
                self.assertTrue(any(issue["field"] == "filter" for issue in checked["issues"]))
                result = execute(fields)
                self.assertEqual(result["issues"], 0)
                self.assertIn(f"DEMO_{letter}", result["content"])
                self.assertNotIn("按甲渠道筛选", result["content"])
                self.assertNotIn("按乙渠道筛选", result["content"])
                with closing(sqlite3.connect(":memory:")) as db:
                    db.executescript(result["content"])
                    actual = db.execute("SELECT label,balance,kind,batch FROM RPT_DEMO").fetchall()
                self.assertEqual(len(actual), 4)
                self.assertEqual(actual[1], ("V0002" if letter == "A" else "v0002", "0.09", letter, 20260131))
                report = analysis_tools.run(
                    "test",
                    dict(
                        data=result["generatedData"],
                        rules="id,field,check,arg,message\nU,request_id,unique_with,batch,批次内编号唯一\n"
                        f"K,kind,is,{letter},渠道一致\nM,balance,money,,有效金额",
                    ),
                )
                self.assertEqual(report["issues"], 0)

    def test_partial_preview_only_executes_eligible_subset(self):
        raw = mapping_excel.read_csv_sheets(exercise())
        tabs = {s["name"]: s["rows"] for s in blueprint.convert(raw)["sheets"]}
        fields = scenario(tabs, tabs["取数场景"][1][0])
        fields[1]["rule"] = "待访谈确认"
        fields[2]["rule"] = ""
        result = mapping_store.inspect(fields)
        self.assertEqual(result["eligible"], [2, 5, 6])
        self.assertNotIn('"label"', result["sql"])
        self.assertNotIn('"balance"', result["sql"])
        with self.assertRaises(ValueError):
            execute(fields)
        subset = execute([row for row in fields if row["rowNo"] in result["eligible"]])
        self.assertEqual(subset["columns"], ["request_id", "kind", "batch", "校验"])

    def test_maximum_width_generated_data_can_flow_to_checks(self):
        source = [["target", "source", "type", "transform"]]
        source.extend([f"dest_{n}", f"src_{n}", "TEXT", "COPY"] for n in range(512))
        raw = mapping_excel.read_csv_sheets([csv_file("DEMO_WIDE", source)])
        tabs = {s["name"]: s["rows"] for s in blueprint.convert(raw)["sheets"]}
        fields = scenario(tabs, tabs["取数场景"][1][0])
        output = execute(fields, "2")
        self.assertEqual(len(output["columns"]), 513)
        payload = dict(
            data=output["generatedData"], rules="id,field,check,arg,message\nR,dest_511,required,,末列非空"
        )
        self.assertEqual(analysis_tools.run("test", payload)["issues"], 0)
        overflow = "\n".join(
            [line + "".join(f",x{n}" for n in range(1600)) for line in output["generatedData"].splitlines()]
        )
        with self.assertRaisesRegex(ValueError, "2048"):
            analysis_tools.run("test", payload | dict(data=overflow))


class WorkbookChoicesTests(unittest.TestCase):
    def test_validation_is_built_from_our_own_options(self):
        import zipfile
        from xml.etree import ElementTree as ET

        binary = mapping_excel.write_workbook(blueprint.sample())
        with zipfile.ZipFile(io.BytesIO(binary)) as package:
            tab = ET.fromstring(package.read("xl/worksheets/sheet4.xml"))
            rule = tab.find(".//{*}dataValidation")
            self.assertEqual(rule.get("sqref"), "F2:F25000")
            self.assertIn("字典转换", rule.find("{*}formula1").text)
        imported = blueprint.convert(
            mapping_excel.read_workbook("sample.xlsx", base64.b64encode(binary).decode())
        )
        self.assertEqual([x["rows"] for x in imported["sheets"]], [x["rows"] for x in blueprint.sample()])

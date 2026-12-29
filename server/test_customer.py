"""Customer dictionary snapshots are private, traceable and safe to reuse within the project."""

import csv
import hashlib
import io
import json
import tempfile
import unittest
import zipfile

from . import (
    blueprint,
    customer,
    extracts,
    report,
    mapping_excel,
    mapping_store,
    materials,
    meta_snapshot,
    operations,
    workbench,
    worklist,
)

BASE = """table,field,type,name,nullable,pk
T_LEDGER,acct_no,VARCHAR(60),账户标识,N,Y
T_LEDGER,balance_fen,NUMBER(18),余额分,N,N
T_LEDGER,biz_date,CHAR(8),业务日,N,Y
T_LEDGER,gl_item,VARCHAR(10),科目代码,N,N
T_LEDGER,branch_no,CHAR(6),机构编码,N,N
T_LEDGER,ccy,CHAR(3),币种,N,N
T_LOOKUP,code,TEXT,其他系统字段,Y,N
"""
NEW = (
    BASE.replace("VARCHAR(60)", "VARCHAR(12)")
    .replace("币种,N,N", "币种,Y,N")
    .replace("T_LEDGER,gl_item,VARCHAR(10),科目代码,N,N", "T_LEDGER,aux_code,CHAR(8),辅助代码,Y,N")
)
BIND = dict(table="table", field="field", type="type", name="name", nullable="nullable", key="pk")


class DefinitionTests(unittest.TestCase):
    def test_flags_physical_names_and_types(self):
        opts = dict(
            columns=dict(
                table="T",
                field="F",
                type="D",
                length="L",
                precision="P1",
                scale="S",
                nullable="N",
                key="K",
                schema="P",
                system="A",
            ),
            system="系统",
            fillDown=True,
            fixed="",
        )
        headers = "T F D L S N K P A P1".split()
        source = [
            ["LOAN", "LOAN_ID", "varchar", "32", "", "否", "是", "ODS", "系统"],
            ["", "AMT", "number", "16", "2", "NO", "0", "", ""],
            ["", "ID", "text", "", "", "yes", "Y", "", ""],
            ["", "S", "decimal(5,2)", "16", "3", "", "", "", ""],
            ["", "SS", "text", "", "", "", "", "", "其他"],
            ["", "YY", "x;", "", "", "", "", "", ""],
            ["", "AMT", "number", "16", "2", "NO", "0", "", ""],
            ["", "AMT", "number", "18", "2", "NO", "0", "", ""],
        ]
        for row in source:
            row.append(row[3] if row[2] == "number" else "")
        result, info = meta_snapshot.parse(headers, enumerate(source, 2), opts)
        self.assertEqual(info["duplicates"], 1)
        self.assertEqual(info["invalid"], 5)
        self.assertEqual(result["ods.loan.amt"].type, "NUMBER(16,2)")
        self.assertEqual(result["ods.loan.loan_id"].type, "VARCHAR(32)")
        self.assertIn("第 3 行", info["errors"][-1]["message"])
        self.assertEqual([v["line"] for v in info["errors"]], [4, 5, 6, 7, 9])

    def test_flags_names_over_mapping_limit(self):
        opts = dict(
            columns=dict(table="T", field="F", type="D", name="N", nullable="K"),
            system="系统",
            fillDown=False,
            fixed="",
        )
        headers = ["T", "F", "D", "N", "K"]
        long_table = "T" + "A" * 64
        long_field = "F" + "B" * 64
        source = [
            [long_table, "ACCT_NO", "VARCHAR(24)", "账户编号", "N"],
            ["T_LEDGER", long_field, "DECIMAL(18,2)", "金额", "Y"],
            ["T_LEDGER", "BIZ_DATE", "DATE", "业务日期", "N"],
        ]
        result, info = meta_snapshot.parse(headers, enumerate(source, 2), opts)
        self.assertEqual(info["invalid"], 0)
        self.assertEqual(info["fields"], 3)
        self.assertEqual(info["warnCount"], 2)
        messages = [item["message"] for item in info["warnings"]]
        self.assertTrue(all("超过 Mapping 编译上限 64" in text for text in messages))
        self.assertIn(long_table.casefold() + ".acct_no", result)
        self.assertIn("t_ledger." + long_field.casefold(), result)

    def test_numeric_scale_and_compatible_change(self):
        def col(t):
            return meta_snapshot.Column(2, "T", "AMT", t)

        self.assertEqual(meta_snapshot.change(col("DECIMAL(9,2)"), col("DECIMAL(10,4)"))[1], "高")
        self.assertEqual(meta_snapshot.change(col("DECIMAL(9,2)"), col("DECIMAL(8,1)"))[1], "高")
        self.assertEqual(meta_snapshot.change(col("DECIMAL(9,2)"), col("DECIMAL(11,4)"))[1], "关注")
        self.assertEqual(meta_snapshot.change(col("DATE"), col("INT"))[1], "高")


class CustomerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.s = workbench.Workbench(temp.name)
        self.addCleanup(self.s.workers.shutdown)
        self.p = self.s.new_project("字典甲组")["id"]
        self.q = self.s.new_project("字典乙组")["id"]

    def op(self, op, **body):
        return customer.handle(self.s, dict(actor="实施甲", op=op, project=self.p, confirmed=True) | body)

    def upload(self, raw=BASE, project=None):
        data = raw.encode()
        return materials.store(self.s, project or self.p, "系统.csv", len(data), io.BytesIO(data))

    def args(self, raw=BASE, **opts):
        return dict(system="核心", source=dict(id=self.upload(raw)["id"]), columns=BIND) | opts

    def ready(self, raw=BASE, **opts):
        args = self.args(raw, **opts)
        info = self.op("preview", **args)
        self.assertFalse(info["errors"], info)
        return args | dict(token=info["token"], parent=info["parent"])

    def save(self, raw=BASE, **opts):
        return self.op("save", **self.ready(raw, acceptRemoved=True, **opts))["id"]

    def book(self, edit=lambda b: None):
        data = dict(name="合成工作簿.xlsx", sheets=blueprint.sample())
        edit(data)
        mapping_store.save(self.s, self.p, data, 0, "V1")
        return data

    def test_immutable_versions_project_scope_and_lost_update(self):
        cfg = self.ready()
        with self.assertRaisesRegex(ValueError, "授权"):
            self.op("save", **cfg, confirmed=False)
        with self.assertRaisesRegex(ValueError, "授权"):
            self.op("save", **(cfg | dict(system="其他")))
        with self.assertRaisesRegex(ValueError, "本项目|当前项目"):
            self.op("preview", **cfg, project=self.q)
        a = self.op("save", **cfg)["id"]
        with self.assertRaisesRegex(ValueError, "基线已变化"):
            self.op("save", **cfg)
        with self.assertRaisesRegex(ValueError, "项目"):
            self.op("detail", id=a, project=self.q)
        with self.assertRaisesRegex(ValueError, "使用|保留"):
            materials.drop(self.s, self.p, cfg["source"]["id"])
        self.assertTrue(
            self.op("preview", **self.args(BASE + "T_LEDGER,ccy,CHAR(3),币种,N,N\n"))["duplicate"]
        )
        with self.assertRaisesRegex(ValueError, "一致"):
            self.op("save", **self.ready())
        new = self.ready(NEW)
        with self.assertRaisesRegex(ValueError, "全量替换"):
            self.op("save", **new)
        b = self.op("save", **new, acceptRemoved=True)["id"]
        version = self.op("detail", id=b)
        stats = version["asset"]["summary"]
        self.assertEqual((stats["added"], stats["removed"], stats["modified"], stats["high"]), (1, 1, 2, 3))
        self.assertFalse(self.op("detail", id=a)["latest"])
        self.assertEqual(self.op("fields", id=a)["total"], 7)
        self.assertEqual(self.op("fields", id=b, view="changed")["total"], 4)
        self.assertEqual(self.op("fields", id=b, view="risk")["total"], 3)
        updated = self.op("fields", id=b, q="账户")["items"][0]
        self.assertEqual(updated["previous"]["type"], "VARCHAR(60)")
        self.assertEqual(updated["type"], "VARCHAR(12)")
        gone = self.op("fields", id=b, view="移除")["items"][0]
        self.assertEqual(gone["field"], "gl_item")
        self.assertEqual(self.op("fields", id=b, q="科目代码")["total"], 0)
        self.assertEqual(self.op("versions", project=self.q)["items"], [])
        c = self.save(system="其他系统")
        self.assertEqual(self.op("detail", id=c)["asset"]["version"], 1)
        restored = self.save()
        self.assertEqual(self.op("detail", id=restored)["asset"]["version"], 3)

    def test_import_untrusted_columns_and_conflicting_values(self):
        duplicate = BASE + "T_LEDGER,ccy,INT,币种,N,N\n"
        args = self.args(duplicate)
        info = self.op("preview", **args)
        self.assertEqual(info["summary"]["invalid"], 1)
        with self.assertRaisesRegex(ValueError, "修复"):
            self.op("save", **args, token=info["token"], parent="")
        with self.assertRaisesRegex(ValueError, "不同"):
            self.op("preview", **(args | dict(columns=dict(BIND, name="field"))))
        self.assertEqual(self.op("versions")["items"], [])

    def test_excel_named_sheet_single_table(self):
        cells = mapping_excel.write_workbook(
            [
                dict(
                    name="表结构",
                    headerRow=2,
                    rows=[["样例", "", ""], ["列", "类型", "中文名"], ["AREA", "CHAR(2)", "地区"]],
                )
            ]
        )
        doc = materials.store(self.s, self.p, "数据.xlsx", len(cells), io.BytesIO(cells))
        opts = dict(
            system="数仓",
            source=dict(id=doc["id"], header=2, sheet="表结构"),
            columns=dict(field="列", type="类型", name="中文名"),
            fixed="ODS.AREA_TABLE",
        )
        info = self.op("preview", **opts)
        key = self.op("save", **opts, parent="", token=info["token"])["id"]
        self.assertEqual(self.op("fields", id=key)["items"][0]["table"], "ODS.AREA_TABLE")

    def test_exact_references_missing_definitions_unresolved_alias_and_scope(self):
        def edit(d):
            d["sheets"][2]["rows"][-1][3] = "biz_date = :day8"
            d["sheets"][3]["rows"][-2][2] = ""

        self.book(edit)
        self.save()
        b = self.save(NEW)
        trace = self.op("impact", id=b, book=1)
        self.assertTrue(any(x["role"] == "过滤条件" for x in trace["items"]))
        self.assertTrue(any(x["status"] == "待认领" and x["field"] == "balance_fen" for x in trace["items"]))
        self.assertTrue(any(x["field"] == "gl_item" and x["status"] == "未匹配" for x in trace["items"]))
        lines = self.op("impact", id=b, book=1, address="T_LEDGER.acct_no")
        self.assertEqual(lines["items"][0]["targetField"], "account_id")
        self.assertEqual(lines["items"][0]["status"], "定义变化")
        with self.assertRaisesRegex(ValueError, "工作簿"):
            self.op("impact", id=b, book=2)

    def test_adoption_keeps_ods_provenance_and_checks_both_versions(self):
        def edit(d):
            next(r for r in d["sheets"][4]["rows"] if r[2] == "acct_no")[6:8] = ["ODS_OTHER", "CUSTOM_ID"]

        old = self.book(edit)
        a = self.save()
        diff = self.op("proposal", id=a, mode="linked", overwrite=True)
        self.assertEqual(diff["summary"]["matched"], 6)
        self.assertGreater(diff["summary"]["updated"], 0)
        with self.assertRaisesRegex(ValueError, "参数"):
            self.op("adopt", id=a, mode="all", overwrite=True, token=diff["token"])
        result = self.op("adopt", id=a, mode="linked", overwrite=True, token=diff["token"])
        self.assertEqual(result["book"], 2)
        self.assertEqual(mapping_store.load(self.s, self.p, 1)["book"], old)
        new = mapping_store.load(self.s, self.p, 2)["book"]
        changed = next(r for r in new["sheets"][4]["rows"] if r[2] == "acct_no")
        self.assertEqual(changed[4], "VARCHAR(60)")
        self.assertEqual(changed[6:8], ["ODS_OTHER", "CUSTOM_ID"])
        self.assertEqual(old["sheets"][:4], new["sheets"][:4])
        self.assertEqual(len(self.op("detail", id=a)["history"]), 1)
        with self.assertRaisesRegex(ValueError, "基线已更新"):
            self.op("adopt", id=a, mode="linked", overwrite=True, token=diff["token"])
        self.save(NEW)
        with self.assertRaisesRegex(ValueError, "最新字典"):
            self.op("proposal", id=a, mode="all")

    def test_first_adoption_scoped_export_and_search(self):
        key = self.save(BASE.replace("余额分", "=2+3"))
        proposed = self.op("proposal", id=key, mode="table", table="T_LEDGER")
        self.assertEqual(proposed["summary"]["added"], 6)
        result = self.op("adopt", id=key, mode="table", table="T_LEDGER", token=proposed["token"])
        self.assertEqual(result["book"], 1)
        self.assertEqual(len(mapping_store.load(self.s, self.p)["book"]["sheets"][4]["rows"]), 7)
        with self.assertRaisesRegex(ValueError, "获准"):
            self.op("export", id=key, confirmed=False)
        with self.op("export", id=key).stream as stream, zipfile.ZipFile(stream) as z:
            manifests = json.loads(z.read("manifest.json"))
            for name, digest in manifests["sha256"].items():
                self.assertEqual(hashlib.sha256(z.read(name)).hexdigest(), digest)
            self.assertIn("'=2+3", z.read("dictionary.csv").decode())
            self.assertEqual(len(list(csv.reader(io.StringIO(z.read("dictionary.csv").decode())))), 8)
        query = dict(project=self.p, op="search", q="acct_no")
        a = worklist.handle(self.s, query)
        self.assertTrue(any(t["kind"] == "customer" for t in a["items"]))
        b = worklist.handle(self.s, query | dict(project=self.q))
        self.assertFalse(b["items"])

    def test_issue_reuse(self):
        key = self.save()
        cfg = dict(id=key, address="T_LEDGER.biz_date", owner="实施乙", description="请核实日期范围")
        first = self.op("issue", **cfg)
        second = self.op("issue", **cfg)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(operations.cases(self.s, self.p)), 1)
        item = self.op("fields", id=key, q="biz_date")["items"][0]
        self.assertEqual(item["ticket"], first["id"])
        ref = operations.case_list(self.s, dict(project=self.p))["items"][0]["customerRef"]
        self.assertEqual((ref["id"], ref["version"], ref["term"]), (key, 1, "t_ledger.biz_date"))

    def test_source_plan_pins_reviewed_dictionary_versions(self):
        self.book()
        self.save()

        def action(op, **kwargs):
            return extracts.handle(
                self.s,
                dict(
                    project=self.p,
                    op=op,
                    scene="S03",
                    date="2026-11-30",
                    version=1,
                    actor="实施甲",
                    confirmed=True,
                    **kwargs,
                ),
            )

        old = action("plan")
        self.assertEqual(old["metadata"][0]["version"], 1)
        v2 = self.save(NEW)
        current = action("plan")
        self.assertEqual(current["metadata"][0]["id"], v2)
        for label in ("客户字典定义变化", "客户字典未匹配"):
            self.assertIn(label, [row["message"] for row in current["issues"]])
        opts = dict(
            bindings=[dict(key="t_ledger", source=dict(id=action("demo")["input"]["id"]))],
            digest=action("review")["digest"],
        )
        with self.assertRaisesRegex(ValueError, "字典已更新"):
            action("submit", metaTag=old["metaTag"], **opts)
        key = action("submit", metaTag=current["metaTag"], **opts)["id"]
        self.s.workers.shutdown()
        run = action("detail", id=key)
        self.assertEqual(run["state"], "ready")
        self.assertEqual(run["config"]["metadata"], current["metadata"])

    def test_weekly_snapshot_omits_source_details(self):
        self.save()
        self.save(NEW)
        records = customer.report_rows(self.s, self.p)
        self.assertEqual(customer.report_rows(self.s, self.q), [])
        ctx = dict(project="项目甲", tasks=[], dictionaries=records)
        now = report.dt.datetime.now(report.CST).date().isoformat()
        response = report.run("weekly", dict(start=now, end=now), ctx)
        self.assertIn("客户字典", response["content"])
        self.assertNotIn("acct_no", response["content"])
        self.assertNotIn("T_LEDGER", response["content"])
        old = report.run("weekly", dict(start="2000-03-10", end="2000-03-31"), ctx)
        self.assertNotIn("客户字典", old["content"])

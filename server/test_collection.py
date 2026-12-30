"""Exercise immutable DBA scope, a real SQLite round trip, baseline preservation and explicit gap tracking."""

import csv
import hashlib
import io
import sqlite3
import unittest
import zipfile
from unittest.mock import patch

from . import collection, collection_sql, materials, operations, test_customer


class CollectionTests(unittest.TestCase):
    setUp = test_customer.CustomerTests.setUp
    op = test_customer.CustomerTests.op
    book = test_customer.CustomerTests.book
    upload = test_customer.CustomerTests.upload

    def plan(self, **overrides):
        body = dict(system="核心", schema="main", tables=["T_LEDGER"], dialect="sqlite") | overrides
        preview = self.op("collectPlan", **body)
        return self.op("collectCreate", **body, id=preview["id"], token=preview["token"])

    def result(self, plan):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""CREATE TABLE T_LEDGER(acct_no VARCHAR(24) NOT NULL,amount DECIMAL(18,2),
                           biz_date DATE NOT NULL, PRIMARY KEY (acct_no,biz_date));
                           INSERT INTO T_LEDGER VALUES ('PRIVATE_ROW',23,'2026-09-01');
                           CREATE TABLE another(irrelevant INTEGER);
                           PRAGMA query_only=ON;""")
        cur = db.execute(plan["query"])
        rows = [[v[0] for v in cur.description], *map(list, cur)]
        self.assertNotIn("PRIVATE_ROW", str(rows))
        self.assertNotIn("irrelevant", str(rows))
        self.assertEqual([r[-2:] for r in rows[1:]], [["Y", 3], ["N", 3], ["Y", 3]])
        return rows

    def put(self, plan, rows):
        out = io.StringIO()
        csv.writer(out).writerows(rows)
        return dict(
            system=plan["system"], source=dict(id=self.upload(out.getvalue())["id"]), collect=plan["id"]
        )

    def check(self, plan, rows=None):
        body = self.put(plan, rows or self.result(plan))
        review = self.op("preview", **body)
        self.assertEqual(review["errors"], [])
        return body | dict(token=review["token"], parent=review["parent"]), review

    def test_book_scope_and_missing_ticket(self):
        self.book()
        scope = self.op("collectSuggest", system="核心")
        self.assertEqual(scope["tables"], ["T_ADDR", "T_CUST", "T_LEDGER"])
        self.assertEqual(self.op("collectList")["systems"], ["信贷", "核心"])
        plan = self.plan()
        self.assertGreater(plan["outside"], 0)
        args, preview = self.check(plan)
        self.assertEqual(preview["coverage"]["matched"], 2)
        self.assertGreater(preview["coverage"]["missing"], 0)
        with self.assertRaisesRegex(ValueError, "缺少"):
            self.op("save", **args)
        saved = self.op("save", **args, acceptMissing=True)
        case = self.op("collectIssue", id=plan["id"], owner="客户联络")
        self.assertEqual(case["id"], self.op("collectIssue", id=plan["id"], owner="其他")["id"])
        detail = self.op("collectDetail", id=plan["id"])
        self.assertEqual(detail["issue"]["status"], "待处理")
        case = operations.case_list(self.s, dict(project=self.p))["items"][0]
        self.assertEqual(case["customerRef"]["collection"], plan["id"])
        self.assertEqual(case["customerRef"]["id"], saved["id"])

    def test_report_preserves_pinned_gaps_and_outside_fields(self):
        self.book()
        plan = self.plan()
        with self.assertRaisesRegex(ValueError, "先验收"):
            self.op("collectReport", id=plan["id"])
        args, info = self.check(plan)
        self.op("save", **args, acceptMissing=True)
        self.op("collectIssue", id=plan["id"], owner="联调组")
        with self.assertRaisesRegex(ValueError, "授权"):
            self.op("collectReport", id=plan["id"], confirmed=False)
        with self.op("collectReport", id=plan["id"]).stream as f, zipfile.ZipFile(f) as z:
            self.assertIn("验收底稿.xlsx", z.namelist())

            def table(title):
                return list(csv.reader(io.StringIO(z.read(title + ".csv").decode("utf-8-sig"))))

            self.assertEqual(len(table("缺口核查")) - 1, plan["expected"])
            self.assertEqual(sum(r[0] == "缺少" for r in table("缺口核查")), info["coverage"]["missing"])
            self.assertTrue(
                any(r[0] == "缺少" and r[4] == "字段映射" and r[5].isdigit() for r in table("取数定位"))
            )
            self.assertTrue(any(r[0] == "范围外" for r in table("取数定位")))
            self.assertEqual(dict(table("验收依据"))["当前责任人"], "联调组")

    def test_identical_files_keep_proof_without_repeating_version(self):
        first = self.plan(tables=["main.T_LEDGER"])
        args, _ = self.check(first)
        asset = self.op("save", **args)
        second = self.plan(tables=["main.T_LEDGER"])
        opts, review = self.check(second)
        self.assertTrue(review["duplicate"])
        saved = self.op("save", **opts)
        self.assertTrue(saved["duplicate"])
        self.assertEqual(saved["id"], asset["id"])
        self.assertEqual(self.op("collectDetail", id=second["id"])["reply"]["version"], 1)
        self.assertEqual(len(self.op("versions")["items"]), 1)
        with self.assertRaisesRegex(ValueError, "已关闭"):
            self.op("save", **opts)
        with self.assertRaisesRegex(ValueError, "使用|保留"):
            materials.drop(self.s, self.p, opts["source"]["id"])

    def test_file_scope_and_counts(self):
        task = self.plan()
        for row, column, value, pattern in [
            (0, 0, "other", "表头"),
            (1, 0, "different", "任务号"),
            (1, 1, "c", "来源模式"),
            (2, 2, "other", "范围"),
            (2, 3, "ACCT_NO", "重复"),
            (2, 4, "", "类型"),
            (2, 7, "0", "总数无效"),
            (2, 7, "7", "不一致"),
        ]:
            rows = self.result(task)
            rows[row][column] = value
            with self.subTest(column=column), self.assertRaisesRegex(ValueError, pattern):
                self.op("preview", **self.put(task, rows))
        with self.assertRaisesRegex(ValueError, "限制"):
            self.op("preview", **self.put(task, self.result(task)[:-1]))
        task = self.plan(tables=["T_LEDGER", "absent"])
        with self.assertRaisesRegex(ValueError, "回传缺少"):
            self.op("preview", **self.put(task, self.result(task)))

    def test_return_lists_missing_extra_headers_and_all_count_gaps(self):
        task = self.plan()
        rows = self.result(task)
        rows[0] = [name for name in rows[0] if name != "data_type"] + ["extra_col"]
        with self.assertRaises(ValueError) as raised:
            self.op("preview", **self.put(task, rows))
        message = str(raised.exception)
        self.assertIn("缺少列：data_type", message)
        self.assertIn("多余列：extra_col", message)
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript(
            """CREATE TABLE T_LEDGER(acct_no VARCHAR(24) NOT NULL,amount DECIMAL(18,2),
                           biz_date DATE NOT NULL, PRIMARY KEY (acct_no,biz_date));
               CREATE TABLE T_ADDR(addr_id VARCHAR(16) NOT NULL, city VARCHAR(40), PRIMARY KEY (addr_id));
               PRAGMA query_only=ON;"""
        )
        task = self.plan(tables=["T_LEDGER", "T_ADDR"])
        cur = db.execute(task["query"])
        rows = [[v[0] for v in cur.description], *map(list, cur)]
        count_at = rows[0].index("field_count")
        table_at = rows[0].index("table_name")
        for row in rows[1:]:
            row[count_at] = str(int(row[count_at]) + 1)
        with self.assertRaises(ValueError) as raised:
            self.op("preview", **self.put(task, rows))
        message = str(raised.exception)
        self.assertIn("T_LEDGER 可见字段共", message)
        self.assertIn("T_ADDR 可见字段共", message)
        self.assertEqual({row[table_at] for row in rows[1:]}, {"T_LEDGER", "T_ADDR"})
        self.assertIn("请关闭导出行数限制并重新导出", message)

    def test_authorization_stale_baseline_and_cancellation(self):
        a = self.plan()
        other = self.plan()
        with self.assertRaisesRegex(ValueError, "本项目"):
            self.op("collectDetail", id=a["id"], project=self.q)
        with self.assertRaisesRegex(ValueError, "本项目"):
            self.op("collectPackage", id=a["id"], project=self.q)
        args, _ = self.check(a)
        self.op("save", **args)
        with self.assertRaisesRegex(ValueError, "基线已变化"):
            self.check(other)
        with self.assertRaisesRegex(ValueError, "覆盖上版"):
            self.plan(tables=["another"])
        self.op("collectCancel", id=other["id"], reason="基线变更")
        self.assertEqual(self.op("collectDetail", id=other["id"])["state"], "已取消")
        task = self.plan()
        args, _ = self.check(task)
        self.op("collectCancel", id=task["id"], reason="停用")
        with self.assertRaisesRegex(ValueError, "已关闭"):
            self.op("save", **args)
        self.assertEqual(self.op("collectList", project=self.q)["items"], [])

    def test_freezes_query_and_limiting_columns_in_package(self):
        self.book()
        for dialect in collection_sql.DIALECTS:
            task = self.plan(dialect=dialect)
            query = task["query"]
            self.assertNotIn("column_note", query)
            self.assertIn("'T_LEDGER'", query)
            self.assertNotIn("T_CUST", query)
            self.assertNotIn("核心", query)
            self.assertNotIn("column_default", query.lower())
            with self.assertRaisesRegex(ValueError, "授权"):
                self.op("collectPackage", id=task["id"], confirmed=False)
            with self.op("collectPackage", id=task["id"]).stream as f, zipfile.ZipFile(f) as z:
                for s in z.read("SHA256SUMS").decode().splitlines():
                    sha, name = s.split("  ")
                    self.assertEqual(hashlib.sha256(z.read(name)).hexdigest(), sha)
                self.assertEqual(z.read("metadata.sql").decode(), query)
                self.assertEqual(task["sha"], hashlib.sha256(query.encode()).hexdigest())
                self.assertEqual(
                    z.read("columns.csv").decode("utf-8-sig").strip().split(","),
                    collection_sql.headers(False),
                )
                with zipfile.ZipFile(io.BytesIO(z.read("scope.xlsx"))) as x:
                    self.assertIn("xl/worksheets/sheet4.xml", x.namelist())

    def test_no_unbounded_scope_or_dynamic_statements(self):
        for tables in [[], ["%"], ["*"], ["a' || 'b"], ["bad\nname"], ["OTHER.T"], ["a", "A"], ["a"] * 5001]:
            with self.subTest(t=tables[0:1]), self.assertRaises(ValueError):
                self.plan(tables=tables)
        with self.assertRaises(ValueError):
            self.plan(dialect="mysql", schema="x' ")
        info = self.op("collectPlan", dialect="mysql", schema="d", system="B", tables=["a"])
        with self.assertRaisesRegex(ValueError, "重新预览"):
            self.op(
                "collectCreate",
                system="B",
                id=info["id"],
                schema="d",
                dialect="mysql",
                tables=["b"],
                token=info["token"],
            )

    def test_preserves_local_descriptions_and_checks_removals(self):
        base = "table,field,type,cn,meaning,domain\nT_LEDGER,acct_no,VARCHAR(32),账务编号,原说明,A或B\nT_LEDGER,legacy,TEXT,旧列,,\n"
        body = dict(
            system="核心",
            columns=dict(
                table="table", field="field", type="type", name="cn", note="meaning", domain="domain"
            ),
            source=dict(id=self.upload(base)["id"]),
        )
        info = self.op("preview", **body)
        self.op("save", **body, parent="", token=info["token"])
        p = self.plan(dialect="postgres", comments=True)
        rows = [
            list(k.upper() for k in collection_sql.headers(True)),
            [p["id"], "main", "T_LEDGER", "acct_no", "character varying(20)", "N", "Y", "1", "数据库口径"],
        ]
        args, info = self.check(p, rows)
        self.assertEqual(info["coverage"]["inherited"], 1)
        self.assertEqual(info["coverage"]["preserved"], 1)
        with self.assertRaisesRegex(ValueError, "全量替换"):
            self.op("save", **args)
        key = self.op("save", **args, acceptRemoved=True)["id"]
        f = self.op("fields", id=key)["items"][0]
        self.assertEqual(
            [f[k] for k in ("name", "note", "domain", "type")], ["账务编号", "原说明", "A或B", "VARCHAR(20)"]
        )

    def catalog(self, plan, tables):
        rows = [collection_sql.headers(False)]
        for table in tables:
            name = table.split(".")[-1]
            rows.append([plan["id"], plan["schema"], name, "id", "TEXT", "Y", "N", "1"])
        return rows

    def open_scope(self, tables):
        body = dict(system="核心", schema="main", tables=tables, dialect="sqlite")
        preview = self.op("collectPlan", **body)
        created = self.op("collectCreate", **body, id=preview["id"], token=preview["token"], confirmed=True)
        return preview, created

    def test_scope_over_500_tables_splits_tickets_and_merges_on_close(self):
        tables = [f"T_{i:04d}" for i in range(1, 502)]
        preview, created = self.open_scope(tables)
        self.assertEqual(len(preview["tickets"]), 2)
        self.assertEqual(created["id"], preview["tickets"][0]["id"])
        items = self.op("collectList")["items"]
        self.assertEqual(len(items), 2)
        parts = sorted((self.op("collectDetail", id=item["id"]) for item in items), key=lambda p: p["part"])
        self.assertEqual([len(part["tables"]) for part in parts], [500, 1])
        first, second = parts
        args, review = self.check(first, self.catalog(first, first["tables"]))
        self.assertTrue(review["pendingMerge"])
        staged = self.op("save", **args, acceptRemoved=True)
        self.assertTrue(staged["staged"])
        self.assertEqual(self.op("versions")["items"], [])
        self.assertEqual(self.op("collectDetail", id=first["id"])["state"], "已回收")
        args, review = self.check(second, self.catalog(second, second["tables"]))
        self.assertFalse(review.get("pendingMerge"))
        saved = self.op("save", **args)
        self.assertEqual(saved["version"], 1)
        self.assertEqual(self.op("detail", id=saved["id"])["asset"]["summary"]["tables"], 501)
        self.assertEqual(self.op("collectDetail", id=first["id"])["state"], "已验收")
        self.assertEqual(self.op("collectDetail", id=second["id"])["reply"]["version"], 1)
        first_reply = self.op("collectDetail", id=first["id"])["reply"]
        second_reply = self.op("collectDetail", id=second["id"])["reply"]
        self.assertNotEqual(first_reply["sha"], second_reply["sha"])
        self.assertNotEqual(first_reply["source"]["id"], second_reply["source"]["id"])
        with self.op("collectReport", id=first["id"]).stream as report:
            self.assertTrue(zipfile.ZipFile(report).namelist())
        with self.op("collectReport", id=second["id"]).stream as report:
            self.assertTrue(zipfile.ZipFile(report).namelist())
        follow = self.op("collectPlan", system="核心", schema="main", tables=tables, dialect="sqlite")
        self.assertEqual(len(follow["tickets"]), 2)
        created = self.op(
            "collectCreate",
            system="核心",
            schema="main",
            tables=tables,
            dialect="sqlite",
            id=follow["id"],
            token=follow["token"],
            confirmed=True,
        )
        later = sorted(
            (
                self.op("collectDetail", id=item["id"])
                for item in self.op("collectList")["items"]
                if item["batch"] == created["id"]
            ),
            key=lambda p: p["part"],
        )
        args, review = self.check(later[0], self.catalog(later[0], later[0]["tables"]))
        self.assertTrue(review["pendingMerge"])
        self.assertEqual(review["summary"]["removed"], 0)
        self.op("save", **args)
        changed = self.catalog(later[1], later[1]["tables"])
        changed[1][4] = "INTEGER"
        args, review = self.check(later[1], changed)
        self.assertFalse(review.get("pendingMerge"))
        self.assertEqual(review["summary"]["modified"], 1)
        self.assertEqual(self.op("save", **args)["version"], 2)
        with self.assertRaisesRegex(ValueError, "覆盖上版"):
            self.op("collectPlan", system="核心", schema="main", tables=tables[:500], dialect="sqlite")
        with self.assertRaisesRegex(ValueError, "5000"):
            self.op(
                "collectPlan",
                system="核心",
                schema="main",
                tables=[f"T_{i:04d}" for i in range(1, 5002)],
                dialect="sqlite",
            )

    def test_preview_token_survives_later_registration(self):
        body = dict(system="核心", schema="main", tables=["T_LEDGER"], dialect="sqlite")
        clock = {"now": 1_700_000_000}
        with patch.object(collection.time, "time", side_effect=lambda: clock["now"]):
            preview = self.op("collectPlan", **body)
            clock["now"] += 2
            created = self.op("collectCreate", **body, id=preview["id"], token=preview["token"], confirmed=True)
        self.assertEqual(created["id"], preview["id"])
        self.assertEqual(self.op("collectDetail", id=created["id"])["state"], "待回收")

    def test_split_ticket_reports_keep_own_missing_counts(self):
        self.book()
        tables = ["T_LEDGER"] + [f"T_{i:04d}" for i in range(1, 501)]
        preview, created = self.open_scope(tables)
        self.assertEqual(len(preview["tickets"]), 2)
        parts = sorted(
            (self.op("collectDetail", id=item["id"]) for item in self.op("collectList")["items"]),
            key=lambda p: p["part"],
        )
        first, second = parts
        args, review = self.check(first, self.catalog(first, first["tables"]))
        self.assertTrue(review["pendingMerge"])
        self.op("save", **args)
        args, review = self.check(second, self.catalog(second, second["tables"]))
        self.assertGreater(review["coverage"]["missing"], 0)
        self.assertEqual(
            review["coverage"]["matched"] + review["coverage"]["missing"], first["expected"] + second["expected"]
        )
        self.op("save", **args, acceptMissing=True)
        first_reply = self.op("collectDetail", id=first["id"])["reply"]
        second_reply = self.op("collectDetail", id=second["id"])["reply"]
        self.assertGreater(first_reply["missing"], 0)
        self.assertEqual(second_reply["missing"], 0)
        self.assertEqual(first_reply["missing"], review["coverage"]["missing"])
        with self.op("collectReport", id=first["id"]).stream as report:
            self.assertIn("验收底稿.xlsx", zipfile.ZipFile(report).namelist())
        with self.op("collectReport", id=second["id"]).stream as report:
            self.assertIn("验收底稿.xlsx", zipfile.ZipFile(report).namelist())

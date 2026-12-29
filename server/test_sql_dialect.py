"""方言 SQL 生成与驱动缺失提示。不连接外部数据库。作者：张彦龙"""

from __future__ import annotations

from unittest import TestCase
from unittest.mock import patch

from . import collection_sql, dbx_connector as cx, etl_dialect, sql_dialect as sql


class DialectSql(TestCase):
    def test_each_dialect_quotes_pages_and_strings(self):
        samples = {
            "sqlite": ('"acct_no"', "LIMIT 20", "SUBSTR", "||"),
            "postgres": ('"acct_no"', "LIMIT 20", "SUBSTR", "||"),
            "mysql": ("`acct_no`", "LIMIT 20", "SUBSTR", "CONCAT"),
            "oracle": ('"acct_no"', "FETCH NEXT 20 ROWS ONLY", "SUBSTR", "||"),
            "db2": ('"acct_no"', "FETCH FIRST 20 ROWS ONLY", "SUBSTR", "||"),
            "gauss": ('"acct_no"', "LIMIT 20", "SUBSTR", "||"),
            "dameng": ('"acct_no"', "FETCH NEXT 20 ROWS ONLY", "SUBSTR", "||"),
            "hive": ("`acct_no`", "LIMIT 20", "SUBSTR", "CONCAT"),
        }
        self.assertEqual(set(samples), set(sql.DIALECTS))
        for name, (quoted, page, cut, join) in samples.items():
            with self.subTest(dialect=name):
                self.assertEqual(sql.quote_ident(name, "acct_no"), quoted)
                self.assertEqual(etl_dialect.quote_ident(name, "acct_no"), quoted)
                paged = sql.paginate(name, "SELECT 1", 20, 40)
                self.assertIn(page.split()[0], paged)
                self.assertIn(cut, sql.substr(name, "code", 1, 4))
                self.assertIn(join, sql.concat(name, "a", "b"))
                self.assertIn("OFFSET", sql.paginate(name, "SELECT 1", 20, 40))
                cents = etl_dialect.cents(name, "src.amt")
                day = etl_dialect.date8(name, "src.day")
                self.assertIn("CASE WHEN", cents)
                self.assertIn("CASE WHEN", day)
                query = collection_sql.generate("RP" + "a" * 32, name, "main" if name == "sqlite" else "ODS", ["T_LEDGER"])
                self.assertIn("T_LEDGER", query)
                self.assertIn("task_id", query)

    def test_missing_driver_gives_install_hint(self):
        with patch("importlib.import_module", side_effect=ImportError("missing")):
            status = sql.driver_status("oracle")
            self.assertFalse(status["available"])
            self.assertIn("oracledb", status["hint"])
            with self.assertRaisesRegex(ValueError, "oracledb"):
                cx.require_driver("oracle")
        self.assertTrue(sql.driver_status("sqlite")["available"])

    def test_unknown_dialect_is_rejected(self):
        with self.assertRaises(ValueError):
            sql.require("sqlserver")

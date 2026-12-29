"""核对问数入口拆分后，既有导入路径和合成问数结果保持不变。

作者：张彦龙
"""

import ast
import unittest
from pathlib import Path

from server import mart_fixture as demo, mart_query, mart_query_base, mart_query_run
from server import dbx_connector as cx


ROOT = Path(__file__).resolve().parents[1]


class MartQuerySplitTests(unittest.TestCase):
    def test_mart_query_keeps_existing_import_surface(self):
        self.assertIs(mart_query.OPS, mart_query_base.OPS)
        self.assertIs(mart_query.PRESENCE, mart_query_base.PRESENCE)
        self.assertIs(mart_query.TOTALS, mart_query_base.TOTALS)
        self.assertIs(mart_query.RATES, mart_query_base.RATES)
        self.assertIs(mart_query.roles, mart_query_base.roles)
        self.assertIs(mart_query.amount, mart_query_base.amount)
        self.assertIs(mart_query.money, mart_query_base.money)
        self.assertIs(mart_query.with_binding, mart_query_base.with_binding)
        self.assertIs(mart_query.conditions, mart_query_base.conditions)
        self.assertIs(mart_query.RANK, mart_query_base.RANK)
        self.assertIs(mart_query.execute, mart_query_run.execute)
        self.assertIs(mart_query._format, mart_query_run._format)
        self.assertIs(mart_query._rate, mart_query_run._rate)
        self.assertTrue(hasattr(mart_query, "interpret"))
        self.assertTrue(hasattr(mart_query, "plan"))
        self.assertTrue(hasattr(mart_query, "statement"))
        self.assertTrue(hasattr(mart_query, "_parse"))

    def test_split_modules_do_not_import_mart_query_entry(self):
        for name in ("server/mart_query_base.py", "server/mart_query_run.py"):
            tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
            imported = []
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    if node.module:
                        imported.append(node.module)
                    imported.extend(alias.name for alias in node.names)
                    if node.module:
                        imported.extend(
                            f"{node.module}.{alias.name}" for alias in node.names
                        )
                elif isinstance(node, ast.Import):
                    imported.extend(alias.name for alias in node.names)
            self.assertFalse(
                any(
                    item == "mart_query" or item.endswith(".mart_query")
                    for item in imported
                )
            )

    def test_synthetic_question_still_counts_rows(self):
        profile = demo.profile("split-query")
        view = mart_query.with_binding(cx.find(profile, "loans"), None)
        scope = dict(day=demo.DAY, orgs=demo.ORGS, batch="B01")
        intent = mart_query.interpret(view, "一共几笔", False)
        plan = mart_query.plan(profile, view, scope, intent)
        result = mart_query.execute(profile, view, scope, plan)
        expected = sum(1 for _ in demo._rows("loans", "B01"))
        self.assertEqual(intent["operation"], "count")
        self.assertEqual(result["rows"], [[str(expected)]])
        self.assertEqual(expected, 6)
        self.assertEqual(mart_query._rate(0, 100_000), "0.00%")


if __name__ == "__main__":
    unittest.main()

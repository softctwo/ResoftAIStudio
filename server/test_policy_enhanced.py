import json
import unittest

from server.analysis_tools import run


class PolicyEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.payload = {
            "document": "第一条 客户编码不得为空且唯一。\n\n第二条 core_amt 以分转元，保留两位小数；统计日为 2026-02-30。\n第三条 新增字段未定。",
            "dictionary": "table,field,type,label,nullable,aliases\n\nACCT,cust_no,TEXT,客户编号,否,客户编码|客户号\nACCT,amt,INTEGER,账面余额,是,\n",
            "mapping": "sourceTable,source,targetTable,target,transform,type\nACCT,cust_no,RPT,id,COPY,TEXT\nACCT,amt,RPT,core_amt,CENTS,INTEGER",
        }

    def test_clause_ids_anchors_and_gap_actions(self):
        result = run("policy", self.payload)
        self.assertEqual(result["coverage"]["linkedClauses"], 2)
        self.assertEqual(result["coverage"]["fieldClauses"], 3)
        self.assertEqual(result["impact"][0]["basis"], "字典别名")
        self.assertEqual(result["impact"][0]["dictionaryRow"], 3)
        self.assertEqual(result["impact"][0]["mappingRow"], 2)
        self.assertEqual(result["impact"][1]["target"], "RPT.core_amt")
        self.assertEqual(result["impact"][1]["line"], 3)
        self.assertEqual(result["clauses"][0]["constraints"], ["非空", "唯一"])
        self.assertEqual(result["clauses"][2]["article"], "第二条")
        self.assertIsNone(result["clauses"][2]["dates"][0]["date"])
        self.assertTrue(
            {"invalid_date", "unmapped_clause", "nullable"} <= {i["code"] for i in result["warnings"]}
        )
        self.assertIn("条款与字段影响矩阵", result["content"])
        self.assertIn("RPT.core_amt", result["content"])
        for section in result["sections"]:
            self.assertEqual(section["total"], len(section["rows"]))
            self.assertTrue(all(len(row) == len(section["columns"]) for row in section["rows"]))
        self.assertEqual(result, json.loads(json.dumps(result)))

    def test_metadata_physical_source_and_ambiguous_table(self):
        self.payload["dictionary"] += "OTHER,cust_no,TEXT,客户号,否,\n"
        result = run("metadata", self.payload)
        self.assertEqual(result["issues"], 1)
        self.assertEqual(result["lineage"][0]["source"], "ACCT.cust_no")
        self.assertEqual(result["lineage"][0]["clauseIds"], ["P001"])
        self.payload["mapping"] = self.payload["mapping"].replace("ACCT,cust_no", ",cust_no")
        ambiguous = run("metadata", self.payload)
        self.assertEqual(ambiguous["issues"], 2)
        self.assertEqual(ambiguous["lineage"][0]["warnings"][0]["code"], "ambiguous_source")
        self.assertIsNone(ambiguous["lineage"][0]["dictionaryRow"])

    def test_snapshot_references_real_sheet_rows(self):
        self.payload["mapping"] = json.dumps(
            {
                "format": "mapping-v1",
                "rows": [
                    dict(
                        sheet="规则",
                        rowNo=8,
                        sourceTable="ACCT",
                        sourceField="amt",
                        sourceType="INTEGER",
                        targetTable="RPT",
                        targetField="core_amt",
                        rule="分转元",
                    )
                ],
            }
        )
        result = run("metadata", self.payload)
        self.assertEqual(result["impact"][0]["sheet"], "规则")
        self.assertEqual(result["impact"][0]["mappingRow"], 8)
        self.assertIn("规则 第 8 行", result["content"])

    def test_identifiers_do_not_match_partial_words_or_sample_defaults(self):
        self.payload["document"] = "字段 paid 和 core_amt_copy 不得为空。"
        result = run("policy", self.payload)
        self.assertEqual(result["impact"], [])
        result = run("policy", {"document": "第一条 账户标识不得为空。"})
        self.assertEqual(result["impact"], [])
        self.assertIn("sample_fields", [w["code"] for w in result["warnings"]])
        self.assertEqual(result["issues"], 1)

    def test_large_dictionary_and_mapping_full_download(self):
        ids = range(140)
        result = run(
            "metadata",
            {
                "document": "新增字段 fld_139 必填。",
                "mapping": "source,target,type,transform\n"
                + "\n".join(f"s{i},fld_{i},TEXT,COPY" for i in ids),
                "dictionary": "field,type,nullable,label\n"
                + "\n".join(f"s{i},TEXT,否,测试{i}" for i in ids),
            },
        )
        self.assertEqual(len(result["rows"]), 100)
        self.assertEqual(result["coverage"]["targets"], 140)
        self.assertEqual(len(result["impact"]), 1)
        self.assertIn("fld_139", result["content"])
        self.assertEqual(result["issues"], 0)

    def test_constant_and_system_date_need_no_dictionary_record_but_required_null_is_flagged(self):
        self.payload["mapping"] = (
            "source,target,type,transform,required\n,as_of,,当期日期,Y\n,kind,,常量,Y\n,cust_id,,NULL,Y"
        )
        result = run("metadata", self.payload)
        self.assertEqual(result["coverage"]["sourceRequired"], 0)
        self.assertEqual(result["issues"], 1)
        self.assertEqual(result["lineage"][-1]["warnings"][0]["code"], "null_required")

    def test_amount_and_currency_in_one_clause_have_distinct_checks(self):
        result = run("policy", {})
        links = {e["target"]: e for e in result["impact"] if e["clauseId"] == "P004"}
        self.assertEqual(links["balance"]["constraints"], ["分转元", "精度"])
        self.assertEqual(links["currency"]["constraints"], ["枚举"])
        self.payload["mapping"] = self.payload["mapping"].replace("CENTS", "COPY")
        custom = run("metadata", self.payload)
        self.assertIn("unit_conflict", [w["code"] for w in custom["warnings"]])

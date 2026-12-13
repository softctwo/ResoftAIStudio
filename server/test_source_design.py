"""Adopt selected physical sources with real Mapping, dictionary, provenance and ETL checks."""

from __future__ import annotations

from unittest import TestCase
from unittest.mock import patch
import json

from . import access, mapping_store, mapping_excel, meta_lineage, etl_design, source_rank
from . import test_interviews as sample
from .test_customer import BASE, NEW


class Design(TestCase):
    save = sample.InterviewTest.save
    op = sample.InterviewTest.op
    asset = sample.InterviewTest.asset

    def setUp(self):
        sample.InterviewTest.setUp(self)
        sample.assign(self.raw["sheets"], 0, 1, 目标表="RPT_LEDGER")
        self.save(self.raw, 1)
        self.src = self.asset()
        self.args = dict(version=2, asset=self.src, scene="S1", table="T_LEDGER")
        self.data = self.op("sourceFields", **self.args)
        self.selection = [dict(id=r["id"], field=r["recommended"], direct=True) for r in self.data["rows"]]

    def form(self, **opts):
        return (
            self.args | dict(token=self.data["token"], choices=self.selection, note="源系统口径已核对") | opts
        )

    def test_full_adoption_becomes_ready_preserves_extra_tabs_and_directory(self):
        best = self.op("sourceTables", version=2, scene="S1")
        self.assertEqual((best["total"], best["required"], best["gaps"]), (2, 2, 2))
        self.assertEqual(best["tables"][0]["table"], "T_LEDGER")
        self.assertEqual(best["tables"][0]["exact"], 2)
        self.assertEqual(self.op("sourceTables", **self.args, q="LookUP")["total"], 1)
        self.assertEqual(self.op("sourceTables", **self.args, offset=2)["tables"], [])
        self.assertEqual(self.data["safe"], 2)
        preview = self.op("sourceImpact", **self.form())
        self.assertTrue(preview["impact"]["afterInfo"]["ready"], preview["impact"])
        self.assertFalse(preview["impact"]["beforeInfo"]["ready"])
        self.assertEqual(preview["impact"]["direct"], 2)
        self.assertEqual(self.op("index")["version"], 2)
        saved = self.op("sourceApply", **self.form(stamp=preview["stamp"]))
        self.assertEqual(saved["version"], 3)
        details = self.op("change", id=saved["id"])
        self.assertEqual(details["source"]["id"], self.src)
        self.assertEqual(details["selection"][0]["sourceLine"], 2)
        self.assertNotIn("余额分", str(self.op("index", project=self.q)))
        with self.assertRaises(ValueError):
            self.op("change", id=saved["id"], project=self.q)
        with self.s.db() as db:
            _, book = meta_lineage.load(db, self.p)
            w = etl_design.Workbook(book, 3, "2026-11-30")
            self.assertTrue(w.scene("S1").info["ready"])
        self.assertEqual(book["sheets"][-1], self.raw["sheets"][-1])
        self.assertEqual(
            book["sheets"][4]["rows"][1][:5], ["核心", "T_LEDGER", "acct_no", "账户标识", "VARCHAR(60)"]
        )
        self.assertEqual(book["sheets"][4]["rows"][1][8], "N")
        self.assertEqual(book["sheets"][3]["rows"][2][5], "直取")
        locked = self.op("sourceFields", **(self.args | dict(version=3)))
        self.assertEqual((locked["locked"], locked["safe"]), (2, 0))
        with self.assertRaisesRegex(ValueError, "锁定"):
            self.op("sourceImpact", **self.form(version=3, token=locked["token"]))

    def test_scope_permissions_reject_project_swaps_and_unapproved_changes(self):
        for op in (
            "sourceTables",
            "sourceCheck",
            "sourceDraft",
            "sourceResume",
            "sourceFields",
            "sourceApply",
            "sourceReport",
            "sourceAdvice",
            "sourceImpact",
        ):
            right = access.action("/api/interviews", dict(op=op))[0]
            self.assertIn(right, {"internal", "read", "mapping"})
            with self.subTest(op=op), self.assertRaises(ValueError):
                self.op(op, **self.form(project=self.q))
        with self.assertRaises(ValueError):
            self.op("sourceFields", **self.form(table="T_BOGUS"))
        for rows in (
            [],
            self.selection * 2,
            [dict(id="x", field="acct_no")],
            [self.selection[0] | dict(field="secret")],
            [self.selection[0] | dict(direct=1)],
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.op("sourceImpact", **self.form(choices=rows))
        x = self.op("sourceImpact", **self.form())
        for changes in (
            dict(choices=self.selection[:1]),
            dict(confirmed=False),
            dict(note=""),
            dict(table="T_LOOKUP"),
            dict(token="x"),
        ):
            with self.subTest(patch=changes), self.assertRaises(ValueError):
                self.op("sourceApply", **self.form(stamp=x["stamp"], **changes))
        with self.s.db() as db:
            self.assertEqual(db.execute("select count(*) from interview_changes").fetchone()[0], 0)
        self.asset(NEW)
        with self.assertRaisesRegex(ValueError, "字典已更新"):
            self.op("sourceApply", **self.form(stamp=x["stamp"]))

    def test_precision_narrowing_requires_explicit_manual_selection_and_keeps_blank_logic(self):
        self.args["asset"] = self.asset(BASE.replace("NUMBER(18)", "NUMBER(22)"))
        self.data = self.op("sourceFields", **self.args)
        row = self.data["rows"][1]
        self.assertFalse(row["safe"])
        self.assertIn("整数位收窄", row["ranked"][0]["alerts"])
        with self.assertRaisesRegex(ValueError, "直取"):
            self.op("sourceImpact", **self.form())
        self.selection[1]["direct"] = False
        x = self.op("sourceImpact", **self.form())
        self.assertEqual(x["impact"]["manual"], 1)
        self.assertFalse(x["impact"]["afterInfo"]["ready"])
        with self.assertRaisesRegex(ValueError, "单独确认"):
            self.op("sourceApply", **self.form(stamp=x["stamp"]))
        self.op("sourceApply", **self.form(stamp=x["stamp"], confirmedRisk=True))
        b = mapping_store.load(self.s, self.p)["book"]
        self.assertFalse((b["sheets"][3]["rows"][2] + [""] * 8)[5])

    def test_existing_mapping_priority_aliases_and_custom_field(self):
        a = self.raw["sheets"]
        sample.assign(a, 3, 1, 源表="T_OTHER", 源系统="主数据")
        sample.assign(a, 3, 2, 加工逻辑="当期日期")
        self.save(self.raw, 2)
        match = self.op("sourceFields", **self.form(version=3))
        self.assertEqual([r["locked"] for r in match["rows"]], ["已有其他系统", "独立取值"])
        with self.assertRaises(ValueError):
            self.op(
                "sourceCheck",
                **self.form(
                    version=3, token=match["token"], field="biz_date", target=self.selection[0]["id"]
                ),
            )
        with self.assertRaisesRegex(ValueError, "工作簿"):
            self.op("sourceFields", **self.args)

    def test_duplicate_name_candidates_cannot_be_batch_selected(self):
        changed = (
            BASE.replace("acct_no,VARCHAR", "acct_number,VARCHAR")
            + "T_LEDGER,acct_id,VARCHAR(60),账户标识,N,Y\n"
        )
        self.args["asset"] = self.asset(changed)
        self.data = self.op("sourceFields", **self.args)
        first = self.data["rows"][0]
        self.assertEqual(first["total"], 2)
        self.assertEqual(first["recommended"], "")
        self.assertFalse(first["safe"])
        check = self.op("sourceCheck", **self.form(target=first["id"], field="gl_item"))
        self.assertFalse(check["direct"])
        self.assertIn("无名称匹配", check["alerts"])
        self.selection[0].update(field="acct_id")
        preview = self.op("sourceImpact", **self.form())
        self.assertEqual(preview["impact"]["manual"], 1)
        self.assertIn("多个来源", str(preview["selections"]))
        xlsx = self.op("sourceReport", **self.form())
        sheets = mapping_excel.read_workbook("对源.xlsx", xlsx["encoded"])["sheets"]
        self.assertEqual([s["name"] for s in sheets], ["核对范围", "逐字段选择", "来源候选"])
        self.assertIn("acct_number", str(sheets[2]))
        self.assertNotIn("内部待办", str(sheets))

    def test_model_only_returns_known_column_with_explicit_opt_in(self):
        inputs = self.form(target=self.selection[0]["id"])
        with patch(
            "server.local_model._generate", return_value={"candidate": "C1", "focus": "唯一性"}
        ) as model:
            with self.assertRaisesRegex(ValueError, "本机模型"):
                self.op("sourceAdvice", **inputs)
            model.assert_not_called()
            res = self.op("sourceAdvice", **inputs, localLabels=True)
            self.assertEqual(res["mode"], "本机模型")
            self.assertIn("唯一性", res["note"])
            self.assertEqual(res["option"]["field"], "acct_no")
            prompt = json.dumps(model.call_args.args[1], ensure_ascii=False)
            for secret in (
                "T_LEDGER",
                "RPT_LEDGER",
                "内部待办",
                self.src,
                self.p,
                "源系统口径已核对",
                "信贷业务",
            ):
                self.assertNotIn(secret, prompt)
            model.return_value = {"candidate": "foreign", "focus": "编造"}
            self.assertEqual(self.op("sourceAdvice", **inputs, localLabels=True)["mode"], "规则比选")
        self.assertEqual(self.op("index")["version"], 2)

    def test_resume_shared_draft_after_an_unrelated_change_only_restores_stable_rows(self):
        first = self.op("sourceDraft", **self.form())
        second = self.op("sourceDraft", **self.form())
        self.assertEqual(first["id"], second["id"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(self.op("index")["version"], 2)
        self.assertEqual(self.op("sourceFields", **self.args)["drafts"][0]["amount"], 2)
        reply = self.op("sourceResume", **self.form(draft=first["id"], actor="实施乙"))
        self.assertEqual(len(reply["picks"]), 2)
        self.assertFalse(reply["skipped"])
        self.assertEqual(self.op("sourceFields", **(self.args | dict(table="T_LOOKUP")))["drafts"], [])
        sample.assign(self.raw["sheets"], 1, 1, 中文名="已更新含义")
        self.save(self.raw, 2)
        m = self.op("sourceFields", **self.form(version=3))
        result = self.op("sourceResume", **self.form(draft=first["id"], version=3, token=m["token"]))
        self.assertEqual([r["field"] for r in result["picks"]], ["balance_fen"])
        self.assertIn("已变化", result["skipped"][0]["reason"])
        self.assertEqual(self.op("index")["changes"], [])

    def test_resume_skips_dictionary_changes_and_rejects_wrong_physical_table(self):
        first = self.op("sourceDraft", **self.form())
        other = self.op("sourceFields", **self.form(table="T_LOOKUP"))
        with self.assertRaisesRegex(ValueError, "对应的草稿"):
            self.op("sourceResume", **self.form(table="T_LOOKUP", draft=first["id"], token=other["token"]))
        src = self.asset(NEW)
        now = self.op("sourceFields", **self.form(asset=src))
        reply = self.op("sourceResume", **self.form(asset=src, token=now["token"], draft=first["id"]))
        self.assertTrue(any("来源定义" in r["reason"] for r in reply["skipped"]))
        self.assertFalse(any(e["field"] == "acct_no" for e in reply["picks"]))

    def test_source_preview_keeps_other_field_metadata_advisory(self):
        rows = self.raw["sheets"][3]["rows"]
        rows[1] = ["S1", "F1", "核心", "T_LEDGER", "old_code", "直取"]
        self.raw["sheets"][4]["rows"].append(["核心", "T_LEDGER", "old_code", "旧编号", "VARCHAR(60)"])
        self.save(self.raw, 2)
        m = self.op("sourceFields", **self.form(version=3))
        reply = self.op("sourceImpact", **self.form(version=3, token=m["token"], choices=self.selection[1:]))
        self.assertIn("客户字典未匹配", str(reply["impact"]["next"]))

    def test_large_ambiguous_label_group_keeps_exact_column_and_disables_bulk(self):
        source = (
            "table,field,type,name,nullable,pk\n"
            + "".join(f"T_LEDGER,A{n},VARCHAR(60),账户标识,N,Y\n" for n in range(100))
            + "T_LEDGER,acct_no,VARCHAR(60),账户标识,N,Y\n"
        )
        new = self.asset(source)
        options = self.op("sourceFields", **(self.args | dict(asset=new)))
        first = options["rows"][0]
        self.assertEqual((first["total"], first["safe"], first["recommended"]), (101, False, "acct_no"))
        self.assertEqual(len(first["ranked"]), 12)
        group = self.op("sourceTables", **(self.args | dict(asset=new)))["tables"][0]
        self.assertEqual((group["matches"], group["ambiguous"], group["exact"]), (1, 1, 1))

    def test_alias_semantic_nullable_and_type_risks(self):
        self.assertEqual(source_rank.type_check("DECIMAL(20,2)", "NUMBER(20,4)"), "小数位收窄")
        self.assertEqual(source_rank.type_check("VARCHAR(7)", "VARCHAR(32)"), "长度或时间精度收窄")
        self.assertEqual(source_rank.type_check("NUMBER(18,2)", "NUMBER(12,2)"), "")
        cases = [
            ("acct_no", "借据号", "同名异义"),
            ("account_number", "账户代码", "缩写语义待核"),
            ("account_no", "账户标识（万元）", "单位待核"),
        ]
        for field, meaning, issue in cases:
            with self.subTest(issue=issue):
                first = self.data["rows"][0]
                col = self.data["columns"][0] | dict(nullable="Y", field=field, name=meaning)
                result = source_rank.analyze(first, col)
                self.assertIn(issue, result["alerts"])
                self.assertIn("源可空", result["alerts"])
                self.assertFalse(result["direct"])

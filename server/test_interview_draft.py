"""合成访谈答复生成修订草稿，未确认项保持待办，保存后可做源表联调预检。"""

import unittest

from . import access, etl_design, mapping_store, test_interviews


class InterviewDraftTest(unittest.TestCase):
    setUp = test_interviews.InterviewTest.setUp
    save = test_interviews.InterviewTest.save
    op = test_interviews.InterviewTest.op
    form = test_interviews.InterviewTest.form
    answer = test_interviews.InterviewTest.answer
    verify = test_interviews.InterviewTest.verify

    def fill_one(self):
        sheet = self.form()
        test_interviews.assign(
            sheet,
            4,
            1,
            源系统="核心",
            源表="T_LEDGER",
            源字段="acct_no",
            源类型="VARCHAR(60)",
            加工逻辑="直取",
        )
        return sheet

    def draft_body(self, sheet):
        return dict(
            id=self.id,
            encoded=test_interviews.encoded(test_interviews.mapping_excel.write_workbook(sheet)),
        )

    def test_confirmed_rows_become_draft_and_gaps_stay_todo(self):
        sheet = self.fill_one()
        body = self.draft_body(sheet)
        preview = self.op("draftPreview", **body)
        self.assertEqual(len(preview["confirmed"]), 1)
        self.assertTrue(any("仍缺" in item["reason"] for item in preview["todos"]))
        self.assertEqual(preview["version"], 1)
        saved = self.op(
            "draftSave",
            **body,
            token=preview["token"],
            note="业务已确认账户来源",
        )
        self.assertTrue(saved["saved"])
        self.assertEqual(saved["version"], 2)
        self.assertEqual(saved["next"], "源表联调")
        book = mapping_store.load(self.s, self.p)["book"]
        mapping = next(s for s in book["sheets"] if s["name"] == "字段映射")
        filled = next(r for r in mapping["rows"][1:] if r[1] == "F1")
        blank = next(r for r in mapping["rows"][1:] if r[1] == "F2")
        self.assertEqual(filled[4], "acct_no")
        self.assertFalse(blank[3] if len(blank) > 3 else "")
        todos = self.op("todos", id=self.id)
        self.assertTrue(any(item["subject"].endswith("F2") for item in todos))
        self.assertFalse(any(item["subject"].endswith("F1") and "仍缺" in item["reason"] for item in todos))
        latest = etl_design.Workbook(book, 2, "2026-12-29")
        review = latest.review()
        self.assertEqual(review["version"], 2)
        self.assertGreaterEqual(review["fields"], 2)
        self.assertEqual(saved["precheck"]["version"], 2)
        self.assertEqual(self.op("index")["todos"][0]["form"], self.id)
        self.assertIn(self.id, self.op("index")["todoForms"])

    def test_blank_answer_keeps_todos_without_new_version(self):
        sheet = self.form()
        body = self.draft_body(sheet)
        preview = self.op("draftPreview", **body)
        self.assertFalse(preview["confirmed"])
        self.assertTrue(preview["todos"])
        saved = self.op("draftSave", **body, token=preview["token"], note="本批尚未确认来源")
        self.assertFalse(saved["saved"])
        self.assertEqual(saved["version"], 1)
        self.assertEqual(mapping_store.load(self.s, self.p)["versions"][0]["version"], 1)
        self.assertTrue(self.op("todos", id=self.id))

    def test_mixed_column_conflict_saves_safe_fields_and_keeps_todo(self):
        sheet = self.fill_one()
        test_interviews.assign(sheet, 4, 1, 访谈纪要="业务答复：按账户汇总")
        mapping = next(s for s in self.raw["sheets"] if s["name"] == "字段映射")
        row = next(item for item in mapping["rows"][1:] if item[1] == "F1")
        row += [""] * (13 - len(row))
        row[12] = "实施已改：按借据汇总"
        self.save(self.raw, 1)
        body = self.draft_body(sheet)
        preview = self.op("draftPreview", **body)
        self.assertEqual(len(preview["confirmed"]), 1)
        self.assertTrue(any("访谈纪要" in item["reason"] for item in preview["todos"]))
        saved = self.op("draftSave", **body, token=preview["token"], note="先合并未冲突列")
        self.assertTrue(saved["saved"])
        book = mapping_store.load(self.s, self.p)["book"]
        mapping = next(s for s in book["sheets"] if s["name"] == "字段映射")
        filled = next(r for r in mapping["rows"][1:] if r[1] == "F1")
        filled += [""] * (13 - len(filled))
        self.assertEqual(filled[4], "acct_no")
        self.assertEqual(filled[12], "实施已改：按借据汇总")
        self.assertTrue(any("访谈纪要" in item["reason"] for item in self.op("todos", id=self.id)))

    def test_validation_failure_keeps_held_column_in_todo(self):
        sheet = self.form()
        test_interviews.assign(sheet, 4, 1, 源字段="acct no", 访谈纪要="业务答复：按账户汇总")
        mapping = next(s for s in self.raw["sheets"] if s["name"] == "字段映射")
        row = next(item for item in mapping["rows"][1:] if item[1] == "F1")
        row += [""] * (13 - len(row))
        row[12] = "实施已改：按借据汇总"
        self.save(self.raw, 1)
        preview = self.op("draftPreview", **self.draft_body(sheet))
        self.assertTrue(any("源字段" in item["reason"] and "访谈纪要" in item["reason"] for item in preview["todos"]))
        self.assertFalse(preview["confirmed"])

    def test_conflict_and_ended_batch_are_rejected_or_kept_todo(self):
        sheet = self.fill_one()
        sheet[1]["rows"][1][sheet[1]["rows"][0].index("目标表")] = "危险;DROP TABLE"
        body = self.draft_body(sheet)
        preview = self.op("draftPreview", **body)
        self.assertTrue(any(item["reason"].startswith("待核实") for item in preview["todos"]))
        self.op("toggle", id=self.id, ended=True, note="先结束再核对")
        with self.assertRaisesRegex(ValueError, "已结束"):
            self.op("draftPreview", **body)
        self.assertEqual(access.INTERVIEWS["draftSave"][0], "mapping")
        self.assertEqual(access.INTERVIEWS["todos"][0], "read")

    def test_blank_target_table_stays_todo_after_mappings_are_filled(self):
        sheet = self.form()
        test_interviews.assign(
            sheet, 4, 1, 源系统="核心", 源表="T_LEDGER", 源字段="acct_no", 源类型="VARCHAR(60)", 加工逻辑="直取"
        )
        test_interviews.assign(
            sheet,
            4,
            2,
            源系统="核心",
            源表="T_LEDGER",
            源字段="balance_fen",
            源类型="NUMBER(18)",
            加工逻辑="直取",
        )
        preview = self.op("draftPreview", **self.draft_body(sheet))
        self.assertTrue(any(item["reason"] == "仍缺：目标表" for item in preview["todos"]))
        self.assertEqual(preview["precheck"]["ready"], 0)

    def followup_sheets(self):
        book = self.op("download", id=self.id, followup=True, mask=False, scope="合成回填核对")
        self.assertIn("Followup", book.filename)
        with book.stream:
            return test_interviews.mapping_excel.read_workbook(
                book.filename, test_interviews.encoded(book.stream.read())
            )["sheets"]

    def test_unconfirmed_items_export_followup_and_reuse_precheck(self):
        sheet = self.fill_one()
        body = self.draft_body(sheet)
        preview = self.op("draftPreview", **body)
        self.op("draftSave", **body, token=preview["token"], note="先确认账户来源")
        masked = self.op("download", id=self.id, followup=True)
        self.assertIn("Followup-Masked", masked.filename)
        with masked.stream:
            hidden = test_interviews.mapping_excel.read_workbook(
                masked.filename, test_interviews.encoded(masked.stream.read())
            )["sheets"]
        hidden_follow = next(item for item in hidden if item["name"] == "追问清单")
        self.assertTrue(hidden_follow["rows"][1:])
        self.assertTrue(all(row[3] == "已脱敏" for row in hidden_follow["rows"][1:]))
        sheets = self.followup_sheets()
        names = [item["name"] for item in sheets]
        self.assertIn("追问清单", names)
        follow = next(item for item in sheets if item["name"] == "追问清单")
        self.assertEqual(follow["rows"][0], ["工作表", "行号", "对象", "未确认原因", "追问说明"])
        self.assertTrue(any(row[2].endswith("F2") for row in follow["rows"][1:]))
        self.assertFalse(any(row[2].endswith("F1") and "仍缺" in row[3] for row in follow["rows"][1:]))
        self.assertTrue(any(row[0] == "取数回填" for row in follow["rows"][1:]))
        self.assertFalse(any(row[0] in ("字段映射", "目标字段", "目标表目录") for row in follow["rows"][1:]))
        mapping = next(item for item in sheets if item["name"] == "取数回填")
        subjects = [row[2] + " · " + row[3] for row in mapping["rows"][1:]]
        self.assertTrue(any(text.endswith("F2") or "F2" in text for text in subjects))
        self.assertFalse(any("F1" in text and "F2" not in text for text in subjects))
        test_interviews.assign(
            sheets,
            4,
            1,
            源系统="核心",
            源表="T_LEDGER",
            源字段="balance_fen",
            源类型="NUMBER(18)",
            加工逻辑="直取",
        )
        encoded = test_interviews.encoded(test_interviews.mapping_excel.write_workbook(sheets))
        checked = self.op("preview", method="answer", id=self.id, encoded=encoded)
        selected = [item["id"] for item in checked["items"] if item["status"] == "可回填"]
        self.assertTrue(selected)
        impact = self.op("impact", method="answer", id=self.id, encoded=encoded, token=checked["token"], selected=selected)
        applied = self.op(
            "apply",
            method="answer",
            id=self.id,
            encoded=encoded,
            token=checked["token"],
            selected=selected,
            stamp=impact["stamp"],
            note="追问后补齐余额来源",
        )
        self.assertGreaterEqual(applied["version"], 3)
        book = mapping_store.load(self.s, self.p)["book"]
        mapping_rows = next(item for item in book["sheets"] if item["name"] == "字段映射")["rows"]
        filled = next(row for row in mapping_rows[1:] if row[1] == "F2")
        self.assertEqual(filled[4], "balance_fen")
        self.assertFalse(any(item["subject"].endswith("F2") for item in self.op("todos", id=self.id)))
        changes = self.op("index")["changes"]
        self.assertTrue(any("追问后补齐余额来源" in item["note"] for item in changes))

    def test_followup_matches_subject_after_rows_move(self):
        sheet = self.form()
        sheet[1]["rows"][1][sheet[1]["rows"][0].index("目标表")] = "R_LOAN"
        for line, field, kind in ((1, "acct_no", "VARCHAR(60)"), (2, "balance_fen", "NUMBER(18)")):
            test_interviews.assign(
                sheet,
                4,
                line,
                源系统="核心",
                源表="T_LEDGER",
                源字段=field,
                源类型=kind,
                加工逻辑="直取",
            )
        test_interviews.assign(sheet, 4, 1, 源字段="acct no")
        body = self.draft_body(sheet)
        preview = self.op("draftPreview", **body)
        self.op("draftSave", **body, token=preview["token"], note="只留下账户字段待核实")
        raw = mapping_store.load(self.s, self.p)
        book = raw["book"]
        mapping = next(item for item in book["sheets"] if item["name"] == "字段映射")
        mapping["rows"][1], mapping["rows"][2] = mapping["rows"][2], mapping["rows"][1]
        self.save(book, raw["versions"][0]["version"])
        sheets = self.followup_sheets()
        follow = next(item for item in sheets if item["name"] == "追问清单")
        mapping_rows = next(item for item in sheets if item["name"] == "取数回填")["rows"][1:]
        self.assertTrue(any(row[2] == "F1" for row in mapping_rows))
        self.assertFalse(any(row[2] == "F2" for row in mapping_rows))
        self.assertTrue(any(row[0] == "取数回填" and "F1" in row[2] for row in follow["rows"][1:]))
        self.assertFalse(any("F2" in row[2] for row in follow["rows"][1:]))

    def test_target_definition_gap_includes_field_confirmation(self):
        raw = mapping_store.load(self.s, self.p)
        book = raw["book"]
        fields = next(item for item in book["sheets"] if item["name"] == "目标字段")
        next(row for row in fields["rows"][1:] if row[1] == "F2")[4] = ""
        self.save(book, raw["versions"][0]["version"])
        self.args["version"] = mapping_store.load(self.s, self.p)["versions"][0]["version"]
        sheet = self.form()
        body = self.draft_body(sheet)
        preview = self.op("draftPreview", **body)
        self.op("draftSave", **body, token=preview["token"], note="目标类型仍缺")
        sheets = self.followup_sheets()
        fields_out = next(item for item in sheets if item["name"] == "字段确认")["rows"]
        follow = next(item for item in sheets if item["name"] == "追问清单")
        self.assertTrue(any(row[2] == "F2" for row in fields_out[1:]))
        self.assertTrue(any(row[0] == "字段确认" and "F2" in row[2] for row in follow["rows"][1:]))

    def test_later_apply_clears_resolved_reply_todos(self):
        sheet = self.form()
        sheet[1]["rows"][1][sheet[1]["rows"][0].index("目标表")] = "危险;DROP TABLE"
        body = self.draft_body(sheet)
        preview = self.op("draftPreview", **body)
        self.op("draftSave", **body, token=preview["token"], note="目标表待核实")
        self.assertTrue(any(item["reason"].startswith("待核实") for item in self.op("todos", id=self.id)))
        self.args["version"] = mapping_store.load(self.s, self.p)["versions"][0]["version"]
        sheet = self.op("download", id=self.id, mask=False, scope="合成回填核对")
        with sheet.stream:
            self.sheet = test_interviews.mapping_excel.read_workbook(
                sheet.filename, test_interviews.encoded(sheet.stream.read())
            )["sheets"]
        self.sheet[1]["rows"][1][self.sheet[1]["rows"][0].index("目标表")] = "R_LOAN"
        self.op("apply", **self.verify(self.answer()))
        self.assertFalse(any(item["reason"].startswith("待核实") for item in self.op("todos", id=self.id)))
        sheets = self.followup_sheets()
        follow = next(item for item in sheets if item["name"] == "追问清单")
        self.assertFalse(any(str(row[3]).startswith("待核实") for row in follow["rows"][1:]))

    def test_followup_requires_open_todos(self):
        self.form()
        with self.assertRaisesRegex(ValueError, "没有未确认项"):
            self.op("download", id=self.id, followup=True, mask=False, scope="合成回填核对")
        sheet = self.form()
        body = self.draft_body(sheet)
        preview = self.op("draftPreview", **body)
        self.op("draftSave", **body, token=preview["token"], note="本批尚未确认来源")
        self.op("toggle", id=self.id, ended=True, note="先结束再核对")
        with self.assertRaisesRegex(ValueError, "已结束"):
            self.op("download", id=self.id, followup=True, mask=False, scope="合成回填核对")

    def test_later_apply_clears_resolved_gap_todos(self):
        sheet = self.fill_one()
        body = self.draft_body(sheet)
        preview = self.op("draftPreview", **body)
        self.op("draftSave", **body, token=preview["token"], note="先确认账户来源")
        self.assertTrue(any(item["subject"].endswith("F2") for item in self.op("todos", id=self.id)))
        self.args["version"] = 2
        sheet = self.op("download", id=self.id, mask=False, scope="合成回填核对")
        with sheet.stream:
            self.sheet = test_interviews.mapping_excel.read_workbook(
                sheet.filename, test_interviews.encoded(sheet.stream.read())
            )["sheets"]
        test_interviews.assign(
            self.sheet,
            4,
            2,
            源系统="核心",
            源表="T_LEDGER",
            源字段="balance_fen",
            源类型="NUMBER(18)",
            加工逻辑="直取",
        )
        self.op("apply", **self.verify(self.answer()))
        self.assertFalse(any(item["subject"].endswith("F2") for item in self.op("todos", id=self.id)))


if __name__ == "__main__":
    unittest.main()

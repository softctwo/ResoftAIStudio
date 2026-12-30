"""Synthetic round trips of restricted interviews and confirmed customer-catalogue suggestions."""

import base64
import datetime as dt
import io
import re
import tempfile
import unittest
import zipfile

from . import (
    access,
    blueprint,
    customer,
    interviews,
    mapping_excel,
    mapping_store,
    materials,
    workbench,
    worklist,
)
from .test_customer import BASE, BIND, NEW


def fixture():
    data = blueprint.empty()
    data["目标表目录"].append(["T1", "", "借据", "信贷"])
    data["目标字段"].extend(
        [
            ["T1", "F1", "acct_no", "账户标识", "VARCHAR(60)", "Y", "Y"],
            ["T1", "F2", "balance_fen", "余额分", "NUMBER(18)", "N", "Y"],
        ]
    )
    data["取数场景"].append(["S1", "T1", "信贷业务"])
    data["字段映射"].extend([["S1", "F1"], ["S1", "F2"]])
    data["访谈问题"].append(["Q1", "", "", "内部待办，不应外发"])
    data["原始访谈留档"] = [["证明材料"], ["不在回填范围"]]
    return dict(name="信贷访谈.xlsx", sheets=blueprint.sheets(data))


def encoded(data):
    return base64.b64encode(data).decode()


def assign(sheets, i, line, **values):
    rows = sheets[i]["rows"]
    rows[line] += [""] * (len(rows[0]) - len(rows[line]))
    for k, v in values.items():
        rows[line][rows[0].index(k)] = v


class InterviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s = workbench.Workbench(tmp.name)
        self.addCleanup(self.s.workers.shutdown)
        self.p = self.s.new_project("合成信贷")["id"]
        self.q = self.s.new_project("其他项目")["id"]
        self.raw = fixture()
        self.save(self.raw, 0)
        self.scope = dict(version=1, scenes=["S1"])
        self.args = self.scope | dict(title="信贷明细", owner="信贷组", due="2026-12-30")

    def save(self, raw, base):
        return mapping_store.save(self.s, self.p, raw, base, "保存原稿")

    def op(self, op, **body):
        return interviews.handle(self.s, dict(project=self.p, actor="实施", confirmed=True, op=op) | body)

    def asset(self, data=BASE):
        raw = data.encode()
        source = materials.store(self.s, self.p, "系统.csv", len(raw), io.BytesIO(raw))
        opts = dict(
            project=self.p,
            system="核心",
            source=dict(id=source["id"]),
            columns=BIND,
            actor="数据组",
            confirmed=True,
            acceptRemoved=True,
        )
        r = customer.handle(self.s, opts | dict(op="preview"))
        return customer.handle(self.s, opts | dict(op="save", token=r["token"], parent=r["parent"]))["id"]

    def form(self):
        self.id = self.op("create", **self.args)["id"]
        x = self.op("download", id=self.id, mask=False, scope="合成回填核对")
        with x.stream:
            self.sheet = mapping_excel.read_workbook(x.filename, encoded(x.stream.read()))["sheets"]
        return self.sheet

    def answer(self):
        return dict(method="answer", id=self.id, encoded=encoded(mapping_excel.write_workbook(self.sheet)))

    def formula_answer(self, cache="合成纪要", cells=None, formats=None):
        """把取数回填访谈纪要改成带可选缓存的合成公式。"""
        assign(self.sheet, 4, 1, 访谈纪要="占位纪要")
        if cells and "S3" in cells:
            assign(self.sheet, 4, 2, 访谈纪要="占位纪要")
        raw = mapping_excel.write_workbook(self.sheet)
        book = io.BytesIO()
        style = ""
        patched_styles = None
        if formats:
            with zipfile.ZipFile(io.BytesIO(raw)) as src:
                text = src.read("xl/styles.xml").decode()
            text = text.replace(
                "</styleSheet>",
                '<numFmts><numFmt numFmtId="164" formatCode="' + formats + '"/></numFmts></styleSheet>',
            )
            match = re.search(r'<cellXfs count="(\d+)">', text)
            self.assertIsNotNone(match)
            style = match.group(1)
            text = text.replace(
                match.group(0),
                '<cellXfs count="' + str(int(style) + 1) + '">',
                1,
            )
            text = text.replace("</cellXfs>", '<xf numFmtId="164" applyNumberFormat="1"/></cellXfs>')
            patched_styles = text.encode()
        with zipfile.ZipFile(io.BytesIO(raw)) as src, zipfile.ZipFile(book, "w") as dst:
            for item in src.infolist():
                data = src.read(item.filename)
                if patched_styles is not None and item.filename == "xl/styles.xml":
                    data = patched_styles
                if item.filename == "xl/worksheets/sheet5.xml":
                    text = data.decode()
                    replacements = cells or {
                        "S2": (
                            '<c r="S2" t="str"><f>"合成纪要"</f><v>' + cache + "</v></c>"
                            if cache is not None
                            else '<c r="S2"><f>"合成纪要"</f></c>'
                        )
                    }
                    for ref, cell in replacements.items():
                        if formats and ' s="' not in cell:
                            cell = cell.replace("<c ", '<c s="' + style + '" ', 1)
                        text, n = re.subn(rf'<c r="{ref}"[^>]*>.*?</c>', cell, text, count=1)
                        self.assertEqual(n, 1)
                    data = text.encode()
                dst.writestr(item, data)
        return dict(method="answer", id=self.id, encoded=encoded(book.getvalue()))

    def verify(self, inputs, selected=None):
        view = self.op("preview", **inputs)
        inputs = inputs | dict(
            token=view["token"],
            selected=selected or [r["id"] for r in view["items"] if r["status"] == "可回填"],
        )
        return inputs | dict(stamp=self.op("impact", **inputs)["stamp"], note="业务授权确认")

    def test_scoped_roundtrip_and_history(self):
        s = self.form()
        self.assertEqual(
            [v["name"] for v in s], ["访谈范围", "表名确认", "字段确认", "场景确认", "取数回填", "填写指引"]
        )
        self.assertNotIn("不应外发", str(s))
        self.assertNotIn("不在回填范围", str(s))
        self.assertFalse(self.op("preview", **self.answer())["items"])
        assign(s, 1, 1, 目标表="R_LOAN")
        assign(s, 3, 1, 负责人="业务一组")
        assign(
            s, 4, 1, 源系统="核心", 源表="T_LEDGER", 源字段="acct_no", 源类型="VARCHAR(60)", 加工逻辑="直取"
        )
        assign(
            s,
            4,
            2,
            源系统="核心",
            源表="T_LEDGER",
            源字段="balance_fen",
            源类型="NUMBER(18)",
            加工逻辑="直取",
        )
        s[4]["rows"][1:] = reversed(s[4]["rows"][1:])
        answer = self.answer()
        plan = self.verify(answer)
        r = self.op("apply", **plan)
        self.assertEqual(
            (r["version"], r["summary"]["sources"], r["summary"]["rows"], r["summary"]["after"]), (2, 2, 4, 1)
        )
        self.assertEqual(mapping_store.load(self.s, self.p, 1)["book"], self.raw)
        result = mapping_store.load(self.s, self.p)["book"]["sheets"]
        self.assertEqual(result[3]["rows"][1][4], "acct_no")
        self.assertEqual(result[-1], self.raw["sheets"][-1])
        self.assertEqual([x["status"] for x in self.op("preview", **answer)["items"]], ["已一致"] * 4)
        self.assertEqual(self.op("index")["rounds"][0]["replies"], 1)
        detail = self.op("change", id=r["id"])
        self.assertEqual((len(detail["items"]), detail["from"]), (4, 1))
        with self.assertRaisesRegex(ValueError, "找不到"):
            self.op("change", id=r["id"], project=self.q)
        inbox = dict(op="inbox", project=self.p)
        self.assertIn(self.id, [r["id"] for r in worklist.handle(self.s, inbox)["items"]])
        self.op("toggle", id=self.id, ended=True, note="答复完成")
        self.assertNotIn(self.id, [r["id"] for r in worklist.handle(self.s, inbox)["items"]])
        with self.assertRaisesRegex(ValueError, "结束"):
            self.op("preview", **answer)
        self.op("toggle", id=self.id, ended=False, note="补充")
        history = self.op("history", id=self.id)
        self.assertEqual(len([item for item in history if item.get("kind") != "export"]), 3)
        self.assertTrue(any(item.get("kind") == "export" and "含原文导出" in item["note"] for item in history))
        with self.assertRaisesRegex(ValueError, "变化"):
            self.op("apply", **plan)

    def test_blank_keeps_value_and_explicit_clear_requires_impact(self):
        book = dict(name="完整账簿.xlsx", sheets=blueprint.sample())
        self.save(book, 1)
        self.args.update(version=2, scenes=["S03"])
        s = self.form()
        assign(s, 1, 1, 目标表="")
        self.assertFalse(self.op("preview", **self.answer())["eligible"])
        assign(s, 1, 1, 目标表="【清空】")
        plan = self.verify(self.answer())
        with self.assertRaisesRegex(ValueError, "单独确认"):
            self.op("apply", **plan)
        r = self.op("apply", **plan, acceptImpact=True)
        self.assertIn("S03", r["summary"]["regressions"])

    def test_renamed_table_propagates_to_other_scenarios(self):
        self.raw["sheets"][2]["rows"].append(["S2", "T1", "担保业务", "", ""])
        self.save(self.raw, 1)
        self.args.update(version=2)
        s = self.form()
        self.assertNotIn("担保业务", str(s))
        assign(s, 1, 1, 目标表="ACCOUNT")
        r = self.op("apply", **self.verify(self.answer()))
        self.assertEqual(r["summary"]["scenes"], 2)

    def test_concurrent_conflict_and_partial(self):
        s = self.form()
        assign(s, 1, 1, 目标表="T_LOAN")
        assign(s, 4, 1, 访谈纪要="可按账户汇总")
        s[4]["rows"].pop()
        plan = self.verify(self.answer())
        self.raw["sheets"][0]["rows"][1][1] = "T_OTHER"
        self.save(self.raw, 1)
        with self.assertRaisesRegex(ValueError, "变化"):
            self.op("apply", **plan)
        after = self.op("preview", **self.answer())
        self.assertEqual([r["status"] for r in after["items"]], ["并发冲突", "可回填"])
        with self.assertRaisesRegex(ValueError, "回填行"):
            self.verify(self.answer(), [after["items"][0]["id"]])
        self.op("apply", **self.verify(self.answer()))
        result = mapping_store.load(self.s, self.p)["book"]["sheets"]
        self.assertEqual(result[0]["rows"][1][1], "T_OTHER")
        self.assertEqual(result[3]["rows"][1][12], "可按账户汇总")

    def mapping_row(self, field="F1", book=None):
        sheets = (book or mapping_store.load(self.s, self.p)["book"])["sheets"]
        sheet = next(s for s in sheets if s["name"] == "字段映射")
        return next(row for row in sheet["rows"][1:] if row[1] == field)

    def test_concurrent_different_columns_merge_by_column(self):
        s = self.form()
        assign(
            s,
            4,
            1,
            源系统="核心",
            源表="T_LEDGER",
            源字段="acct_no",
            源类型="VARCHAR(60)",
            加工逻辑="直取",
            访谈纪要="合成纪要：按账户汇总",
        )
        row = self.mapping_row(book=self.raw)
        row += [""] * (13 - len(row))
        row[2] = "信贷核心"
        self.save(self.raw, 1)
        preview = self.op("preview", **self.answer())
        item = next(r for r in preview["items"] if r["subject"].startswith("S1 · F1"))
        self.assertEqual(item["status"], "可回填")
        self.assertIn("源系统", item["reason"])
        self.op("apply", **self.verify(self.answer()))
        saved = self.mapping_row()
        saved += [""] * (13 - len(saved))
        self.assertEqual(saved[2], "信贷核心")
        self.assertEqual(saved[4], "acct_no")
        self.assertEqual(saved[12], "合成纪要：按账户汇总")

    def test_concurrent_same_column_stays_conflict(self):
        s = self.form()
        assign(s, 4, 1, 访谈纪要="业务答复：按账户汇总")
        row = self.mapping_row(book=self.raw)
        row += [""] * (13 - len(row))
        row[12] = "实施已改：按借据汇总"
        self.save(self.raw, 1)
        preview = self.op("preview", **self.answer())
        item = next(r for r in preview["items"] if r["subject"].startswith("S1 · F1"))
        self.assertEqual(item["status"], "并发冲突")
        self.assertIn("访谈纪要", item["reason"])
        self.assertFalse(preview["eligible"])
        saved = self.mapping_row()
        saved += [""] * (13 - len(saved))
        self.assertEqual(saved[12], "实施已改：按借据汇总")

    def test_concurrent_mixed_columns_write_safe_fields_only(self):
        s = self.form()
        assign(
            s,
            4,
            1,
            源系统="核心",
            源表="T_LEDGER",
            源字段="acct_no",
            源类型="VARCHAR(60)",
            加工逻辑="直取",
            访谈纪要="业务答复：按账户汇总",
        )
        row = self.mapping_row(book=self.raw)
        row += [""] * (13 - len(row))
        row[12] = "实施已改：按借据汇总"
        self.save(self.raw, 1)
        preview = self.op("preview", **self.answer())
        item = next(r for r in preview["items"] if r["subject"].startswith("S1 · F1"))
        self.assertEqual(item["status"], "可回填")
        self.assertIn("访谈纪要", item["reason"])
        self.assertEqual(item.get("held"), ["访谈纪要"])
        self.op("apply", **self.verify(self.answer()))
        saved = self.mapping_row()
        saved += [""] * (13 - len(saved))
        self.assertEqual(saved[4], "acct_no")
        self.assertEqual(saved[12], "实施已改：按借据汇总")

    def directory_type(self, table, field):
        sheets = mapping_store.load(self.s, self.p)["book"]["sheets"]
        sheet = next(s for s in sheets if s["name"] == "源字段目录")
        row = next(item for item in sheet["rows"][1:] if item[1] == table and item[2] == field)
        return row[4] if len(row) > 4 else ""

    def test_source_type_is_not_applied_to_a_changed_source(self):
        row = self.mapping_row(book=self.raw)
        row[:] = ["S1", "F1", "核心", "T_A", "amount", "直取"] + [""] * 9
        directory = next(s for s in self.raw["sheets"] if s["name"] == "源字段目录")
        directory["rows"].extend(
            [
                ["核心", "T_A", "amount", "金额", "VARCHAR(60)"],
                ["核心", "T_B", "amount", "金额", "VARCHAR(60)"],
            ]
        )
        self.save(self.raw, 1)
        self.args["version"] = 2
        sheet = self.form()
        assign(sheet, 4, 1, 源类型="VARCHAR(80)", 访谈纪要="合成纪要：来源已改表")
        book = mapping_store.load(self.s, self.p)["book"]
        self.mapping_row(book=book)[3] = "T_B"
        self.save(book, 2)
        preview = self.op("preview", **self.answer())
        item = next(r for r in preview["items"] if r["subject"].startswith("S1 · F1"))
        self.assertEqual(item["status"], "可回填")
        self.assertIn("源类型", item.get("held") or [])
        self.assertIn("源表", item["reason"])
        self.op("apply", **self.verify(self.answer()))
        saved = self.mapping_row()
        saved += [""] * (13 - len(saved))
        self.assertEqual(saved[3], "T_B")
        self.assertEqual(saved[12], "合成纪要：来源已改表")
        self.assertEqual(self.directory_type("T_A", "amount"), "VARCHAR(60)")
        self.assertEqual(self.directory_type("T_B", "amount"), "VARCHAR(60)")

    def test_default_stays_when_rule_changed_concurrently(self):
        row = self.mapping_row(book=self.raw)
        row[:] = ["S1", "F1", "", "", "", "常量", "1"] + [""] * 8
        self.save(self.raw, 1)
        self.args["version"] = 2
        sheet = self.form()
        assign(sheet, 4, 1, 默认值="2", 访谈纪要="合成纪要：规则已改")
        book = mapping_store.load(self.s, self.p)["book"]
        self.mapping_row(book=book)[5] = "拼接"
        self.save(book, 2)
        preview = self.op("preview", **self.answer())
        item = next(r for r in preview["items"] if r["subject"].startswith("S1 · F1"))
        self.assertEqual(item["status"], "可回填")
        self.assertIn("默认值", item.get("held") or [])
        self.op("apply", **self.verify(self.answer()))
        saved = self.mapping_row()
        saved += [""] * (13 - len(saved))
        self.assertEqual(saved[5], "拼接")
        self.assertEqual(saved[6], "1")
        self.assertEqual(saved[12], "合成纪要：规则已改")

    def test_confirmation_and_tamper(self):
        with self.assertRaisesRegex(ValueError, "授权"):
            self.op("create", **self.args, confirmed=False)
        s = self.form()
        with self.assertRaisesRegex(ValueError, "项目"):
            self.op("download", id=self.id, project=self.q, mask=False, scope="合成回填核对")
        assign(s, 1, 1, 目标表="危险;DROP TABLE")
        self.assertEqual(self.op("preview", **self.answer())["items"][0]["status"], "待核实")
        s[4]["rows"].append(s[4]["rows"][1])
        with self.assertRaisesRegex(ValueError, "标识重复"):
            self.op("preview", **self.answer())
        s[4]["rows"].pop()
        s[4]["rows"][1][3] = "篡改"
        with self.assertRaisesRegex(ValueError, "只读"):
            self.op("preview", **self.answer())
        s[0]["rows"][1][0] = "其他编号"
        with self.assertRaisesRegex(ValueError, "编号"):
            self.op("preview", **self.answer())
        self.assertEqual(access.INTERVIEWS["download"][0], "internal")
        self.assertEqual(access.INTERVIEWS["apply"][0], "mapping")

    def test_shared_source_types_not_merged_if_inconsistent(self):
        s = self.form()
        for n, typ in enumerate(["VARCHAR(80)", "CHAR(24)"], 1):
            assign(s, 4, n, 源表="T_CREDIT", 源字段="contract_no", 源类型=typ)
        self.assertEqual(self.op("preview", **self.answer())["eligible"], 0)
        assign(s, 4, 2, 源类型="VARCHAR(80)")
        accepted = self.verify(self.answer())
        with self.assertRaisesRegex(ValueError, "确认"):
            self.op("apply", **accepted, confirmed=False)
        self.assertEqual(self.op("apply", **accepted)["summary"]["sources"], 1)

    def test_dictionary_pin_and_partial_adoption(self):
        request = self.scope | dict(method="match", asset=self.asset())
        preview = self.op("preview", **request)
        self.assertEqual((preview["eligible"], preview["cells"]), (2, 10))
        self.assertIn("中英文名", preview["items"][0]["hint"])
        mapping_store.save(self.s, self.q, self.raw, 0, "初始")
        with self.assertRaisesRegex(ValueError, "项目"):
            self.op("preview", **request, project=self.q)
        plan = self.verify(request, [preview["items"][0]["id"]])
        self.op("apply", **plan)
        stats = self.op("index")
        self.assertEqual(stats["scenes"][0]["gaps"], 1)
        self.assertEqual(stats["changes"][0]["asset"], request["asset"])
        request["version"] = 2
        another = self.verify(request)
        self.asset(NEW)
        with self.assertRaisesRegex(ValueError, "新版"):
            self.op("apply", **another)
        self.assertEqual(self.op("index")["version"], 2)

    def test_name_collision_and_business_disagreement(self):
        sample = BASE.replace("余额分", "应付利息") + "OTHER,acct_no,VARCHAR(60),账户标识,N,Y\n"
        p = self.op("preview", **self.scope, method="match", asset=self.asset(sample))
        self.assertEqual(p["eligible"], 0)
        self.assertEqual([r["row"] for r in p["items"]], [2, 3])
        self.assertEqual(dict(p["source"]["skipped"]), {"同名异义": 1, "同名多义": 1})

    def wide(self, tables, fields, scenes_per_table=1, links_per_scene=None):
        data = blueprint.empty()
        links_per_scene = fields if links_per_scene is None else links_per_scene
        for t in range(1, tables + 1):
            tid = f"T{t}"
            data["目标表目录"].append([tid, "", f"合成表{t}", "信贷"])
            for i in range(1, fields + 1):
                data["目标字段"].append([tid, f"{tid}F{i}", f"col_{i}", f"字段{i}", "VARCHAR(32)", "N", "N"])
            for s in range(1, scenes_per_table + 1):
                sid = f"{tid}S{s}"
                data["取数场景"].append([sid, tid, f"场景{t}-{s}"])
                for i in range(1, links_per_scene + 1):
                    data["字段映射"].append([sid, f"{tid}F{i}"])
        return dict(name="合成宽表访谈.xlsx", sheets=blueprint.sheets(data))

    def batch_args(self, scenes, version=2):
        return dict(version=version, scenes=scenes, title="合成宽表确认", owner="信贷组", due="2026-12-30")

    def download_sheets(self, form_id):
        x = self.op("download", id=form_id, mask=False, scope="合成回填核对")
        with x.stream:
            return mapping_excel.read_workbook(x.filename, encoded(x.stream.read()))["sheets"]

    def test_over_limit_suggests_scene_split_and_keeps_row_tokens(self):
        self.save(self.wide(1, 1800, 3), 1)
        scenes = ["T1S1", "T1S2", "T1S3"]
        args = self.batch_args(scenes)
        with self.assertRaisesRegex(ValueError, "拆"):
            self.op("create", **args)
        plan = self.op("split", version=2, scenes=scenes)
        self.assertTrue(plan["over"])
        self.assertFalse(plan["blocked"])
        self.assertGreaterEqual(len(plan["batches"]), 2)
        packed = [sid for batch in plan["batches"] for sid in batch["scenes"]]
        self.assertEqual(packed, scenes)
        for batch in plan["batches"]:
            self.assertLessEqual(batch["links"], 5000)
            self.assertLessEqual(batch["rows"], 15000)
            self.assertTrue(batch["scenes"])
        created = self.op("create", **args, split=True)
        self.assertEqual(len(created["ids"]), len(plan["batches"]))
        tokens = []
        table_tokens = []
        field_tokens = []
        for form_id, batch in zip(created["ids"], plan["batches"], strict=True):
            sheets = self.download_sheets(form_id)
            mapping = sheets[4]["rows"]
            self.assertEqual(len(mapping) - 1, batch["links"])
            tokens.append({row[0] for row in mapping[1:]})
            table_tokens.append(sheets[1]["rows"][1][0])
            field_tokens.append(sheets[2]["rows"][1][0])
            first = mapping[1]
            first += [""] * (len(mapping[0]) - len(first))
            first[mapping[0].index("访谈纪要")] = "合成纪要，按账户汇总"
            preview = self.op(
                "preview",
                method="answer",
                id=form_id,
                encoded=encoded(mapping_excel.write_workbook(sheets)),
            )
            hit = next(item for item in preview["items"] if item["id"] == first[0])
            self.assertEqual(hit["status"], "可回填")
        self.assertTrue(tokens[0].isdisjoint(tokens[1]))
        self.assertEqual(table_tokens[0], table_tokens[1])
        self.assertEqual(field_tokens[0], field_tokens[1])
        rounds = self.op("index")["rounds"]
        self.assertEqual({r["id"] for r in rounds}, set(created["ids"]))

    def test_row_limit_splits_by_scene_without_raising_batch_cap(self):
        self.save(self.wide(9, 1800, 1, 1), 1)
        scenes = [f"T{n}S1" for n in range(1, 10)]
        plan = self.op("split", version=2, scenes=scenes)
        self.assertTrue(plan["over"])
        self.assertGreater(plan["rows"], 15000)
        self.assertLessEqual(plan["links"], 5000)
        self.assertGreaterEqual(len(plan["batches"]), 2)
        for batch in plan["batches"]:
            self.assertLessEqual(batch["rows"], 15000)
            self.assertLessEqual(batch["links"], 5000)
        created = self.op("create", **self.batch_args(scenes), split=True)
        self.assertEqual(len(created["ids"]), len(plan["batches"]))
        sheets = self.download_sheets(created["ids"][0])
        token = sheets[4]["rows"][1][0]
        assign(sheets, 4, 1, 访谈纪要="合成行标识回填")
        preview = self.op(
            "preview",
            method="answer",
            id=created["ids"][0],
            encoded=encoded(mapping_excel.write_workbook(sheets)),
        )
        self.assertEqual(preview["items"][0]["id"], token)
        self.assertEqual(preview["items"][0]["status"], "可回填")

    def test_single_scene_over_limit_cannot_split_by_scene(self):
        self.save(self.wide(1, 5001, 1), 1)
        plan = self.op("split", version=2, scenes=["T1S1"])
        self.assertTrue(plan["over"])
        self.assertIn("无法只按场景拆分", plan["blocked"])
        self.assertEqual(plan["batches"], [])
        with self.assertRaisesRegex(ValueError, "无法只按场景拆分"):
            self.op("create", **self.batch_args(["T1S1"]), split=True)
        self.assertFalse(self.op("index")["rounds"])

    def test_formula_answer_lists_coordinates_and_solidifies_cached_value(self):
        self.form()
        body = self.formula_answer()
        with self.assertRaisesRegex(ValueError, r"取数回填!S2"):
            self.op("preview", **body)
        view = self.op("preview", **body, solidify=True)
        self.assertEqual(view["items"][0]["status"], "可回填")
        self.assertEqual(view["items"][0]["changes"][0]["after"], "合成纪要")
        self.assertEqual(view["formulas"][0]["sheet"], "取数回填")
        self.assertEqual(view["formulas"][0]["cell"], "S2")
        self.assertEqual(view["formulas"][0]["formula"], '="合成纪要"')
        self.assertEqual(view["formulas"][0]["value"], "合成纪要")
        draft = self.op("draftPreview", id=self.id, encoded=body["encoded"], solidify=True)
        self.assertEqual(draft["formulas"][0]["cell"], "S2")
        self.assertEqual(draft["confirmed"][0]["changes"][0]["after"], "合成纪要")
        applied = self.op("apply", **self.verify(body | dict(solidify=True)))
        detail = self.op("change", id=applied["id"])
        self.assertEqual(detail["formulas"][0]["formula"], '="合成纪要"')
        self.assertEqual(detail["formulas"][0]["value"], "合成纪要")
        book = mapping_store.load(self.s, self.p)["book"]["sheets"]
        note = book[3]["rows"][1]
        self.assertEqual(note[note.index("合成纪要") if "合成纪要" in note else -1], "合成纪要")
        self.assertNotIn("=", "".join(note))

    def test_formula_without_cache_cannot_solidify(self):
        self.form()
        body = self.formula_answer(cache=None)
        with self.assertRaisesRegex(ValueError, r"取数回填!S2"):
            self.op("preview", **body)
        with self.assertRaisesRegex(ValueError, r"S2"):
            self.op("preview", **body, solidify=True)
        self.assertEqual(mapping_store.load(self.s, self.p)["versions"][0]["version"], 1)
        with self.assertRaisesRegex(ValueError, r"取数回填!S2"):
            self.op("draftPreview", id=self.id, encoded=body["encoded"])

    def test_formula_solidify_keeps_percent_and_date_display(self):
        self.form()
        percent = self.formula_answer(
            cells={"S2": '<c r="S2"><f>1/8</f><v>0.125</v></c>'},
            formats="0.00%",
        )
        view = self.op("preview", **percent, solidify=True)
        self.assertEqual(view["items"][0]["changes"][0]["after"], "12.50%")
        self.assertEqual(view["formulas"][0]["value"], "12.50%")
        serial = str((dt.datetime(2025, 12, 30) - dt.datetime(1899, 12, 30)).days)
        self.form()
        dated = self.formula_answer(
            cells={"S2": '<c r="S2"><f>DATE(2025,12,30)</f><v>' + serial + "</v></c>"},
            formats="yyyyMMdd",
        )
        view = self.op("preview", **dated, solidify=True)
        self.assertEqual(view["formulas"][0]["value"], "20251230")
        self.form()
        opaque = self.formula_answer(
            cells={"S2": '<c r="S2"><f>1234.5</f><v>1234.5</v></c>'},
            formats="#,##0.00",
        )
        with self.assertRaisesRegex(ValueError, r"取数回填!S2"):
            self.op("preview", **opaque, solidify=True)

    def test_formula_audit_keeps_full_text_and_shared_follower(self):
        self.form()
        long_formula = '="' + ("甲" * 520) + '"'
        body = self.formula_answer(
            cells={"S2": '<c r="S2" t="str"><f>' + long_formula[1:] + "</f><v>合成纪要</v></c>"}
        )
        view = self.op("preview", **body, solidify=True)
        self.assertEqual(view["formulas"][0]["formula"], long_formula)
        self.form()
        shared = self.formula_answer(
            cells={
                "S2": '<c r="S2"><f t="shared" ref="S2:S3" si="0">A2</f><v>1</v></c>',
                "S3": '<c r="S3"><f t="shared" si="0"/><v>2</v></c>',
            }
        )
        view = self.op("preview", **shared, solidify=True)
        formulas = {item["cell"]: item["formula"] for item in view["formulas"]}
        self.assertEqual(formulas["S2"], "=A2")
        self.assertEqual(formulas["S3"], "=A3")

    def test_default_export_masks_customer_fields_and_records_audit(self):
        raw = fixture()
        raw["sheets"][0]["rows"][1][1] = "R_LOAN"
        raw["sheets"][2]["rows"][1][3] = "biz_date=:day8"
        raw["sheets"][3]["rows"][1][2:13] = [
            "核心",
            "T_LEDGER",
            "acct_no",
            "直取",
            "",
            "",
            "",
            "",
            "",
            "",
            "合成纪要：按账户汇总",
        ]
        raw["sheets"][3]["rows"][2] += [""] * (len(raw["sheets"][3]["rows"][0]) - len(raw["sheets"][3]["rows"][2]))
        raw["sheets"][3]["rows"][2][5] = "TRIM(T_LEDGER.balance_fen)"
        self.save(raw, 1)
        self.args["version"] = 2
        self.id = self.op("create", **self.args)["id"]
        masked = self.op("download", id=self.id)
        self.assertIn("Masked", masked.filename)
        with masked.stream:
            sheets = mapping_excel.read_workbook(masked.filename, encoded(masked.stream.read()))["sheets"]
        mapping = sheets[4]["rows"]
        mapping[1] += [""] * (len(mapping[0]) - len(mapping[1]))
        names = sheets[1]["rows"]
        names[1] += [""] * (len(names[0]) - len(names[1]))
        fields = sheets[2]["rows"]
        fields[1] += [""] * (len(fields[0]) - len(fields[1]))
        self.assertEqual(names[1][names[0].index("目标表")], "")
        self.assertEqual(fields[1][fields[0].index("目标字段")], "")
        self.assertEqual(mapping[1][mapping[0].index("目标字段")], "")
        self.assertEqual(mapping[1][mapping[0].index("源系统")], "")
        self.assertEqual(mapping[1][mapping[0].index("源表")], "")
        self.assertEqual(mapping[1][mapping[0].index("访谈纪要")], "")
        self.assertEqual(mapping[1][mapping[0].index("加工逻辑")], "直取")
        mapping[2] += [""] * (len(mapping[0]) - len(mapping[2]))
        self.assertEqual(mapping[2][mapping[0].index("加工逻辑")], "")
        self.assertNotIn("T_LEDGER", str(sheets))
        self.assertNotIn("balance_fen", str(mapping[2]))
        self.assertEqual(sheets[3]["rows"][1][sheets[3]["rows"][0].index("过滤条件")], "")
        self.assertIn("空白表示已脱敏", str(sheets[-1]["rows"]))
        with self.assertRaisesRegex(ValueError, "确认授权范围"):
            interviews.handle(
                self.s,
                dict(
                    project=self.p,
                    actor="实施",
                    confirmed=False,
                    op="download",
                    id=self.id,
                    mask=False,
                    scope="发给信贷组核对来源",
                ),
            )
        with self.assertRaisesRegex(ValueError, "导出范围"):
            self.op("download", id=self.id, mask=False, scope="")
        plain = self.op("download", id=self.id, mask=False, scope="发给信贷组核对来源")
        self.assertNotIn("Masked", plain.filename)
        with plain.stream:
            original = mapping_excel.read_workbook(plain.filename, encoded(plain.stream.read()))["sheets"]
        row = original[4]["rows"][1]
        row += [""] * (len(original[4]["rows"][0]) - len(row))
        self.assertEqual(original[1]["rows"][1][original[1]["rows"][0].index("目标表")], "R_LOAN")
        self.assertEqual(row[original[4]["rows"][0].index("源系统")], "核心")
        self.assertEqual(row[original[4]["rows"][0].index("访谈纪要")], "合成纪要：按账户汇总")
        second = original[4]["rows"][2]
        second += [""] * (len(original[4]["rows"][0]) - len(second))
        self.assertEqual(second[original[4]["rows"][0].index("加工逻辑")], "TRIM(T_LEDGER.balance_fen)")
        with self.s.db() as db:
            rows = list(
                db.execute(
                    "SELECT actor,masked,followup,scope FROM interview_exports WHERE form=? ORDER BY created,rowid",
                    (self.id,),
                )
            )
        self.assertEqual(
            [(r["actor"], r["masked"], r["followup"], r["scope"]) for r in rows],
            [("实施", 1, 0, "脱敏导出"), ("实施", 0, 0, "发给信贷组核对来源")],
        )
        history = self.op("history", id=self.id)
        self.assertEqual(
            [item["note"] for item in history if item.get("kind") == "export"],
            ["含原文导出 · 访谈表 · 发给信贷组核对来源", "脱敏导出 · 访谈表 · 脱敏导出"],
        )

    def test_under_limit_split_keeps_one_batch(self):
        plan = self.op("split", **self.scope)
        self.assertFalse(plan["over"])
        self.assertEqual(plan["batches"], [dict(scenes=["S1"], rows=plan["rows"], links=plan["links"])])
        created = self.op("create", **self.args, split=True)
        self.assertEqual(created["ids"], [created["id"]])
        self.assertEqual(len(self.op("index")["rounds"]), 1)

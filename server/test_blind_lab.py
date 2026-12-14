"""Reproducible metadata-only laboratory, synthetic wide CSV and normalized XLSX inputs."""

from __future__ import annotations

import base64
import copy
import csv
import io
import json
from pathlib import Path
import tempfile
from unittest import mock, TestCase
import zipfile

from scripts.mapping_lab import benchmark as lab, full_model, predict, reference, reexport, worker, worksheets
from . import blueprint, mapping_excel


def example(n=0):
    head = ["字段名称", "中文名称", "类型", "主键", "是否可空", "使用位置", "备注"]
    names = [
        "过滤条件",
        "源系统",
        "表中文名称",
        "表英文名称",
        "字段中文名称",
        "字段英文名称",
        "加工逻辑",
        "访谈纪要",
    ]
    head += names + [k + ".1" for k in names]
    rows = [head]
    for idx, (zh, en) in enumerate([("借据编号", "loan_id"), ("贷款余额", "balance")]):
        row = [en, zh, "VARCHAR(32)", "Y" if not idx else "N", "F", "附件机密", "排除的说明"]
        for system in ("A组", "B组"):
            row += ["隐藏过滤", system, "贷款表", "LOANS", zh, en, "直取", "秘密笔记"]
        rows.append(row)
    return dict(name=f"合成借据余额表{n}", rows=rows)


def save_wide(folder, index=0):
    sample = example(index)
    path = folder / (sample["name"] + ".csv")
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(sample["rows"])
    return path


class IndependentLocalModel(TestCase):
    def setUp(self):
        self.doc = reference.project(reference.prepare(dict(sheets=[example()], warnings=[])))

    def test_model_gets_unranked_complete_metadata_and_no_answers(self):
        history = []

        def ask(req, schema):
            history.append(req)
            if "branches" in schema:
                return dict(branches=[dict(main="T2", side="X"), dict(main="T1", side="T2")])
            self.assertEqual(list(schema), ["Q1", "Q2"])
            return dict(Q1="F3", Q2="F4") if req["本分支主表"] == "T2" else dict(Q1="U1", Q2="X")

        draft = full_model.predict(self.doc, ask)
        branches = list(draft.values())[0]["branches"]
        self.assertEqual(len(history), 3)
        self.assertEqual([r["main"][0] for r in branches], ["b组", "a组"])
        self.assertEqual([r["kind"] for r in branches[1]["rows"].values()], ["分转元", ""])
        self.assertEqual(branches[1]["side"], branches[0]["main"])
        for req in history:
            packed = req["全部来源(表号,系统号,物理名,中文名,列)"]
            self.assertEqual(sum(len(t[-1]) for t in packed), 4)
            self.assertNotRegex(
                str(req), "隐藏过滤|秘密笔记|附件机密|排除的说明|A组|B组|a组|b组|候选|评分|原场景"
            )
        self.assertNotIn("本分支主表", history[0])
        self.assertNotIn("目标编号", history[0])

    def test_invalid_main_cannot_fall_back_to_agent_or_first_table(self):
        with self.assertRaisesRegex(ValueError, "字典外表"):
            full_model.predict(self.doc, lambda *_: dict(branches=[dict(main="T99", side="X")]))
        empty = full_model.predict(self.doc, lambda *_: dict(branches=[]))
        self.assertEqual(list(empty.values())[0]["branches"], [])
        data = full_model.Dictionary(self.doc["sources"])
        self.assertFalse(data.row("F999")["refs"])
        self.assertEqual(data.row("F999")["kind"], "")
        with self.assertRaises(ValueError):
            data.row(["F1"])

    def test_full_input_too_large_does_not_issue_truncated_prompt(self):
        with (
            mock.patch.object(full_model.local_model, "_model", return_value=(123, "fake")),
            mock.patch.object(full_model.local_model, "_request") as post,
        ):
            with self.assertRaisesRegex(ValueError, "上下文"):
                full_model.generate({"x": "长" * 13000}, {"x": {}})
            post.assert_not_called()
            post.return_value = {"done_reason": "length"}
            with self.assertRaisesRegex(ValueError, "截断"):
                full_model.generate({"x": "short"}, {"x": {}})


class Boundary(TestCase):
    def test_mapping_reassignments_filters_notes_and_constants_do_not_change_predictor_input(self):
        book = dict(sheets=[example()], warnings=[])
        cloned = copy.deepcopy(book)
        a = reference.prepare(book)
        projected = reference.project(a)
        self.assertEqual(book, cloned)
        self.assertEqual(len(projected["sources"]), 4)
        self.assertEqual(len(projected["targets"]), 1)
        self.assertEqual(len(next(iter(a["answers"].values()))["groups"]), 2)
        for word in ("附件机密", "备注", "排除的说明", "过滤", "秘密笔记", "直取", "场景"):
            self.assertNotIn(word, predict.encode(projected).decode())
        for row in cloned["sheets"][0]["rows"][1:]:
            row[5:7] = ["之前的业务说明", "额外限制"]
            row[7:] = row[15:] + row[7:15]
            row[7] = "另一种过滤"
            row[13] = "任意表达式"
            row[14] = "建议不取"
        b = reference.prepare(cloned)
        self.assertNotEqual(a["answers"], b["answers"])
        self.assertEqual(projected, reference.project(b))
        self.assertEqual(predict.run(projected), predict.run(reference.project(b)))

    def test_reject_unexpected_attributes_before_inference(self):
        for pos, key in [("root", "answer"), ("source", "usage"), ("target", "scene"), ("field", "rule")]:
            doc = reference.project(reference.prepare(dict(sheets=[example()], warnings=[])))
            target = doc["targets"][0]
            dst = dict(root=doc, source=doc["sources"][0], target=target, field=target["fields"][0])[pos]
            dst[key] = "malformed"
            with self.assertRaisesRegex(ValueError, "只允许"):
                worker.validate(doc)
        for event in ("open", "subprocess.Popen", "socket.connect", "os.listdir"):
            with self.assertRaises(PermissionError):
                worker.restrict(event, ())
        worker.restrict("socket.connect", (None, ("127.0.0.1", 11434)), 11434)
        with self.assertRaises(PermissionError):
            worker.restrict("socket.connect", (None, ("127.0.0.1", 5000)), 11434)

    def test_sealed_foreign_predictions_and_missing_targets_fail(self):
        doc = reference.project(reference.prepare(dict(sheets=[example()], warnings=[])))
        packet = predict.run(doc)
        original = copy.deepcopy(packet)
        item = next(iter(packet["results"].values()))
        field = next(iter(item["branches"][0]["rows"].values()))
        field["refs"] = [["foreign", "table", "field"]]
        with self.assertRaisesRegex(ValueError, "字典以外"):
            lab.validate(doc, packet)
        with self.assertRaisesRegex(ValueError, "不匹配"):
            lab.validate(doc, dict(original, results={}))
        with self.assertRaisesRegex(ValueError, "不匹配"):
            lab.validate(doc, dict(original, input="0"))

    def test_partition_by_table_is_stable_without_cross_group_field_leaks(self):
        sheets = [example(i) for i in range(9)]
        a = reference.prepare({"sheets": sheets, "warnings": []})
        b = reference.prepare({"sheets": sheets[::-1], "warnings": []})
        self.assertEqual(reference.split(a), reference.split(b))
        self.assertEqual(3, list(reference.split(a).values()).count("holdout"))
        self.assertEqual(reference.project(a), reference.project(b))
        self.assertEqual(
            reference.sources(a["catalog"], exclude=next(iter(a["targets"]))), reference.project(b)["sources"]
        )

    def test_stress_rebuilds_consensus_without_target_metadata(self):
        corpus = reference.prepare({"sheets": [example()], "warnings": []})
        self.assertEqual(reference.sources(corpus["catalog"], exclude=next(iter(corpus["answers"]))), [])
        c = {
            ("s", "t", "key"): [("one", "A表", "姓名", "VARCHAR(32)"), ("two", "B表", "账号", "VARCHAR(20)")]
        }
        self.assertFalse(reference.sources(c)[0]["name"])
        self.assertEqual(reference.sources(c, "one")[0]["name"], "账号")
        self.assertEqual(reference.sources(c, "one")[0]["label"], "B表")

    def test_data_written_only_to_private_new_directories(self):
        with self.assertRaisesRegex(ValueError, ".data"):
            lab.private_dir(lab.ROOT / "not-private")
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            with self.assertRaises(FileExistsError):
                lab.private_dir(base)
            f = base / "new"
            predict.write(f, {"a": 1})
            with self.assertRaises(FileExistsError):
                predict.write(f, {"a": 2})
            self.assertEqual(json.loads(f.read_bytes()), {"a": 1})

    def test_end_to_end_unseen_rows_coverage_and_xlsx_inert_content(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            f = save_wide(d)
            x = example(1)
            for row in x["rows"][1:]:
                row[7:] = [""] * 16
            with (d / "空白.csv").open("w", encoding="utf-8", newline="") as file:
                csv.writer(file).writerows(x["rows"])
            f.write_text(f.read_text(encoding="utf-8-sig").replace("直取", "=2+2", 1), encoding="utf-8")
            out = d / "report"
            profile = lab.prepare(d, out)
            self.assertEqual(profile["partition"], dict(dev=1, unlabeled=1))
            with mock.patch.object(lab.scoring, "evaluate", side_effect=AssertionError("score prematurely")):
                lab.blind(out)
            m = lab.report(out)
            self.assertEqual(m["agent"]["all_multi"]["strict_hit"], 3)
            self.assertEqual(m["excluded"]["all_multi"]["direct_available"], 0)
            self.assertEqual(m["excluded"]["all_multi"]["strict"], 3)
            file = next(out.glob("*.xlsx"))
            data = mapping_excel.read_workbook("合成.xlsx", base64.b64encode(file.read_bytes()).decode())
            sheets = {s["name"]: s["rows"] for s in data["sheets"]}
            self.assertEqual(len(sheets["逐字段对照"]), 9)
            self.assertEqual(len(sheets["逐表结果"]), 3)
            totals = {r[0]: r[3] for r in sheets["按来源构成"][1:]}
            self.assertEqual(totals, {"开发": "1", "全部有标签": "1"})
            self.assertEqual(len(sheets["多场景矩阵"]), 3)
            self.assertNotIn("口径访谈", sheets)
            self.assertIn("=2+2", str(sheets["逐字段对照"]))
            with zipfile.ZipFile(io.BytesIO(file.read_bytes())) as z:
                self.assertFalse(any(b"<f>" in z.read(n) for n in z.namelist()))
            (out / "agent.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "替换"):
                lab.score(out)

    def test_dictionary_replaces_inferred_catalog_instead_of_merging(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            f = save_wide(d)
            dictionary = d / "external.csv"
            header = "源系统,源表,源字段,中文名,表中文名,数据类型,主键,是否可空\n"
            entry = "S1,XX,LOAN_ID,借据编号,贷款表,VARCHAR(32),Y,N\n"
            dictionary.write_text(header + entry, encoding="utf-8")
            out = d / "trial"
            profile = lab.prepare(f, out, dictionary)
            self.assertEqual(profile["mode"], "独立字典")
            doc = lab.load(out, "metadata")
            self.assertEqual(len(doc["sources"]), 1)
            self.assertEqual(doc["sources"][0]["key"], "Y")
            self.assertEqual(doc["sources"][0]["required"], "Y")
            self.assertFalse((out / "provenance.json").exists())
            dictionary.write_text(header + entry + entry, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "重复"):
                reference.independent(dictionary)
            dictionary.write_text(
                header.rstrip() + ",加工逻辑\n" + entry.rstrip() + ",直取\n", encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "字典列"):
                reference.independent(dictionary)
            (out / "gold.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "指纹"):
                lab.verify(out)

    def test_typed_standard_book_separates_catalog_from_source_assignments(self):
        raw = blueprint.empty()
        raw["目标表目录"].append(["T", "T1", "贷款余额", "业务", "来源"])
        raw["目标字段"].append(["T", "V", "amount", "贷款余额", "INTEGER", "N", "Y", "", "位置"])
        raw["取数场景"].append(["S", "T", "所有", "WHERE 1", ""])
        raw["字段映射"].append(["S", "V", "a", "loans", "amt", "直取"])
        raw["源字段目录"].append(["a", "loans", "amt", "贷款余额", "INTEGER", "贷款表"])
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder) / "original.xlsx"
            f.write_bytes(mapping_excel.write_workbook(blueprint.sheets(raw)))
            corpus = reference.prepare(reference.read(f)[0])
            self.assertTrue(corpus["standard"])
            doc = reference.project(corpus)
            self.assertEqual(doc["sources"][0]["type"], "INTEGER")
            self.assertNotIn("WHERE", str(doc))
            self.assertEqual(len(predict.run(doc)["results"]), 1)


class ReviewWorkbook(TestCase):
    @staticmethod
    def sheets(out):
        blob = next(out.glob("*.xlsx")).read_bytes()
        result = mapping_excel.read_workbook("合成.xlsx", base64.b64encode(blob).decode())
        return {s["name"]: s["rows"] for s in result["sheets"]}

    def test_parameter_changes_are_visible_and_blank_rows_do_not_become_null(self):
        x = example()
        for n, value in enumerate(("001", "002")):
            i = 7 + 8 * n
            x["rows"][2][i : i + 8] = [""] * 6 + ["常量 '" + value + "'", ""]
        y = example(2)
        y["rows"][2][7:15] = [""] * 6 + ["置空", ""]
        y["rows"][2][15:] = [""] * 8
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for sample in (x, y):
                with (root / (sample["name"] + ".csv")).open("w", encoding="utf-8", newline="") as f:
                    csv.writer(f).writerows(sample["rows"])
            out = root / "report"
            lab.prepare(root, out)
            lab.blind(out, stress=False)
            stats = lab.report(out)["agent"]["all_multi"]
            sheets = self.sheets(out)
            matrix = sheets["多场景矩阵"][1:]
            self.assertEqual(len(matrix), 4)
            self.assertCountEqual([r[5] for r in matrix], ["来源不同"] * 2 + ["参数不同", "尚缺依据"])
            self.assertEqual(sum(r[6] == "一致" for r in matrix), stats["whole_hit"])
            topics = sheets["口径访谈"][1:]
            cases = sheets["口径适用明细"][1:]
            self.assertEqual(len(topics), 2)
            self.assertEqual(len(cases), 3)
            top = next(t for t in topics if t[3] == "常量")
            self.assertEqual(top[5:9], ["2", "1", "2", "置空"])
            self.assertIn("分组条件", top[10])
            self.assertCountEqual([t[7] for t in cases if t[0] == top[0]], ["001", "002"])
            self.assertEqual(sum(t[6] == "置空" for t in cases), 1)

    def test_whole_field_requires_exact_multiplicity_and_kind(self):
        a = dict(kind="常量", value="001", refs=[])
        b = dict(kind="置空", value="", refs=[])

        def rows(*rs):
            return [dict(score=True, ref=r) for r in rs]

        self.assertEqual(worksheets.outcome(rows(a, b), [b, a]), ("取法不同", "一致"))
        self.assertEqual(worksheets.outcome(rows(a, a), [a]), ("取法相同", "不符"))
        self.assertEqual(worksheets.outcome(rows(a, b), [a, b, a]), ("取法不同", "不符"))

    def test_topic_cannot_combine_incomplete_identifiers_across_targets(self):
        fields = dict(f1=dict(name="机构", field=""), f2=dict(name="", field="x"))
        gold = {k: dict(fields=fields, title=k) for k in ("t1", "t2")}
        audit = [
            dict(
                score=True,
                fid=fid,
                ref=dict(kind="常量", value="0", sheet="合成", line=3),
                branch=0,
                pred={},
                group=1,
            )
            for fid in fields
        ]
        items = {k: dict(split="dev", audit=audit) for k in gold}
        topics, cases = worksheets.interviews(gold, items, list(gold))
        self.assertEqual(len(topics[2]), 4)
        self.assertEqual(len(set(r[0] for r in cases[2])), 4)
        self.assertTrue(all(r[8] == "未覆盖分支" for r in cases[2]))

    def test_reexport_does_not_run_inference_or_mutate_sealed_trial(self):
        with tempfile.TemporaryDirectory() as temp:
            d = Path(temp)
            f = save_wide(d)
            old, out = d / "first", d / "second"
            lab.prepare(f, old)
            lab.blind(old, parts=("dev",), stress=False)
            metrics = lab.report(old)
            seal = lab.load(old, "sealed")
            # A previous, compatible version without the new presentation modules.
            for key in reexport.PRESENTATION:
                if key.endswith("workbook.py"):
                    seal["source"][key] = "a" * 64
                else:
                    del seal["source"][key]
            (old / "sealed.json").write_bytes(predict.encode(seal))
            before = {p.name: lab.sha(p) for p in old.iterdir()}
            with mock.patch.object(predict, "run", side_effect=AssertionError("must not predict again")):
                self.assertEqual(metrics, reexport.reexport(f, old, out))
            self.assertEqual(before, {p.name: lab.sha(p) for p in old.iterdir()})
            for name in ("sealed.json", "inputs.json", "agent.json", "metrics.json"):
                self.assertEqual(before[name], lab.sha(out / name))
            stamp = lab.load(out, "reexport")
            self.assertEqual(stamp["sealed"], before["sealed.json"])
            self.assertEqual(stamp["source"], lab.provenance())
            self.assertEqual(stamp["metrics"], before["metrics.json"])
            sheets = self.sheets(out)
            self.assertIn("未再次调用", sheets["评测口径"][1][1])
            self.assertIn("本次制表", str(sheets["复现指纹"]))
            with self.assertRaises(FileExistsError):
                reexport.reexport(f, old, out)
            with self.assertRaisesRegex(ValueError, "原结果目录"):
                reexport.reexport(f, old, old / "child")

    def test_reexport_fails_closed_for_changed_programs_inputs_predictions_and_metrics(self):
        with tempfile.TemporaryDirectory() as temp:
            d = Path(temp)
            f = save_wide(d)
            old = d / "first"
            lab.prepare(f, old)
            lab.blind(old, stress=False)
            lab.report(old)
            seal = lab.load(old, "sealed")
            changes = copy.deepcopy(seal)
            changes["source"][str(Path("server", "agent_scoring.py"))] = "0" * 64
            foreign = copy.deepcopy(seal)
            foreign["outputs"]["../outside"] = "1" * 64
            cases = (
                ("封存预测清单", old / "sealed.json", predict.encode(foreign)),
                ("程序已变更", old / "sealed.json", predict.encode(changes)),
                ("被改动", old / "agent.json", b"{}"),
                ("逐组复算", old / "metrics.json", b"{}"),
                ("原始材料", f, f.read_bytes() + b"\n"),
            )
            for i, (error, file, changed) in enumerate(cases):
                out = d / ("reject" + str(i))
                before = file.read_bytes()
                with self.subTest(error=error):
                    try:
                        file.write_bytes(changed)
                        with self.assertRaisesRegex(ValueError, error):
                            reexport.reexport(f, old, out)
                        self.assertEqual(list(out.glob("*.xlsx")), [])
                        self.assertEqual(list(out.glob("*.html")), [])
                    finally:
                        file.write_bytes(before)

"""Synthetic full-stack cases for field-scoped quality lineage. No project exports are reused."""

from __future__ import annotations

import io
from pathlib import Path
from unittest import TestCase

from . import compose_practice as p, extracts, mapping_store, materials, workbench
from . import test_quality as qa


def compose(service, project, change=False, *, inputs=None):
    data = dict(actor="实施", project=project, scene=p.ID, version=1, date=p.DAY, confirmed=True)
    scope = extracts.handle(service, data | dict(op="review"))
    binds = []
    for src, b in zip(p.SOURCE, inputs or p.inputs(), strict=True):
        if change:
            b = b.replace(b'20202"', b'32702"').replace(b'258.20"', b'133.20"')
        doc = materials.store(service, project, src[0] + ".csv", len(b), io.BytesIO(b))
        binds.append(dict(key=src[0].casefold(), source=dict(id=doc["id"])))
    task = extracts.submit(
        service, project, data | dict(bindings=binds, digest=scope["digest"]), inline=lambda db, k: None
    )
    result = extracts.handle(service, data | dict(op="detail", id=task["id"]))
    if result["state"] != "ready":
        raise AssertionError(result["step"])
    return result["output"]


def exercise(w):
    plan = qa.config(
        qa.rule(
            "range",
            "principal",
            "0|1900",
            id="CHK-07",
            skipBlank=True,
            message="单户本金超过演练阈值 1,900 元，核对三路借据",
        ),
        qa.rule(
            "blank_when",
            "principal",
            "ccy=CNY&credit_class=小企业!segment=个人",
            id="CHK-08",
            message="专项排除口径下应留空，复核客户分类与例外（合成演练）",
        ),
        keys=["org_id", "customer", "as_of", "ccy"],
    )
    mapping_store.save(w.service, w.project, p.workbook(), 0, "三路借据复测")
    first = w.start(dict(id=compose(w.service, w.project, True)["id"]), plan)
    return w.start(dict(id=compose(w.service, w.project)["id"]), parent=first["id"])


def seed(folder):
    """Used by scripts/smoke-quality-trace.cjs only in its freshly created, disposable sandbox."""
    root = Path(folder)
    if any(root.iterdir()):
        raise ValueError("需要空白演练目录")
    svc = workbench.Workbench(root)
    try:
        w = qa.Quality()
        w.service = svc
        w.project = svc.projects()[0]["id"]
        exercise(w)
    finally:
        svc.workers.shutdown()


class Trace(TestCase):
    setUp = qa.Quality.setUp
    call = qa.Quality.call
    start = qa.Quality.start
    prepare = qa.Quality.prepare
    finish = qa.Quality.finish
    source = qa.Quality.source

    def test_equal_total_and_opposite_moves(self):
        run = exercise(self)
        hit = self.call("rows", id=run["id"], rule="CHK-07")["items"][0]
        proof = self.call("traceRow", id=run["id"], hit=hit["id"])
        self.assertEqual(proof["key"], ["001", "0001", p.DAY, "CNY"])
        self.assertEqual(
            proof["fields"], [dict(field="principal", role="检查字段", changes=["分路贡献变化"])]
        )
        self.assertIn("送测值未变", proof["alerts"][0])
        for side, values in (
            ("previous", ["428.03", "1133.97", "440"]),
            ("current", ["303.03", "1258.97", "440"]),
        ):
            data = proof[side]
            self.assertEqual(data["outcome"], "命中")
            self.assertEqual(data["origin"], "联调输出")
            self.assertEqual(list(data["fields"]), ["principal"])
            cell = data["fields"]["principal"]
            self.assertEqual(cell["output"], "2002.00")
            self.assertEqual([i["subtotal"] for i in cell["parts"]], values)
            self.assertEqual([i["count"] for i in cell["parts"]], [2, 2, 2])

    # Inspect the same cross-system contract with condition changes, stale material and revision boundaries.
    def composed(self, plan=None, inputs=None, parent=""):
        if not parent:
            mapping_store.save(self.service, self.project, p.workbook(), 0, "组合测试")
        output = compose(self.service, self.project, inputs=inputs)
        return self.start(
            dict(id=output["id"]),
            plan or (None if parent else qa.config(qa.rule("blank", "principal"), keys=output["etlKeys"])),
            parent,
        )

    def row(self, run, **kwargs):
        return self.call("rows", id=run["id"], **kwargs)["items"][0]

    def test_export_signed_deltas_and_roles_and_no_unrelated_columns(self):
        run = exercise(self)
        key = run["id"]
        hit = self.row(run, rule="CHK-08")
        proof = self.call("traceRow", id=key, hit=hit["id"])
        self.assertEqual(
            [f["role"] for f in proof["fields"]], ["检查字段", "触发字段", "触发字段", "例外字段"]
        )
        curr = proof["current"]
        self.assertIn("例外码 个人 · 不匹配", curr["assessment"]["segment"])
        self.assertEqual(
            [p.get("movement") for p in curr["fields"]["principal"]["parts"]], ["-125 元", "+125 元", None]
        )
        self.assertEqual(curr["fields"]["segment"]["inputs"][0]["system"], "客户主数据")
        sheets = as_xlsx(self, key, hit, proof)
        self.assertEqual(list(sheets), ["核验范围", "字段取值", "绑定原行", "分路核算", "归档证据"])
        self.assertIn("+125 元", str(sheets["分路核算"]))
        self.assertEqual(len(sheets["字段取值"]), 9)
        self.assertEqual(len(sheets["绑定原行"]), 7)
        self.assertNotIn("loan_count", str(sheets))
        self.assertIn(proof["stamp"], str(sheets["核验范围"]))
        self.assertIn(curr["fileSha"], str(sheets["归档证据"]))

    def test_read_and_export_differ_and_check_selection(self):
        from . import team

        r = self.composed()
        reader = team.Principal("r", "查阅", False, {self.project: "reader"})
        tester = team.Principal("t", "测试", False, {self.project: "tester"})
        args = dict(id=r["id"], hit=self.row(r)["id"])
        proof = self.call("traceRow", reader, **args)
        self.assertEqual(self.call("traceRow", tester, **args), proof)
        with self.assertRaises(team.Denied):
            self.call("traceFile", reader, **args, confirmed=True, stamp=proof["stamp"])
        with self.assertRaises(team.Denied):
            self.call("traceRow", tester, project=self.other, **args)
        with self.assertRaisesRegex(ValueError, "当前项目"):
            self.call("traceRow", project=self.other, **args)
        for override in (
            dict(),
            dict(confirmed=True),
            dict(stamp=proof["stamp"]),
            dict(confirmed=True, stamp="0" * 64),
        ):
            with self.assertRaisesRegex(ValueError, "核实"):
                self.call("traceFile", tester, **args, **override)
        for bad in (
            dict(hit=True),
            dict(hit=0),
            dict(hit=9000),
            dict(line=2),
            dict(condition="A01"),
            dict(material="elsewhere"),
            dict(rule="B01"),
            dict(parent="elsewhere"),
            dict(field="org_id"),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.call("traceRow", **(args | bad))

    def test_retested_exemption_and_held_row_do_not_infer_repair(self):
        op = qa.rule("blank_when", "principal", "credit_class=小企业&ccy=CNY!segment=个人")
        first = self.composed(qa.config(op, keys=["org_id", "customer", "ccy"]))
        samples = p.inputs()
        samples[1] = samples[1].replace("企业".encode(), "个人".encode())
        second = self.composed(inputs=samples, parent=first["id"])
        args = dict(id=second["id"], condition="A01", line=2)
        proof = self.call("traceRow", **args)
        self.assertEqual(proof["previous"]["outcome"], "命中")
        self.assertIn("未检查", proof["current"]["outcome"])
        self.assertIn("符合例外", proof["current"]["outcome"])
        self.assertEqual(proof["fields"][-1]["changes"], ["送测值变化", "绑定原值变化"])
        self.assertIn("未按原条件", "".join(proof["alerts"]))
        self.assertEqual(proof, self.call("traceRow", id=second["id"], hit=self.row(second)["id"]))
        with self.assertRaisesRegex(ValueError, "清单"):
            self.call("traceRow", **(args | dict(line=3)))

    def test_no_keys_and_ambiguous_key_are_not_paired(self):
        for keys in ([], ["customer"]):
            with self.subTest(keys=keys):
                self.project = self.service.new_project("未配键" if not keys else "重复键")["id"]
                plan = qa.config(qa.rule("blank", "principal"), keys=keys)
                first = self.composed(plan)
                second = self.composed(parent=first["id"])
                hit = self.row(second, change="未对齐")
                proof = self.call("traceRow", id=second["id"], hit=hit["id"])
                self.assertFalse(proof["key"])
                self.assertIsNone(proof["previous"])
                self.assertTrue(proof["current"])
                self.assertIn("不跨轮", "".join(proof["alerts"]))

    def test_reuploaded_output_is_not_proof_of_an_etl_run(self):
        r = self.composed()
        cfg = r["config"]
        doc = (self.service.root / self.project / "inputs" / cfg["sha"]).read_bytes()
        same = materials.store(self.service, self.project, cfg["name"], len(doc), io.BytesIO(doc))
        self.assertEqual(same["id"], cfg["source"]["id"])
        other = materials.store(self.service, self.project, "手工送测.csv", len(doc), io.BytesIO(doc))
        self.assertNotEqual(other["id"], cfg["source"]["id"])
        self.assertEqual(other["sha"], cfg["sha"])
        m = self.start(dict(id=other["id"]), parent=r["id"])
        proof = self.call("traceRow", id=m["id"], hit=self.row(m)["id"])
        self.assertTrue(proof["previous"]["origin"])
        self.assertFalse(proof["current"]["origin"])
        self.assertNotIn("inputs", proof["current"]["fields"]["principal"])
        manual = self.start(dict(id=other["id"]), parent=m["id"])
        selection = dict(id=manual["id"], hit=self.row(manual)["id"])
        self.assertNotIn("origin", self.call("inspect", **selection)["current"])
        with self.assertRaisesRegex(ValueError, "没有可核实"):
            self.call("traceRow", **selection)

    def test_stale_qa_etl_output_or_nonfirst_contributor_refuses_export(self):
        r = self.composed()
        args = dict(id=r["id"], hit=self.row(r)["id"])
        proof = self.call("traceRow", **args)
        base = self.service.root / self.project
        side = proof["current"]
        for path in [
            base / "inputs" / side["fileSha"],
            base / "inputs" / side["fields"]["principal"]["parts"][2]["sha"],
            base / "extracts" / (side["run"] + ".sqlite3"),
            base / "quality" / (r["id"] + ".sqlite3"),
        ]:
            with self.subTest(path=path):
                data = path.read_bytes()
                try:
                    path.write_bytes(data + b"x")
                    with self.assertRaisesRegex(ValueError, "校验值|摘要"):
                        self.call("traceFile", **args, confirmed=True, stamp=proof["stamp"])
                finally:
                    path.write_bytes(data)


def as_xlsx(w, key, hit, proof):
    from base64 import b64encode
    from zipfile import ZipFile
    from . import mapping_excel

    out = w.call("traceFile", id=key, hit=hit["id"], stamp=proof["stamp"], confirmed=True)
    with out.stream as stream:
        data = stream.read()
    with ZipFile(io.BytesIO(data)) as book:
        w.assertIsNone(book.testzip())
        for part in book.namelist():
            if part.startswith("xl/worksheets/"):
                w.assertNotIn(b"<f>", book.read(part))
    return {
        s["name"]: s["rows"]
        for s in mapping_excel.read_workbook(out.filename, b64encode(data).decode())["sheets"]
    }


def single_run(o, primary="", alternate="two\nlines", unused="never_used"):
    fields = o.op("plan", scene="S01")["sources"][0]["fields"]
    base = dict(ID_TYPE="A", PHONE=primary, OPEN_DATE="20261129", CAP_FEN="12345", CCY="cny")
    raw = ",".join(fields) + ",备注\n" + ",".join(base.get(k, "01") for k in fields) + ',"禁止\n输出"\n'
    raw += (
        ",".join((base | dict(CUST_ID="02", PHONE="second")).get(k, "02") for k in fields) + ",备注不参与\n"
    )
    a = o.upload(raw)
    b = o.upload('CUST_ID,电话\n01,"' + alternate + '"\n02,' + unused + "\n")
    run = o.start(
        scene="S01",
        digest=o.op("review")["digest"],
        bindings=[
            dict(key="t_cust", source=dict(id=a["id"])),
            dict(key="t_addr", source=dict(id=b["id"]), columns=dict(MOBILE="电话")),
        ],
    )
    return run["output"]


class Single(TestCase):
    call = qa.Quality.call
    start = qa.Quality.start
    prepare = qa.Quality.prepare
    finish = qa.Quality.finish
    source = qa.Quality.source
    xlsx = as_xlsx

    def setUp(self):
        from . import test_extract_trace

        self.o = test_extract_trace.Trace()
        self.addCleanup(self.o.doCleanups)
        self.o.setUp()
        self.service, self.project = self.o.s, self.o.p

    def test_pinned_rule_clause_points_to_fallback_value(self):
        from . import test_rulebooks

        w = test_rulebooks.Workflow()
        w.service = self.service
        w.project = self.project
        doc = single_run(self.o)
        scope = dict(
            source=dict(
                kind="paste", title="合成异常留空检查", text="第一条 客户号必填。\n第二条 联系电话禁填。"
            ),
            target=dict(
                kind="manual",
                name="客户测试表",
                columns=[["cust_id", "客户号", "VARCHAR(12)", "Y"], ["phone", "联系电话", "VARCHAR(32)"]],
            ),
        )
        raw = w.base(scope)
        book = w.op("submit", **w.confirmed(raw))
        options = dict(source=dict(id=doc["id"]), book=w.pin(book), confirmed=True)
        key = self.call("submit", **options, digest=self.call("check", **options)["digest"])["id"]
        self.assertEqual(self.finish(key)["state"], "ready")
        hit = self.call("rows", id=key)["items"][0]
        proof = self.call("traceRow", id=key, hit=hit["id"])
        self.assertEqual(proof["book"]["link"]["line"], 2)
        self.assertIn("联系电话禁填", proof["book"]["link"]["text"])
        self.assertEqual(proof["current"]["fields"]["phone"]["inputs"][1]["column"], "电话")
        self.assertEqual(proof["current"]["fields"]["phone"]["output"], "two\nlines")
        self.assertIn("禁填", proof["current"]["assessment"]["phone"])
        self.assertIn("联系电话禁填", str(self.xlsx(key, hit, proof)["核验范围"]))

    # Multiline output and raw bound values, across a fallback-path change.
    def test_fallback_path_and_scope_on_two_rounds(self):
        doc1 = single_run(self.o, unused="NEVER_VIEW")
        doc2 = single_run(self.o, primary="contract", alternate="not_used", unused="NEVER_VIEW")
        first = self.start(dict(id=doc1["id"]), qa.config(qa.rule("blank", "phone"), keys=doc1["etlKeys"]))
        later = self.start(dict(id=doc2["id"]), parent=first["id"])
        key = later["id"]
        hits = self.call("rows", id=key)["items"]
        self.assertEqual(len(hits), 2)
        proof = self.call("traceRow", id=key, hit=hits[0]["id"])
        a = proof["previous"]["fields"]["phone"]
        b = proof["current"]["fields"]["phone"]
        self.assertEqual(a["output"], "two\nlines")
        self.assertEqual(b["output"], "contract")
        self.assertEqual(a["inputs"][0]["value"], "")
        self.assertEqual(a["inputs"][1]["value"], "two\nlines")
        self.assertTrue(b["inputs"][1]["unused"])
        self.assertIsNone(b["inputs"][1]["value"])
        self.assertEqual(proof["fields"][0]["changes"], ["送测值变化", "绑定原值变化", "替代取值变化"])
        self.assertNotIn("not_used", str(proof))
        proof2 = self.call("traceRow", id=key, hit=hits[1]["id"])
        self.assertEqual([proof2[s]["line"] for s in ("previous", "current")], [4, 3])
        self.assertEqual(
            [proof2[s]["fields"]["phone"]["inputs"][0]["line"] for s in ("previous", "current")], [4, 4]
        )
        self.assertFalse(proof2["fields"][0]["changes"])
        self.assertNotIn("NEVER_VIEW", str(proof2))
        sheets = self.xlsx(key, hits[1], proof2)
        self.assertIn("未使用", str(sheets))
        self.assertNotIn("NEVER_VIEW", str(sheets))
        self.assertNotIn("备注", str(sheets))

    def test_merge_nonfirst_route_resolves_using_stable_ledger_line(self):
        merged = self.o.publish(self.o.lab())
        doc = merged["output"]
        run = self.start(dict(id=doc["id"]), qa.config(qa.rule("blank", "balance"), keys=doc["etlKeys"]))
        hit = self.call("rows", id=run["id"], q="000008")["items"][0]
        proof = self.call("traceRow", id=run["id"], hit=hit["id"])
        side = proof["current"]
        self.assertEqual(side["origin"], "合并送测")
        self.assertEqual(side["merge"]["id"], merged["id"])
        self.assertEqual(side["merge"]["review"], merged["review"])
        self.assertEqual((side["scene"], side["pos"], side["seq"]), ("LOAN_B", 8, 2))
        val = side["fields"]["balance"]
        self.assertEqual([val["rule"], val["row"], val["output"]], ["分转元", 12, "8126.36"])
        self.assertEqual(
            [val["inputs"][0][k] for k in ("column", "line", "value")], ["balance_fen", 9, "812636"]
        )
        self.assertTrue(val["inputs"][0]["system"])
        self.assertIn(merged["sha"], str(self.xlsx(run["id"], hit, proof)["归档证据"]))

    def test_no_caller_can_select_nonmatching_output(self):
        from . import extract_trace

        doc = single_run(self.o)
        with self.assertRaisesRegex(ValueError, "表头、原始行或摘要"):
            extract_trace.trace(
                self.service,
                self.project,
                dict(material=doc["id"], line=2),
                inspection=dict(fields={"phone"}, headers=["phone"], sha=doc["sha"], values={"phone": "x"}),
            )

    def test_formula_looking_values_are_text(self):
        doc = single_run(self.o, primary="=1+2")
        run = self.start(dict(id=doc["id"]), qa.config(qa.rule("blank", "phone"), keys=doc["etlKeys"]))
        hit = self.call("rows", id=run["id"])["items"][0]
        proof = self.call("traceRow", id=run["id"], hit=hit["id"])
        self.assertIn('"=1+2"', str(self.xlsx(run["id"], hit, proof)["绑定原行"]))


class Arithmetic(TestCase):
    def test_subcent_precision_and_missing_are_distinct_from_zero(self):
        from .quality_trace import differences

        def point(n, amount, state="已核算"):
            return dict(count=n, subtotal=amount, status=state, targetUnit="元")

        prior = [point(1, "999999999999999999999999999998.0000000000000001"), point(0, None, "未命中留空")]
        curr = [point(1, "999999999999999999999999999998.0000000000000002"), point(3, "0")]
        differences(prior, curr)
        self.assertEqual(curr[0]["movement"], "+0.0000000000000001 元")
        self.assertEqual(curr[1]["movement"], "+3 笔 · 未命中留空 → 已核算")

    def test_long_cell_changes_compared_before_clipping(self):
        from .quality_trace import changed_fields, trim

        a, b = [
            dict(
                output="x" * 650 + v, inputs=[dict(value="x" * 650 + v)], applied="", parts=[], signature="v"
            )
            for v in ["A", "B"]
        ]
        self.assertEqual(changed_fields(a, b), ["送测值变化", "绑定原值变化"])
        trim(dict(a=a, b=b))
        self.assertEqual(a["output"], b["output"])
        self.assertEqual(a["length"], 651)
        self.assertTrue(b["inputs"][0]["clipped"])

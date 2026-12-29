"""Exercise the full series against real immutable CSV and generated Excel snapshots."""

from __future__ import annotations

import base64
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase
from xml.etree import ElementTree as ET
import zipfile

from . import (
    access,
    batches,
    deltas,
    delta_math,
    delta_review,
    mapping_excel,
    materials,
    operations,
    team,
    test_batches,
    test_close_support,
)

pair = test_batches.pair


class Bridge(TestCase):
    def row(self, lv, rv, delta, reason="金额差异", ref="a", currency="CNY", tags=None):
        return dict(
            ref=ref, lv=lv, rv=rv, delta=delta, reason=reason, tags=tags or [], flag=1, currency=currency
        )

    def test_multi_cause_signed_terms_and_exact_long_values(self):
        row = self.row("90071992547409931234567.0000000001", "90071992547409931234560", "7.0000000001")
        x = delta_math.compare(
            [row],
            {
                "a": dict(
                    base="90071992547409931234567.0000000001",
                    ledger="5",
                    scope="-2",
                    before="90071992547409931234558",
                )
            },
        )
        d = x["items"][0]
        self.assertEqual(
            [d[k] for k in ("expected", "current", "past", "manual", "residual")],
            ["90071992547409931234570.0000000001", "-3", "12.0000000001", "-2", "0"],
        )
        self.assertTrue(d["balanced"])
        self.assertEqual(x["totals"]["gross"], "7.0000000001")

    def test_net_zero_is_not_no_difference_and_currency_groups_do_not_mix(self):
        left = self.row("10", "5", "5")
        right = self.row("5", "10", "-5", ref="b")
        x = delta_math.compare([left, right], {})
        self.assertEqual(x["totals"]["gross"], "10")
        self.assertEqual(x["totals"]["net"], "0")
        self.assertIsNone(x["totals"]["manual"])
        right["currency"] = "USD"
        y = delta_math.compare([left, right], {})
        self.assertIsNone(y["totals"]["gross"])
        self.assertEqual([v["totals"]["net"] for v in y["groups"]], ["5", "-5"])

    def test_absent_unverifiable_and_invalid_amounts(self):
        x = delta_math.compare([self.row(None, "10", None, "本次缺失")], {"a": dict(base="0", ledger="10")})
        self.assertFalse(x["items"][0]["comparable"])
        self.assertIsNone(x["items"][0]["current"])
        self.assertEqual(x["items"][0]["past"], "0")
        self.assertIsNone(x["totals"]["net"])
        for bad in ["=1", "6e4", "1,2", "1.00000000001", "９", [], False]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                delta_math.compare([self.row("20", "10", "10")], {"a": {"base": bad}})
        for case, answer in [
            (self.row("10", "10", None, "维度差异", tags=["币种不同，未计算金额差"]), dict(base="2")),
            (self.row("10", None, None, "基准缺失"), dict(before="1")),
            (self.row(None, "10", None, "主键重复"), dict(base="0")),
            (self.row("10", "5", "5"), dict(ledger="2")),
            (self.row("10", "5", "6"), {}),
        ]:
            with self.subTest(case=case), self.assertRaises(ValueError):
                delta_math.compare([case], {"a": answer})


class Workflow(TestCase):
    call = test_batches.BatchTests.call
    start = test_batches.BatchTests.start
    source = test_batches.BatchTests.source
    upload = test_batches.BatchTests.upload
    config = test_batches.BatchTests.config
    done = test_batches.BatchTests.done
    again = test_batches.BatchTests.again
    confirm = test_batches.BatchTests.confirm
    items = test_batches.BatchTests.items

    def setUp(self):
        test_batches.BatchTests.setUp(self)
        self.maker = team.Principal("m", "处理人甲", False, {self.p: "tester"})
        self.reviewer = team.Principal("r", "复核人乙", False, {self.p: "reviewer"})
        self.guest = team.Principal("g", "访客", False, {self.p: "reader"})

    def op(self, op, person=None, **kw):
        body = dict(project=self.p, actor="测试人", op=op) | kw
        access.guard(self.s, person, "/api/deltas", body)
        return deltas.handle(self.s, body, person)

    def scope(self, run, view="results", rows=None):
        rows = self.items(run, view=view, filter="diff") if rows is None else rows
        return dict(run=run["id"], view=view, keys=[r["k"] for r in rows])

    def work(self, scope=None):
        if scope is None:
            self.run1 = self.start(self.config("k,98\nl,107\nm,50", "k,100\nl,105\nm,55"))
            scope = self.scope(self.run1)
        x = self.op("analyze", **scope)
        form = x["proof"]["form"]
        form.update(
            owner="数据实施",
            due="2026-12-31",
            finding="金额取数错误",
            action="修复 ETL",
            retest="相同业务键逐条复测",
            causes=["系统加工逻辑"],
            references=[dict(kind=k, reference=k + "凭据") for k in ("独立复算", "加工依据")],
            answers={
                r["ref"]: dict(base=r["rv"], receipt="对账单")
                for r in x["facts"]["items"]
                if r["delta"] is not None
            },
        )
        return scope | dict(stamp=x["facts"]["stamp"], form=form)

    def req(self, r):
        return dict(id=r["id"], version=r["current"], digest=r["digest"])

    def send(self, body, person=None):
        reply = self.op("preview", **body)
        return self.op("submit", person, **body, proof=reply["digest"], confirmed=True)

    def sign(self, op, row, person=None, **kw):
        return self.op(op, person, **self.req(row), note="已核对事实和原始凭据", confirmed=True, **kw)

    def check_documents(self, r):
        for op in ("word", "excel"):
            f = self.op(op, id=r["id"])
            with f.stream as data, zipfile.ZipFile(data) as z:
                self.assertIsNone(z.testzip())
                for filename in z.namelist():
                    if filename.endswith(".xml"):
                        ET.fromstring(z.read(filename))
                if op == "word":
                    doc = z.read("word/document.xml").decode()
                    self.assertIn("调查与整改", doc)
                    self.assertIn(r["digest"], doc)
                else:
                    self.assertIn("逐笔依据", z.read("xl/workbook.xml").decode())

    def test_team_holds_ticket_and_batch_until_current_retest_verified(self):
        body = self.work()
        r = self.send(body, self.maker)
        key = r["id"]
        self.assertEqual(r["state"], "待复核")
        self.assertEqual(self.op("index")["active"], 1)
        t = self.run1["links"][0]["ticket"]
        test_close_support.enable_team(self.s)
        with self.assertRaisesRegex(ValueError, "差异调查"):
            operations.record(
                self.s, t | dict(project=self.p, status="已关闭", note="提前销项", actor="复核人乙")
            )
        self.assertEqual(self.op("list", ticket=t["id"])["total"], 1)
        author = team.Principal("m", "另一显示名", False, {self.p: "owner"})
        with self.assertRaises(team.Denied):
            self.sign("approve", r, author)
        for who in self.maker, self.guest:
            with self.assertRaises(team.Denied):
                self.sign("approve", r, who)
        r = self.sign("approve", r, self.reviewer)
        with self.assertRaisesRegex(ValueError, "复测"):
            self.sign("verify", r, self.reviewer)
        run2 = self.again(self.run1, "k,100\nl,105\nm,55")
        self.assertTrue(any(x["label"] == "差异调查" and x["status"] == "block" for x in run2["checks"]))
        with self.assertRaisesRegex(ValueError, "差异调查"):
            self.confirm(run2, "close")
        with self.assertRaisesRegex(ValueError, "差异调查"):
            self.confirm(run2)
        result = self.op("detail", id=key)
        self.assertEqual(result["later"]["counts"], {"未再检出": 3})
        self.assertFalse(self.op("detail", id=key, person=self.maker)["independent"])
        with self.assertRaisesRegex(ValueError, "已更新"):
            self.sign("verify", r, self.reviewer, retest=run2["id"], sha="wrong")
        r = self.sign("verify", r, self.reviewer, retest=run2["id"], sha=result["later"]["sha"])
        self.assertEqual((r["state"], self.op("index")["active"]), ("已验证", 0))
        self.assertEqual(self.op("detail", id=key, revision=1)["history"][-1]["state"], "待复核")
        self.assertEqual(self.op("detail", id=key)["tickets"][0]["status"], "待复测")
        self.assertEqual(self.confirm(run2, "close")["links"][0]["ticket"]["status"], "已关闭")
        self.check_documents(r)
        with self.assertRaises(ValueError):
            self.sign("verify", r)

    def test_review_requires_authorization_evidence_and_no_erasure_of_flags(self):
        body = self.work()
        f = body["form"]
        f.update(
            risk="审批待核实",
            riskNote="存在考核压力线索，需要查阅原始邮件",
            causes=["人工调整"],
            adjustment="核实历史报送前留痕",
        )
        f["references"] += [dict(kind=k, reference="说明") for k in ("调整记录", "历史报送")]
        r = self.send(body, self.maker)
        self.assertEqual(r["state"], "待专项核查")
        with self.assertRaisesRegex(ValueError, "专项"):
            self.sign("approve", r, self.reviewer)
        r = self.sign("reject", r, self.reviewer)
        f.update(risk="未涉及", riskNote="", causes=["系统加工逻辑"], adjustment="")
        proof = self.op(
            "preview", **(body | self.req(r) | dict(form=f | dict(causes=["统计口径差异"], route="核实例外")))
        )
        self.assertTrue(any("不能按例外" in x for x in proof["missing"]))
        r = self.send(body | self.req(r), self.maker)
        self.assertEqual(r["state"], "待专项核查")
        with self.assertRaises(team.Denied):
            self.sign("void", r, self.maker, receipt="擅自撤销")
        with self.assertRaisesRegex(ValueError, "专项"):
            self.sign("approve", r, self.reviewer)
        r = self.sign("approve", r, self.reviewer, receipt="合规复核-2026-01")
        self.assertEqual(r["state"], "待验证")
        self.assertEqual(self.op("detail", id=r["id"], revision=1)["proof"]["form"]["risk"], "审批待核实")

    def test_manual_adjustment_cannot_explain_unverified_rows_by_one_before_value(self):
        b = self.work()
        f = b["form"]
        f.update(risk="审批可核对", causes=["人工调整"], adjustment="审批登记01", approval="授权A01")
        f["references"] += [dict(kind=k, reference="索引01") for k in ("调整记录", "历史报送", "审批凭证")]
        next(iter(f["answers"].values()))["before"] = "1"
        with self.assertRaisesRegex(ValueError, "逐笔提供调前"):
            self.send(b)
        f["riskNote"] = "另外两项已移交业务部补齐，核对后再验证"
        self.assertEqual(self.send(b)["state"], "待复核")

    # Corrections are receipts. They never modify the historical amount or force equality.
    def test_approved_history_error_needs_receipt_and_preserves_original(self):
        b = self.work()
        f = b["form"]
        f.update(causes=["历史报送差错"], route="历史更正回执")
        f["references"].append(dict(kind="历史报送", reference="回执01"))
        f["answers"][next(iter(f["answers"]))]["base"] = "50"
        with self.assertRaisesRegex(ValueError, "本次也偏离"):
            self.send(b)
        rows = self.op("analyze", **self.scope(self.run1))["facts"]["items"]
        for x in rows:
            f["answers"][x["ref"]]["base"] = x["lv"]
        r = self.sign("approve", self.send(b))
        with self.assertRaisesRegex(ValueError, "更正"):
            self.sign("verify", r)
        r = self.sign("verify", r, receipt="正式更正回执-01")
        self.assertEqual(self.op("detail", id=r["id"])["verification"]["route"], "历史更正回执")
        self.assertEqual(self.items(self.run1)[0]["delta"], "-5")
        self.assertEqual(self.op("detail", id=r["id"])["tickets"][0]["status"], "待处理")
        with self.assertRaisesRegex(ValueError, "原始任务证据"):
            operations.record(
                self.s, self.run1["links"][0]["ticket"] | dict(project=self.p, evidence="改原始值")
            )

    def test_missing_ledger_design_and_remaining_or_removed_row(self):
        run = self.start(self.config("A,5\nB,8", "B,8\nC,3"))
        b = self.work(self.scope(run))
        f = b["form"]
        f.update(causes=["手工台账缺口"])
        with self.assertRaisesRegex(ValueError, "台账"):
            self.send(b)
        f.update(control="按机构和合同号查重，存量回灌后停止补录")
        f["references"] += [dict(kind="手工台账", reference="台账单号 65")]
        r = self.sign("approve", self.send(b))
        self.again(run, "B,8\nC,3")
        k = self.op("detail", id=r["id"])
        self.assertEqual(k["later"]["counts"], {"移除待核实": 1, "未再检出": 1})
        self.assertFalse(k["later"]["clear"])
        with self.assertRaisesRegex(ValueError, "移除"):
            self.sign("verify", r)

    def test_scope_isolation_conflict_and_tampering(self):
        b = self.work()
        r = self.op("save", self.maker, **b)
        with self.assertRaises(ValueError):
            self.op("detail", id=r["id"], project=self.q)
        with self.assertRaises(team.Denied):
            self.op("detail", self.maker, id=r["id"], project=self.q)
        with self.assertRaisesRegex(ValueError, "已有调查"):
            self.op("save", **b)
        with self.assertRaisesRegex(ValueError, "重复"):
            self.op("analyze", run=b["run"], keys=b["keys"][:1] * 2)
        with self.assertRaisesRegex(ValueError, "版本"):
            self.op("save", **b, id=r["id"], version=False)
        with self.assertRaisesRegex(ValueError, "原调查"):
            sub = self.work(self.scope(self.run1, rows=self.items(self.run1)[:1]))
            self.op("save", **sub, **self.req(r))
        with self.assertRaises(team.Denied):
            self.op("save", self.reviewer, **b, **self.req(r))
        with self.assertRaises(team.Denied):
            self.op("word", self.guest, id=r["id"])
        with self.assertRaises(ValueError):
            self.op("detail", id=r["id"], revision=True)
        self.assertEqual(len(self.op("assigned", **b)["items"]), 3)
        path = batches.result(self.s, self.p, self.run1["id"])
        with path.open("ab") as out:
            out.write(b"broken")
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.op("save", **b, **self.req(r))

    def test_review_proof_and_referenced_material(self):
        b = self.work()
        extra = self.upload("id,amt\nl,105\n", "核实底稿.csv")
        item = b["form"]["references"][0]
        item["material"] = self.run1["docs"]["left"]["id"]
        with self.assertRaisesRegex(ValueError, "原比对文件"):
            self.send(b)
        item["material"] = self.upload("a,b\n1,2", project=self.q)["id"]
        with self.assertRaisesRegex(ValueError, "材料"):
            self.op("preview", **b)
        item["material"] = extra["id"]
        self.assertNotIn("missing", self.op("analyze", **b))
        summary = self.op("preview", **b)
        b["form"]["owner"] = "新经办"
        with self.assertRaisesRegex(ValueError, "重新查看"):
            self.op("submit", **b, proof=summary["digest"], confirmed=True)
        r = self.send(b)
        with self.assertRaisesRegex(ValueError, "已用于"):
            materials.drop(self.s, self.p, extra["id"])
        path = materials._path(self.s, self.p, extra)
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "材料|核对|校验"):
            self.sign("approve", r)
        self.assertEqual(self.sign("reject", r)["state"], "已退回")

    def test_total_rollup_and_attribute_changes_from_real_files(self):
        params = dict(groups=[pair("org")], fields=[pair("tag")])
        a, b = "k,5,012,X\nl,20,012,Y", "k,5,012,Z\nl,21,012,Y"
        header = "key,amt,org,tag"
        run = self.start(self.config(a, b, header, **params))
        summary = self.op("analyze", **self.scope(run, "rollups"))["facts"]
        self.assertEqual(
            (summary["run"]["grain"], summary["items"][0]["delta"], summary["links"][0]["reason"]),
            ("汇总", "-1", "汇总不平"),
        )
        found = self.op("analyze", **self.scope(run))["facts"]
        attr = next(x for x in found["items"] if x["reason"] == "属性差异")
        self.assertEqual(attr["changes"][0]["right"], "Z")
        cfg = self.config(a, b, header, mode="total", groups=[pair("org")], keys=[])
        total = self.start(cfg)
        s = self.op("analyze", **self.scope(total))["facts"]
        self.assertEqual((s["run"]["grain"], s["items"][0]["lc"], s["items"][0]["delta"]), ("指标", 2, "-1"))
        self.assertNotEqual(s["stamp"], summary["stamp"])

    def test_round_trip_excel_matches_by_anchor_and_rejects_stale_edits(self):
        b = self.work()
        body = b | dict(answers=b["form"]["answers"])

        def encoded(raw):
            return base64.b64encode(raw).decode()

        with self.op("template", **body).stream as file:
            data = encoded(file.read())
        sheets = mapping_excel.read_workbook("核查.xlsx", data)["sheets"]
        self.assertEqual(self.op("import", **body, data=data)["changed"], [])

        def emit():
            return encoded(mapping_excel.write_workbook(sheets))

        tab = sheets[0]["rows"]
        first = tab[1]
        first[7] = "98.03"
        first[9] = "-0.03"
        first[11] = ""
        first[12] = "已对照外部凭证"
        tab[1:] = reversed(tab[1:])
        incoming = self.op("import", **body, data=emit())
        changes = incoming["changed"]
        self.assertEqual(len(changes), 3)
        self.assertEqual(incoming["answers"][first[0]]["receipt"], "对账单")
        first[11] = "【清空】"
        self.assertEqual(self.op("import", **body, data=emit())["answers"][first[0]]["receipt"], "")
        original = first[4]
        first[4] = "0"
        with self.assertRaisesRegex(ValueError, "原始记录"):
            self.op("import", **body, data=emit())
        first[4] = original
        tab.append(first)
        with self.assertRaisesRegex(ValueError, "重复"):
            self.op("import", **body, data=emit())
        tab.pop()
        tab.pop()
        with self.assertRaisesRegex(ValueError, "遗漏"):
            self.op("import", **body, data=emit())
        current = deepcopy(body["answers"])
        current[first[0]]["receipt"] = "更新凭证"
        with self.assertRaisesRegex(ValueError, "变动"):
            self.op("import", **(body | dict(answers=current)), data=data)

    def test_concurrent_submit_no_duplicate_and_exceptions_cannot_override_repair(self):
        b = self.work()
        b["form"]["route"] = "核实例外"
        b["form"]["references"] += [dict(kind="审批凭证", reference="复核意见")]
        with self.assertRaisesRegex(ValueError, "不能按例外"):
            self.send(b)
        b["form"]["route"] = "同批复测"

        def save(_):
            try:
                return self.op("save", **b)["id"]
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            items = list(pool.map(save, [0, 1]))
        self.assertEqual(sum(bool(x) for x in items), 1)
        self.assertEqual(self.op("list")["total"], 1)
        self.assertIn("手工台账缺口", delta_review.CAUSES)

    # A new corrected baseline cannot overwrite history or manufacture a green reconciliation by copying.
    def test_two_wrong_versions_require_comparable_new_inputs_and_external_recalculation(self):
        run = self.start(self.config("k,107", "k,110"))
        b = self.work(self.scope(run))
        f = b["form"]
        answer = next(iter(f["answers"].values()))
        answer["base"] = "100"
        f.update(causes=["系统加工逻辑", "历史报送差错"], route="更正基准复测")
        f["references"].append(dict(kind="历史报送", reference="历史归档"))
        row = self.sign("approve", self.send(b))
        self.again(run, "k,110")
        # An artificial equality against the old baseline is detectable even when the application reports no difference.
        later = self.op("detail", id=row["id"])["later"]
        self.assertEqual(later["counts"], {"仍偏离复算": 1})
        wrong = self.start(self.config("k,99", "k,99.00"))
        copy = self.start(self.config("k,100", "k,100"))
        off_date = self.start(self.config("k,100", "k,100.00", date="2026-12-01"))
        looser = self.start(self.config("k,100", "k,100.00", tolerance="0.20"))
        reuse = self.start(self.config("k,110.0", "k,110"))
        good = self.start(self.config("k,100", "k,100.00"))
        choices = self.op("detail", id=row["id"])["corrections"]
        self.assertEqual({v["id"] for v in choices}, {wrong["id"], good["id"]})
        for run2 in [copy, off_date, looser, reuse]:
            with self.assertRaisesRegex(ValueError, "新.*基准文件"):
                self.op("corrected", id=row["id"], retest=run2["id"])
        stale = self.op("corrected", id=row["id"], retest=wrong["id"])
        self.assertEqual(stale["counts"], {"仍偏离复算": 1})
        with self.assertRaisesRegex(ValueError, "复算"):
            self.sign("verify", row, retest=wrong["id"], sha=wrong["sha"], receipt="更正回执-02")
        clear = self.op("corrected", id=row["id"], retest=good["id"])
        self.assertTrue(clear["clear"])
        with self.assertRaisesRegex(ValueError, "凭证"):
            self.sign("verify", row, retest=good["id"], sha=good["sha"])
        verified = self.sign("verify", row, retest=good["id"], sha=good["sha"], receipt="更正回执-02")
        self.assertEqual(verified["state"], "已验证")
        view = self.op("detail", id=row["id"])
        self.assertEqual(view["verification"]["later"]["id"], good["id"])
        self.assertEqual(view["facts"]["items"][0]["rv"], "110")
        self.check_documents(verified)

    def test_approval_and_verify_detect_unrelated_or_mutated_evidence(self):
        b = self.work()
        v = self.send(b)
        with self.assertRaisesRegex(ValueError, "已更新"):
            self.op("approve", id=v["id"], digest="fake", version=v["current"], note="a", confirmed=True)
        reply = self.sign("withdraw", v)
        self.assertEqual(self.op("list")["active"], 1)
        with self.assertRaisesRegex(ValueError, "凭据"):
            self.sign("void", reply)
        closed = self.sign("void", reply, receipt="错误选择批准单 001")
        self.assertEqual(closed["state"], "已作废")
        self.assertEqual(self.op("assigned", **b)["items"], {})
        self.assertEqual(self.send(b)["state"], "待复核")

    # Only local, independently verified precedents are eligible for project reuse.
    def test_advisor_is_limited_to_fixed_phrases_and_project_verified_precedents(self):
        from unittest.mock import patch

        first = self.work()
        row = self.sign("approve", self.send(first))
        self.again(self.run1, "k,100\nl,105\nm,55")
        second = self.start(self.config("private-001,43221", "private-001,10001"))
        data = self.work(self.scope(second))
        self.assertFalse(self.op("advise", **data)["prior"])
        latest = self.op("detail", id=row["id"])["later"]
        self.sign("verify", row, retest=latest["id"], sha=latest["sha"])
        with (
            patch("server.local_model._generate", return_value=dict(first="历史报送差错")) as gen,
            patch("server.local_model.status", return_value=dict(model="受限排序")),
        ):
            reply = self.op("advise", **data, model=True)
            gen.assert_called_once()
            self.assertEqual(reply["prior"][0]["id"], row["id"])
            self.assertEqual(reply["tips"][0]["name"], "历史报送差错")
            for v in (
                "private-001",
                "43221",
                "10001",
                "系统代号",
                first["form"]["owner"],
                first["form"]["action"],
                self.p,
            ):
                self.assertNotIn(v, str(gen.call_args))
            gen.return_value = {"first": "虚构责任人"}
            self.assertEqual(self.op("advise", **data, model=True)["mode"], "规则研判")

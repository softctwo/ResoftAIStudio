"""Real snapshots and OOXML, temporary project database and project-scoped review roles."""

from __future__ import annotations

import base64
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from . import (
    access,
    blueprint,
    ledger_design as design,
    ledgers,
    materials,
    mapping_excel,
    mapping_store,
    requirements,
    team,
    test_deltas,
)


def row(*values, receipt="业务凭证 01", note="", stop=""):
    return dict(id=uuid4().hex, values=list(values), receipt=receipt, note=note, stop=stop)


def encode(tabs):
    return base64.b64encode(mapping_excel.write_workbook(tabs)).decode()


class Ledger(TestCase):
    # Share the reconciliation fixture, without inheriting its tests.
    setUp = test_deltas.Workflow.setUp
    upload = test_deltas.Workflow.upload
    source = test_deltas.Workflow.source
    call = test_deltas.Workflow.call
    start = test_deltas.Workflow.start
    done = test_deltas.Workflow.done
    config = test_deltas.Workflow.config
    items = test_deltas.Workflow.items
    scope = test_deltas.Workflow.scope
    work = test_deltas.Workflow.work
    send = test_deltas.Workflow.send
    req = test_deltas.Workflow.req
    sign = test_deltas.Workflow.sign
    op = test_deltas.Workflow.op

    def issue(self, op, who=None, **params):
        body = dict(op=op, actor="经办", project=self.p) | params
        access.guard(self.s, who, "/api/ledgers", body)
        return ledgers.handle(self.s, body, who)

    def basic(self, content="001,10.00\n002,20", header="key,amt"):
        source = self.source(content, header=header) if content else None
        form = self.issue("plan", source=source)["form"]
        form.update(
            name="未接入合同",
            code="TB_LOAN",
            date="2026-11-30",
            expires="2099-01-01",
            owner="运营管理",
            scope="分行承兑业务",
            purpose="新机构在途业务未入账",
            exit="系统正式覆盖后按业务键核清",
        )
        form["columns"][0]["key"] = True
        return dict(
            form=form,
            rows=[row("001", "10"), row("003", "9007199254740993.01")]
            if content
            else [row("007", form["date"], "4.1")],
        )

    def post(self, body, who=None):
        p = self.issue("preview", who, **body)
        return self.issue("submit", who, **body, token=p["proof"]["token"], confirmed=True, note="经办核实")

    def approve(self, r, who=None, op="approve", **kw):
        return self.issue(
            op,
            who,
            **self.req(r),
            **(dict(confirmed=True, note="已核实系统边界和单据", receipt="复核记录01") | kw),
        )

    def detail(self, r, **kw):
        return self.issue("detail", id=r["id"], **kw)

    def output(self, r):
        with self.s.db() as db:
            doc = materials.get(db, self.p, r["material"])
        with materials.table(self.s, self.p, doc, {}) as (h, rows):
            return h, [v for _, v in rows]

    def test_merge_once_read_only_and_refuse_dual_control_bypass(self):
        b = self.basic()
        preview = self.issue("preview", **b)["proof"]
        self.assertEqual(preview["counts"], {"待补录": 1, "已入账一致": 1})
        self.assertEqual(preview["output"], 3)
        r = self.issue("save", self.maker, **b)
        with self.assertRaisesRegex(ValueError, "保留"):
            materials.drop(self.s, self.p, b["form"]["source"]["id"])
        with self.assertRaises(team.Denied):
            self.issue("save", self.guest, **self.req(r), **b)
        r = self.post(b | self.req(r), self.maker)
        boss = team.Principal(self.maker.id, "经办兼管理", True, {})
        with self.assertRaises(team.Denied):
            self.approve(r, boss)
        with self.assertRaisesRegex(ValueError, "凭据"):
            self.approve(r, self.reviewer, receipt="")
        r = self.approve(r, self.reviewer)
        self.assertEqual((r["state"], r["current"], r["valid"]), ("已发布", 3, True))
        self.assertEqual(
            self.output(r),
            (["key", "amt"], [["001", "10.00"], ["002", "20"], ["003", "9007199254740993.01"]]),
        )
        self.assertEqual(self.detail(r, revision=1)["event"]["state"], "草稿")
        with self.assertRaises(ValueError):
            materials.drop(self.s, self.p, r["material"])
        with self.assertRaisesRegex(ValueError, "重新当作系统"):
            self.issue("plan", source={"id": r["material"]})
        with self.assertRaisesRegex(ValueError, "已存在"):
            self.post(b)
        self.assertEqual(self.issue("index", state="可用")["total"], 1)

    def test_composite_exact_codes_and_clashes(self):
        b = self.basic("001,CNY,100.00\n001,USD,200", "key,币种,余额")
        cols = b["form"]["columns"]
        cols[1].update(kind="枚举", options=["CNY", "USD"], key=True)
        b["rows"] = [
            row("001", "CNY", "100"),
            row("001", "USD", "202"),
            row("1", "CNY", "100"),
            row("9", "X", "5"),
            row("003", "USD", "3"),
            row("003", "USD", "4"),
            row("004", "USD", "1.1", receipt=""),
        ]
        p = self.issue("preview", **b)["proof"]
        self.assertEqual(
            p["counts"], {"已入账一致": 1, "入账冲突": 1, "待补录": 1, "填写有误": 2, "台账重复": 2}
        )
        self.assertEqual(p["items"][1]["differences"], [dict(field="余额", system="200", value="202")])
        self.assertEqual(p["items"][1]["system"], [3])
        with self.assertRaisesRegex(ValueError, "冲突"):
            self.post(b)

    def test_system_duplicate_missing_or_wrong_period_blocks_entire_merge(self):
        b = self.basic("A,2026-11-30,1\nA,2026-11-30,2\nX,2026-12-01,2\n,2026-11-30,1", "key,数据日期,amt")
        b["rows"] = [row("A", "2026-11-30", "1"), row("D", "2026-11-30", "3")]
        p = self.issue("preview", **b)["proof"]
        self.assertEqual((p["stats"]["duplicates"], p["stats"]["invalid"]), (1, 2))
        self.assertEqual(p["counts"], {"系统重复": 1, "待补录": 1})
        with self.assertRaisesRegex(ValueError, "跨期"):
            self.post(b)

    def test_standalone_cannot_fake_reconciled_material(self):
        b = self.basic(None)
        for x in ("12e3", "1,000", "=1+1", "2.001", "-.", "1 ", "1.", "+000.012"):
            b["rows"][0]["values"][2] = x
            self.assertEqual(self.issue("preview", **b)["proof"]["blocked"], 1)
        b["rows"][0]["values"][2] = "-25.00"
        one = self.approve(self.post(b))
        self.assertFalse(one["merged"])
        self.assertIn("独立台账", self.detail(one)["material"]["name"])
        self.assertEqual(self.output(one)[1], [["007", "2026-11-30", "-25.00"]])
        col = design.columns(b["form"]["columns"])[-1]
        self.assertEqual(design.cell("100", col, ""), design.cell("100.00", col, ""))
        self.assertEqual(design.cell("0.00", col, ""), design.cell("-0", col, ""))

    def test_link_missing_key_to_retest_and_verify_inquiry(self):
        origin = self.start(self.config("001,1\n002,3", "001,1\n002,3\n003,4"))
        query = self.work(self.scope(origin))
        query["form"].update(causes=["手工台账缺口"], control="以合同号匹配，入账后退出")
        query["form"]["references"].append(dict(kind="手工台账", reference="补录回执"))
        inquiry = self.send(query, self.maker)
        b = self.issue("plan", inquiry={"id": inquiry["id"]})
        self.assertEqual([x["values"] for x in b["rows"]], [["003", ""]])
        f = b["form"]
        f.update(code="MISSING", expires="2099-01-01", scope="境内承兑")
        b["rows"][0]["values"][1] = "4"
        b["rows"][0]["receipt"] = "台账单据第三行"
        invalid = deepcopy(b)
        invalid["form"]["columns"][1]["unit"] = "万元"
        with self.assertRaisesRegex(ValueError, "单位"):
            self.issue("preview", **invalid)
        invalid["form"]["source"] = origin["config"]["right"]
        with self.assertRaisesRegex(ValueError, "历史基准"):
            self.issue("preview", **invalid)
        pending = self.post(b, self.maker)
        with self.assertRaisesRegex(ValueError, "关联调查"):
            self.approve(pending, self.reviewer)
        inquiry = self.sign("approve", inquiry, self.reviewer)
        issued = self.approve(pending, self.reviewer)
        linked = self.issue("launch", id=issued["id"], revision=issued["live"])
        self.assertEqual(linked["parent"], origin["id"])
        rejected = self.sign("reject", inquiry, self.reviewer)
        self.assertFalse(self.detail(issued)["record"]["valid"])
        with self.assertRaisesRegex(ValueError, "复核"):
            self.issue("launch", id=issued["id"], revision=issued["live"])
        inquiry = self.sign("approve", self.send(query | self.req(rejected), self.maker), self.reviewer)
        self.assertTrue(self.detail(issued)["record"]["valid"])
        corrected = self.done(self.call("submit", parent=origin["id"], left={"id": issued["material"]}))
        self.assertEqual(corrected["summary"]["diff"], 0)
        self.assertEqual(
            self.sign("verify", inquiry, self.reviewer, retest=corrected["id"], sha=corrected["sha"])[
                "state"
            ],
            "已验证",
        )

    def test_excel_reorder_full_roundtrip_and_stale_guards(self):
        b = self.basic()

        def parse(file):
            with file.stream as data:
                return mapping_excel.read_workbook("回收.xlsx", base64.b64encode(data.read()).decode())[
                    "sheets"
                ]

        x = parse(self.issue("template", **b))
        self.assertEqual(self.issue("import", data=encode(x), **b)["changes"]["items"], [])
        sheet = x[0]["rows"]
        sheet[1], sheet[2] = sheet[2], sheet[1]
        sheet[1][3] = "4.00"
        sheet[2][4] = "【清空】"
        sheet.append(["", "", "005", "0.80", "票据-005", "备注", ""])
        received = self.issue("import", data=encode(x), **b)
        self.assertEqual(received["changes"]["counts"], {"变更": 2, "新增": 1})
        self.assertEqual(received["rows"][0]["receipt"], "")
        self.assertEqual(received["rows"][2]["values"], ["005", "0.80"])
        with self.assertRaisesRegex(ValueError, "已更新"):
            self.issue("import", data=encode(x), form=b["form"], rows=received["rows"])
        sheet[2][1] = "bad"
        with self.assertRaisesRegex(ValueError, "标记"):
            self.issue("import", data=encode(x), **b)
        sheet.pop(2)
        with self.assertRaisesRegex(ValueError, "遗漏"):
            self.issue("import", data=encode(x), **b)
        draft = self.issue("save", **b)
        book = parse(self.issue("excel", id=draft["id"]))
        self.assertEqual(
            [s["name"] for s in book], ["台账说明", "登记明细", "字段约定", "冲突字段", "经办与复核"]
        )

    # Authentication, optimistic concurrency and effective releases.
    def test_revision_effective_until_replaced_then_expire_or_retire(self):
        b = self.basic()
        old = self.approve(self.post(b, self.maker), self.reviewer)
        initial = old["material"]

        def live(key, day="2026-11-30"):
            with self.s.db() as db:
                materials.require_current(db, self.p, dict(id=key), day)

        live(initial)
        with self.assertRaisesRegex(ValueError, "日期"):
            live(initial, "2026-10-31")
        b["rows"][1]["values"][1] = "400.05"
        v = self.issue("save", self.maker, **self.req(old), **b)
        self.assertTrue(v["valid"])
        self.assertEqual(self.detail(v)["changes"]["counts"], {"变更": 1})
        self.assertEqual(v["material"], initial)
        pending = self.post(b | self.req(v), self.maker)
        live(initial)
        new = self.approve(pending, self.reviewer)
        with self.assertRaisesRegex(ValueError, "替换"):
            live(initial)
        self.assertEqual(self.output(old)[1][-1][1], "9007199254740993.01")
        self.assertEqual(self.output(new)[1][-1][1], "400.05")
        with patch.object(requirements, "today", return_value="2099-01-01"):
            self.assertFalse(self.detail(new)["record"]["valid"])
            self.assertEqual(self.issue("index")["expired"], 1)
            with self.assertRaisesRegex(ValueError, "到期"):
                live(new["material"])
        x = self.approve(new, self.reviewer, "stop")
        self.assertFalse(x["valid"])
        with self.assertRaisesRegex(ValueError, "停用"):
            live(new["material"])
        with self.assertRaisesRegex(ValueError, "停用"):
            self.post(b | self.req(x))

    def test_changes_reject_stale_approval_and_prohibit_deletion(self):
        b = self.basic()
        draft = self.issue("save", self.maker, **b)
        p = self.issue("preview", **self.req(draft), **b)
        b["rows"][-1]["values"][1] = "2"
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.issue(
                "submit", self.maker, confirmed=True, token=p["proof"]["token"], **self.req(draft), **b
            )
        x = self.post(b | self.req(draft), self.maker)
        with self.assertRaisesRegex(ValueError, "已被更新"):
            self.approve(draft)
        r = self.approve(x, self.reviewer, "reject")
        s = self.approve(self.post(b | self.req(r), self.maker), self.maker, "withdraw")
        with self.assertRaisesRegex(ValueError, "不可直接删除"):
            self.issue("save", form=b["form"], rows=b["rows"][:1], **self.req(s))
        r = self.approve(self.post(b | self.req(s)))
        with self.assertRaisesRegex(ValueError, "更改业务键"):
            wrong = deepcopy(b)
            wrong["rows"][1]["values"][0] = "A"
            self.post(wrong | self.req(r))
        b["rows"][1]["stop"] = "退回原始输入"
        b["rows"].append(row("004", "2"))
        v = self.approve(self.post(b | self.req(r)))
        self.assertEqual(self.detail(v)["changes"]["counts"], {"停用": 1, "新增": 1})
        self.assertEqual(self.output(v)[1][-1], ["004", "2"])
        b["rows"][1]["stop"] = ""
        with self.assertRaisesRegex(ValueError, "已停用"):
            self.post(b | self.req(v))

    def test_concurrent_start_and_double_decision_only_publish_once(self):
        b = self.basic()

        def attempt(fn):
            try:
                return fn()
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            created = [x for x in pool.map(attempt, [lambda: self.post(b)] * 2) if x]
            self.assertEqual(len(created), 1)
            results = [x for x in pool.map(attempt, [lambda: self.approve(created[0])] * 2) if x]
        self.assertEqual(len(results), 1)
        with self.s.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM ledger_releases").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM ledger_events").fetchone()[0], 2)
        self.assertEqual(list((self.s.root / self.p / "inputs").glob(".ledger-*")), [])

    def test_mapping_origin_and_business_key_constraints(self):
        raw = dict(name="演练目标.xlsx", sheets=blueprint.sample())
        mapping_store.save(self.s, self.p, raw, 0, "首次")
        book = self.issue("index")["book"]
        target = book["tables"][0]
        ref = dict(kind="mapping", id=target["id"], version=book["version"])
        proposed = self.issue("plan", origin=ref)
        f = proposed["form"]
        self.assertEqual(len(f["columns"]), target["fields"])
        f["code"] = "A0"
        f["columns"][0]["key"] = True
        f["columns"][0]["kind"] = "代码"
        f["columns"][1]["field"] = "N1"
        with self.assertRaisesRegex(ValueError, "关联定义"):
            self.issue("preview", **proposed)
        mapping_store.save(self.s, self.p, raw, 1, "第二次")
        with self.assertRaisesRegex(ValueError, "工作簿"):
            self.issue("plan", origin=ref)

    def test_project_bound_signed_events_and_external_evidence_tamper(self):
        b = self.basic()
        prior = self.post(b)
        with self.assertRaisesRegex(ValueError, "当前项目"):
            self.issue("detail", id=prior["id"], project=self.q)
        with self.assertRaisesRegex(ValueError, "当前项目"):
            self.issue("plan", project=self.q, source=b["form"]["source"])
        with self.s.db() as db:
            file = materials.get(db, self.p, b["form"]["source"]["id"])
            materials.verify(self.s, self.p, file).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "校验"):
            self.approve(prior)
        self.assertEqual(self.issue("index")["pending"], 1)
        with self.s.db() as db:
            db.execute("UPDATE ledger_events SET note='tamper' WHERE ledger=?", (prior["id"],))
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.detail(prior)

    def test_batch_submission_rechecks_material_and_renamed_content(self):
        b = self.basic()
        issued = self.approve(self.post(b))
        value = issued["material"]
        cfg = self.config("X,99", "001,10\n002,20\n003,9007199254740993.01")
        cfg.update(left=dict(id=value))
        self.assertEqual(self.start(cfg)["summary"]["diff"], 0)
        with self.s.db() as db:
            doc = materials.get(db, self.p, value)
            original = materials.verify(self.s, self.p, doc).read_bytes()
        copy = self.upload(original, "新名称.csv")
        with self.assertRaisesRegex(ValueError, "更名"):
            self.start(cfg | dict(left=dict(id=copy["id"])))
        with self.assertRaisesRegex(ValueError, "日期"):
            self.start(cfg | dict(date="2026-10-30"))
        self.approve(issued, op="stop")
        with self.assertRaisesRegex(ValueError, "停用"):
            self.start(cfg)

    def test_full_source_coverage_supersedes_old_material_without_new_copy(self):
        b = self.basic()
        issued = self.approve(self.post(b))
        b["form"]["source"] = self.source("003,9007199254740993.01\n001,10.00\n002,20")
        clear = self.approve(self.post(b | self.req(issued)))
        self.assertEqual(clear["added"], 0)
        self.assertIsNone(clear["material"])
        with self.s.db() as db:
            with self.assertRaisesRegex(ValueError, "替换"):
                materials.require_current(db, self.p, {"id": issued["material"]})

    def test_input_restrictions(self):
        b = self.basic()
        for change in (
            dict(key=False),
            dict(kind="金额"),
            dict(field="amt"),
            dict(field="@X"),
            dict(length=True),
            dict(kind="枚举", options=["CNY", "CNY"]),
            dict(kind="枚举", options="CNY"),
        ):
            with self.subTest(change=change):
                x = deepcopy(b)
                x["form"]["columns"][0].update(change)
                with self.assertRaises(ValueError):
                    self.issue("preview", **x)
        with self.assertRaises(ValueError):
            self.issue("preview", form=b["form"], rows=b["rows"] * 2)

    # Selection assistance never transmits sample contents or field names.
    def test_key_candidates_score_scope_and_protect_actual_values(self):
        source = self.source(
            "C001,T001,01,1\nC001,T001,02,2\nC002,T002,01,3", header="借据编号,合同号,机构号,余额"
        )
        with patch("server.ledger_keys.local_model._generate", return_value={"first": "2"}) as rank:
            a = self.issue("advise", self.maker, source=source, model=True)
            self.assertEqual(rank.call_count, 1)
            body = str(rank.call_args.args[1])
            for s in ("C001", "T001", "机构号", "合同号"):
                self.assertNotIn(s, body)
        self.assertEqual(a["sample"], 3)
        self.assertEqual(a["items"][0]["fields"], ["合同号", "机构号"])
        self.assertFalse(any("余额" in x["fields"] for x in a["items"]))
        self.assertIn(1, [x["duplicates"] for x in a["items"]])
        with self.assertRaises(team.Denied):
            self.issue("advise", self.guest, source=source)

    def test_launch_only_current_and_verified_file(self):
        r = self.approve(self.post(self.basic()))
        params = dict(id=r["id"], revision=r["live"])
        a = self.issue("launch", **params)
        self.assertEqual(a["material"]["id"], r["material"])
        self.assertEqual(a["parent"], "")
        with self.assertRaisesRegex(ValueError, "有效"):
            self.issue("launch", id=r["id"], revision=1)
        self.approve(r, op="stop")
        with self.assertRaisesRegex(ValueError, "有效"):
            self.issue("launch", **params)

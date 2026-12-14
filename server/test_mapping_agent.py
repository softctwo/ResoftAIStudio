"""Regulatory interface targets and three same-named lending systems. All definitions synthetic."""

from io import BytesIO, StringIO
import csv
from unittest import TestCase
from . import agent_discover as discover, blueprint, customer, interviews, materials
from . import test_interviews as fixtures
from .test_customer import BIND


def interface():
    data = blueprint.empty()
    data["目标表目录"].append(["T1", "RPT_LOAN", "贷款借据余额", "信贷", "报送岗"])
    data["取数场景"].append(["P1", "T1", "贷款待确认", "", "信贷部"])
    for i, (col, label, dtype) in enumerate(
        [
            ("loan_no", "借据编号", "VARCHAR(32)"),
            ("as_of", "数据日期", "DATE"),
            ("ccy", "币种", "CHAR(3)"),
            ("org_code", "机构编码", "VARCHAR(20)"),
            ("client_id", "客户编号", "VARCHAR(32)"),
            ("kind_code", "客户类型", "VARCHAR(6)"),
            ("principal", "贷款本金（元）", "NUMBER(20,2)"),
            ("interest", "应收利息（元）", "NUMBER(20,2)"),
            ("risk_note", "特别风险说明", "VARCHAR(120)"),
        ],
        1,
    ):
        data["目标字段"].append(
            [
                "T1",
                "F" + str(i),
                col,
                label,
                dtype,
                "Y" if i <= 3 else "N",
                "Y" if i < 9 else "N",
                "",
                "贷款明细",
            ]
        )
        data["字段映射"].append(["P1", "F" + str(i)])
    return dict(name="监管集市.xlsx", sheets=blueprint.sheets(data))


def metadata(system, extra=False):
    if system == "客户主数据":
        return [
            ["CUST", "id", "VARCHAR(32)", "客户编号", "N", "Y", "客户主档"],
            ["CUST", "org", "VARCHAR(20)", "机构编码", "N", "Y", "客户主档"],
            ["CUST", "kind_code", "VARCHAR(6)", "客户类型", "N", "N", "客户主档"],
        ]
    if system == "计息平台":
        return [
            ["FLOW", "flow_id", "VARCHAR(32)", "流水编号", "N", "Y", "计息流水"],
            ["FLOW", "loan_no", "VARCHAR(32)", "借据编号", "N", "N", "计息流水"],
            ["FLOW", "ccy", "CHAR(3)", "币种", "N", "N", "计息流水"],
            ["FLOW", "as_of", "DATE", "数据日期", "N", "N", "计息流水"],
            ["FLOW", "interest", "NUMBER(18,2)", "应收利息（元）", "N", "N", "计息流水"],
        ]
    amounts = {"信贷系统": "principal_fen", "小微贷系统": "balance_fen", "网贷系统": "unpaid_fen"}
    base = [
        ["LOAN", "loan_no", "VARCHAR(32)", "借据编号", "N", "Y", "贷款借据"],
        ["LOAN", "as_of", "DATE", "数据日期", "N", "Y", "贷款借据"],
        ["LOAN", "ccy", "CHAR(3)", "币种", "N", "Y", "贷款借据"],
        ["LOAN", "org_code", "VARCHAR(20)", "机构编码", "N", "N", "贷款借据"],
        ["LOAN", "client_id", "VARCHAR(32)", "客户编号", "N", "N", "贷款借据"],
        ["LOAN", amounts[system], "INTEGER", "贷款本金（分）", "N", "N", "贷款借据"],
    ]
    if extra:
        base.append(["LOAN", "principal_other", "INTEGER", "贷款本金（分）", "N", "N", "贷款借据"])
    return base


def enroll(test, system, rows):
    f = StringIO()
    writer = csv.writer(f)
    writer.writerow(["table", "field", "type", "name", "nullable", "pk", "label"])
    writer.writerows(rows)
    raw = f.getvalue().encode()
    doc = materials.store(test.s, test.p, "字典.csv", len(raw), BytesIO(raw))
    params = dict(
        project=test.p,
        system=system,
        source=dict(id=doc["id"]),
        columns=BIND | dict(tableName="label"),
        actor="数据组",
        confirmed=True,
        acceptRemoved=True,
    )
    r = customer.handle(test.s, params | dict(op="preview"))
    return customer.handle(test.s, params | dict(op="save", token=r["token"], parent=r["parent"]))["id"]


class Agent(TestCase):
    save = fixtures.InterviewTest.save

    def setUp(self):
        fixtures.InterviewTest.setUp(self)
        self.save(interface(), 1)
        self.systems = ["信贷系统", "小微贷系统", "网贷系统", "客户主数据", "计息平台"]
        for system in self.systems:
            enroll(self, system, metadata(system, system == "网贷系统"))
        self.params = dict(
            project=self.p,
            version=2,
            target="T1",
            purpose="按借据和币种报送贷款本金，客户类型取自统一客户信息",
            actor="分析员",
        )

    def call(self, op, person=None, **kw):
        return interviews.handle(self.s, self.params | dict(op=op) | kw, person)

    def scan(self):
        with self.s.db() as db:
            return discover.scan(db, self.p, self.params)

    # Behavioral checks on the actual saved proposal, not a mock draft.
    def build(self, **kw):
        r = self.scan()
        return self.call("agentDraft", **(dict(token=r["token"], sources=r["choices"]) | kw))

    def test_recognizes_three_systems_plus_composite_lookups_and_flow(self):
        scan = self.scan()
        self.assertEqual(scan["counts"], {"出数候选": 3, "补充属性": 1, "明细汇总": 1})
        self.assertEqual((len(scan["choices"]), scan["columns"], scan["targetCount"]), (3, 27, 9))
        draft = self.build()
        self.assertTrue(draft["current"])
        self.assertEqual(self.build()["id"], draft["id"])
        self.assertEqual(draft["brief"]["items"], 27)
        self.assertEqual(len({b["main"]["asset"] for b in draft["branches"]}), 3)
        for b in draft["branches"]:
            self.assertEqual(b["main"]["declaredConfirmed"], 3)
            base = b["rows"]
            self.assertEqual(base[4]["status"], "直接候选")
            self.assertEqual(base[0]["status"], "口径待核")
            self.assertEqual(base[5]["status"], "关联待核")
            self.assertEqual([v["left"] for v in base[5]["options"][0]["join"]], ["client_id", "org_code"])
            self.assertEqual(base[7]["status"], "汇总待核")
            self.assertFalse(base[7]["proposed"])
            self.assertEqual([v["left"] for v in base[7]["options"][0]["join"]], ["loan_no", "as_of", "ccy"])
            self.assertEqual(base[8]["status"], "待补访")
            if b["main"]["system"] == "网贷系统":
                self.assertEqual(base[6]["total"], 2)
                self.assertFalse(base[6]["proposed"])
            else:
                self.assertEqual(base[6]["options"][0]["rule"], "分转元")
                self.assertEqual(base[6]["status"], "口径待核")

    def test_one_primary_and_archival_copy_does_not_create_a_branch(self):
        tmp = metadata("小微贷系统")
        for v in tmp:
            v[0] = "LOAN_HIST"
        enroll(self, "历史镜像", tmp)
        s = self.call("agentScan")
        self.assertEqual(s["tables"], 6)
        self.assertEqual(len(s["choices"]), 3)
        r = self.build(sources=s["choices"][:1])
        self.assertEqual(r["brief"]["branches"], 1)
        self.assertEqual(r["brief"]["items"], 9)
        self.assertNotIn("历史镜像", str(r["branches"]))
        self.assertEqual(len(self.call("agentScan", q="镜像")["candidates"]), 1)

    def test_unknown_key_and_type_conflict_cannot_fabricate_a_link(self):
        rows = metadata("客户主数据")
        rows[1][2] = "VARCHAR(80)"
        enroll(self, "客户主数据", rows)
        d = self.build()
        for b in d["branches"]:
            v = b["rows"][5]
            self.assertEqual(v["status"], "关联待核")
            self.assertFalse(v["proposed"])
            self.assertEqual(v["options"][0]["join"], [])
        table = interface()
        for r in table["sheets"][1]["rows"][1:]:
            r[5] = "N"
        self.save(table, 2)
        self.assertEqual(self.call("agentScan", version=3)["choices"], [])

    def test_multisystem_sheet_is_blocked_and_existing_book_stays_identical(self):
        import base64
        from . import mapping_excel, mapping_store, etl_design

        before = mapping_store.load(self.s, self.p)
        p = self.build()
        f = self.call("agentSheet", id=p["id"], digest=p["digest"])
        with f.stream as stream:
            raw = mapping_excel.read_workbook("初稿.xlsx", base64.b64encode(stream.read()).decode())
        restored = blueprint.convert(raw)
        self.assertEqual(len(restored["sheets"]), 12)
        w = etl_design.Workbook({"name": "核实稿", **restored}, 3, "2026-11-30")
        self.assertEqual(len(w.interview_blocks), 27)
        self.assertTrue(all(not w.scene(s).info["ready"] for s in w.scenes))
        for s in w.scenes:
            self.assertFalse(any(w.links[s][7][1][2:6]))
        self.assertEqual(before, mapping_store.load(self.s, self.p))
        self.assertEqual(len(self.call("agentList")["items"]), 1)

    def test_dictionary_changes_and_wrong_project_or_target(self):
        s = self.scan()
        p = self.build()
        self.assertFalse(self.call("agentList", project=self.q)["items"])
        with self.assertRaises(ValueError):
            self.call("agentDetail", id=p["id"], project=self.q)
        with self.assertRaises(ValueError):
            self.call("agentSheet", id=p["id"], digest="0")
        with self.assertRaises(ValueError):
            self.call("agentScan", target="missing")
        original = metadata("计息平台")
        original[2][3] = "币别"
        enroll(self, "计息平台", original)
        self.assertFalse(self.call("agentDetail", id=p["id"])["current"])
        with self.assertRaisesRegex(ValueError, "变更"):
            self.build(token=s["token"])
        for choices in ([], ["1234"], s["choices"] * 2, ["A" * 24]):
            with self.assertRaises(ValueError):
                self.build(sources=choices)

    def test_source_proposal_not_overwritten_by_model_and_ambiguous_opinion_held(self):
        from . import local_model
        from unittest.mock import patch

        self.params.update(purpose="内部备注不可发送")
        with patch.object(local_model, "_generate", return_value={"table1": "INVALID"}) as request:
            d = self.build(model=True)
            self.assertNotIn("内部备注", str(request.call_args))
            self.assertEqual(d["opinion"]["mode"], "模型不可用")
        b = next(b for b in d["branches"] if b["main"]["system"] == "网贷系统")
        args = dict(id=d["id"], digest=d["digest"], scene=b["id"])
        with (
            patch.object(local_model, "_generate", return_value={"candidate": "1", "focus": "计量单位"}),
            patch.object(local_model, "status", return_value={"model": "本机"}),
        ):
            for f in ("F7", "F8"):
                r = self.call("agentOpinion", field=f, **args)
                self.assertFalse(r["option"])
                self.assertTrue(r["hold"] and r["proposed"])
            with self.assertRaises(ValueError):
                self.call("agentOpinion", field="F9", **args)
        self.assertEqual(d, self.call("agentDetail", id=d["id"]))

    def test_workspace_model_selection_is_explicit_local_and_pinned_to_tag(self):
        import os
        from unittest.mock import patch
        from .runtime import installed_label
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            tag = root / "manifests/registry.ollama.ai/library/qwen3.5/4b"
            tag.parent.mkdir(parents=True)
            tag.touch()
            for name in ("../", "a:/tmp", "cloud:7b", "missing:1"):
                with patch.dict(os.environ, RESOFT_LOCAL_MODEL=name):
                    self.assertIsNone(installed_label(root))
            with patch.dict(os.environ, RESOFT_LOCAL_MODEL="qwen3.5:4b"):
                self.assertEqual(installed_label(root), "qwen3.5:4b")

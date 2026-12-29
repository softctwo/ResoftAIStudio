"""Contract privacy, version selection, independent review, and lossless project adoption."""

import base64
import csv
import copy
import io
import json
import tempfile
import unittest
from . import (
    access,
    mapping_excel,
    mapping_store,
    standard_spec as spec,
    standards,
    team,
    test_extracts,
    workbench,
)


def project_sample():
    data = copy.deepcopy(spec.SAMPLE)
    data[0]["table"] = "SYN_ACCOUNT"
    data[1]["table"] = "SYN_BRANCH"
    return data


def upload(data=None):
    book = spec.workbook(project_sample() if data is None else data)
    return dict(mode="file", name="标准接口.xlsx", encoded=base64.b64encode(book).decode())


def csv_source(rows, header=None):
    out = io.StringIO()
    csv.writer(out).writerows([header or spec.HEAD, *rows])
    return dict(
        mode="file", name="标准.csv", encoded=base64.b64encode(out.getvalue().encode("gb18030")).decode()
    )


class StandardsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s = workbench.Workbench(tmp.name)
        self.addCleanup(self.s.workers.shutdown)
        self.a = self.s.new_project("现场甲组")["id"]
        self.b = self.s.new_project("现场乙组")["id"]

    def run_op(self, op, project=None, person=None, **args):
        return standards.handle(
            self.s, dict(project=project or self.a, actor="本机经办人", op=op) | args, person
        )

    def proposal(self, **data):
        return dict(code="ACCT-CN", scope="shared", source=upload(), title="账户余额接口") | data

    def publish(self, project=None, person=None, **params):
        body = self.proposal(**params)
        prepared = self.run_op("prepare", project, person, **body)
        req = body | dict(confirmed=True, authorized=True, acceptRemoved=True, token=prepared["token"])
        return self.run_op("propose", project, person, **req)["id"]

    def preview(self, key, base=0, **args):
        detail = self.run_op("detail", self.b, id=key)
        request = dict(id=key, base=base, tables=[t["table"] for t in detail["definitions"]]) | args
        proof = self.run_op("preview", self.b, **request)
        return proof["plan"], request | dict(confirmed=True, note="产品组确认本期范围", token=proof["token"])

    def test_template_roundtrip_and_types(self):
        with self.run_op("example").stream as example:
            content = example.read()
        v = self.run_op(
            "prepare",
            **self.proposal(
                source=dict(mode="file", name="标准.xlsx", encoded=base64.b64encode(content).decode())
            ),
        )
        self.assertEqual(v["definitions"], spec.SAMPLE)
        csv_plan = self.run_op("prepare", **self.proposal(source=csv_source(list(spec.flat(spec.SAMPLE)))))
        self.assertEqual(csv_plan["definitions"], spec.SAMPLE)
        self.assertEqual(v["item"]["digest"], csv_plan["item"]["digest"])
        original = list(spec.flat(spec.SAMPLE))
        for k, value in (
            (0, "x.y"),
            (1, "=test"),
            (2, "现场甲组"),
            (3, "test-column"),
            (4, "13800000000"),
            (5, "NUMBER(2,8)"),
            (6, "N/A"),
            (7, "N"),
        ):
            data = copy.deepcopy(original)
            data[0][k] = value
            with self.subTest(col=k), self.assertRaises(ValueError):
                self.run_op("prepare", **self.proposal(source=csv_source(data)))
        with self.assertRaisesRegex(ValueError, "重复字段"):
            self.publish(source=csv_source(original + [original[0]]))
        with self.assertRaisesRegex(ValueError, "指明主键"):
            self.publish(source=csv_source([original[3]]))
        with self.assertRaisesRegex(ValueError, "客户样值"):
            self.publish(source=csv_source([original[0] + ["000000000000"]]))

    def test_extra_columns_are_ignored_and_sample_values_are_rejected(self):
        rows = list(spec.flat(project_sample()))
        header = [*spec.HEAD, "版本", "备注"]
        source = csv_source([row + ["合成说明", "内部备注"] for row in rows], header)
        preview = self.run_op("prepare", **self.proposal(source=source, scope="project", code="EXTRA-CN"))
        self.assertEqual(preview["definitions"], project_sample())
        self.assertEqual(preview["ignoredColumns"], ["版本", "备注"])
        body = self.proposal(source=source, scope="project", code="EXTRA-CN") | dict(
            confirmed=True, authorized=True, acceptRemoved=True, token=preview["token"]
        )
        with self.assertRaisesRegex(ValueError, "额外列"):
            self.run_op("propose", **body)
        key = self.run_op("propose", **(body | dict(acceptIgnored=True)))["id"]
        detail = self.run_op("detail", id=key)
        self.assertEqual(detail["definitions"], project_sample())
        self.assertNotIn("合成说明", json.dumps(detail, ensure_ascii=False))
        self.assertNotIn("内部备注", json.dumps(detail, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, "客户样值"):
            self.run_op(
                "prepare",
                **self.proposal(
                    source=csv_source([rows[0] + ["000000000000", "内部备注"]], header),
                    scope="project",
                    code="EXTRA-BAD",
                ),
            )
        with self.assertRaisesRegex(ValueError, "客户样值"):
            self.run_op(
                "prepare",
                **self.proposal(
                    source=csv_source(
                        [rows[0] + ["合成说明", "内部备注"]],
                        [*spec.HEAD, "版本", "000000000000"],
                    ),
                    scope="project",
                    code="EXTRA-HEAD",
                ),
            )

    def pending_sample(self):
        data = project_sample()
        data[0]["table"] = spec.PENDING
        data[0]["fields"][0][0] = spec.PENDING
        data[1]["table"] = spec.PENDING
        return data

    def test_chinese_physical_names_are_rejected_and_pending_names_are_transitional(self):
        rows = list(spec.flat(project_sample()))
        chinese = copy.deepcopy(rows)
        chinese[0][0] = "账户余额明细"
        with self.assertRaisesRegex(ValueError, "中文物理名"):
            self.run_op("prepare", **self.proposal(source=csv_source(chinese), scope="project", code="CN-TABLE"))
        chinese = copy.deepcopy(rows)
        chinese[0][3] = "账户编号"
        with self.assertRaisesRegex(ValueError, "中文物理名"):
            self.run_op("prepare", **self.proposal(source=csv_source(chinese), scope="project", code="CN-FIELD"))
        pending = self.pending_sample()
        preview = self.run_op(
            "prepare",
            **self.proposal(source=upload(pending), scope="project", code="PEND-CN"),
        )
        self.assertEqual(preview["definitions"], pending)
        self.assertTrue(preview["item"]["pending"])
        self.assertFalse(preview["item"]["readonly"])
        key = self.publish(source=upload(pending), code="PEND-CN")
        detail = self.run_op("detail", id=key)
        self.assertTrue(detail["item"]["pending"])
        self.assertFalse(detail["item"]["readonly"])
        self.assertEqual([t["label"] for t in detail["definitions"]], ["账户余额明细", "机构信息"])
        with self.assertRaisesRegex(ValueError, "物理名待定"):
            self.run_op("preview", self.b, id=key, base=0, tables=[spec.PENDING])
        filled = self.publish(
            parent=key,
            code="PEND-CN",
            source=upload(project_sample()),
        )
        ready = self.run_op("detail", id=filled)
        self.assertFalse(ready["item"]["pending"])
        plan, args = self.preview(filled)
        self.assertTrue(plan["modified"])
        self.run_op("apply", self.b, **args)

    def test_project_only_default_has_no_external_access(self):
        key = self.publish(scope="project")
        self.assertEqual(self.run_op("index", self.b)["items"], [])
        for operation in ("detail", "download", "preview", "apply"):
            with self.subTest(operation), self.assertRaisesRegex(ValueError, "无法访问"):
                self.run_op(operation, self.b, id=key)
        other = self.publish(self.b, scope="project")
        self.assertNotEqual(key, other)
        with self.assertRaisesRegex(ValueError, "来源"):
            self.run_op("prepare", **self.proposal(source={"mode": "unsupported"}))

    def test_projection_preserves_only_target_definitions(self):
        raw = test_extracts.example()
        table = raw["sheets"][0]["rows"][1]
        table[4] = "内部责任组"
        raw["sheets"][3]["rows"][1][12] = "不公开访谈纪要"
        raw["sheets"][1]["rows"][1][8] = "内部使用位置"
        mapping_store.save(self.s, self.a, raw, 0, "内部采集备注")
        source = dict(mode="book", version=1, ids=["T01"])
        key = self.publish(source=source)
        detail = self.run_op("detail", self.b, id=key)
        self.assertEqual(detail["item"]["fields"], 14)
        self.assertEqual(detail["item"]["tables"], 1)
        with self.run_op("download", self.b, id=key).stream as output:
            x = mapping_excel.read_workbook("contract.xlsx", base64.b64encode(output.read()).decode())
        text = json.dumps([detail, self.run_op("index", self.b), x], ensure_ascii=False)
        for private in (
            "内部责任组",
            "内部使用位置",
            "不公开访谈纪要",
            "本机经办人",
            self.a,
            "内部采集备注",
            "核心",
            "T_GUARANTOR",
            "T_ADDR",
            "MOBILE",
            "RPT_G01",
        ):
            self.assertNotIn(private, text)
        mapping_store.save(self.s, self.a, raw, 1, "版本更新")
        with self.assertRaisesRegex(ValueError, "已变化"):
            self.run_op("prepare", **self.proposal(code="ACCT-2", source=source))

    def test_wrong_project_no_review_or_membership_leak(self):
        self.s.team_enabled = True
        e = team.Principal("aa", "实施甲", False, {self.a: "engineer"})
        v = team.Principal("bb", "复核员", False, {self.a: "reviewer"})
        owner = team.Principal("cc", "组长", False, {self.a: "owner"})
        other = team.Principal("dd", "另组同事", False, {self.b: "owner"})
        with self.assertRaises(team.Denied):
            self.run_op("index", self.a, other)
        key = self.publish(person=owner)
        self.assertEqual(self.run_op("index", self.b, other)["items"], [])
        self.assertEqual(self.run_op("index", self.b, other)["requests"], [])
        with self.assertRaisesRegex(ValueError, "无法访问"):
            self.run_op("detail", self.b, other, id=key)
        row = self.run_op("detail", self.a, v, id=key)["item"]
        self.assertEqual(row["author"], owner.name)
        req = dict(
            id=key,
            confirmed=True,
            token=row["digest"],
            decision="已发布",
            authorized=True,
            comment="复核意见不共享",
        )
        with self.assertRaisesRegex(ValueError, "另一位"):
            self.run_op("resolve", self.a, owner, **req)
        with self.assertRaises(team.Denied):
            self.run_op("resolve", self.a, e, **req)
        with self.assertRaisesRegex(ValueError, "只有提交人"):
            self.run_op("withdraw", self.a, e, **req)
        with self.assertRaisesRegex(ValueError, "授权"):
            self.run_op("resolve", self.a, v, **(req | dict(authorized=False)))
        self.run_op("resolve", self.a, v, **req)
        visible = self.run_op("detail", self.b, other, id=key)
        self.assertNotIn("reviewer", visible["item"])
        self.assertNotIn("复核意见", json.dumps(visible, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, "占用"):
            self.publish(self.b, other)
        with self.assertRaisesRegex(ValueError, "登录"):
            self.run_op("index")

    def test_rejected_and_withdrawn_drafts_never_cross_projects(self):
        self.s.team_enabled = True
        e = team.Principal("aa", "实施甲", False, {self.a: "engineer"})
        v = team.Principal("bb", "复核员", False, {self.a: "reviewer", self.b: "reviewer"})
        for op, person in [("resolve", v), ("withdraw", e)]:
            key = self.publish(person=e)
            token = self.run_op("detail", self.a, e, id=key)["item"]["digest"]
            self.run_op(
                op, self.a, person, id=key, confirmed=True, token=token, decision="已退回", comment="重新核对"
            )
            with self.assertRaisesRegex(ValueError, "无法访问"):
                self.run_op("detail", self.b, v, id=key)
        self.assertEqual(len(self.run_op("index", self.a, e)["requests"]), 2)

    def test_adoption_linked_to_project_workbook_and_repeated_alignment(self):
        key = self.publish()
        p, args = self.preview(key)
        self.assertTrue(p["modified"])
        self.assertEqual(p["counts"]["mappings"], 6)
        self.assertFalse(p["impact"]["after"])
        with self.assertRaisesRegex(ValueError, "预检"):
            self.run_op("apply", self.b, **(args | dict(tables=["SYN_ACCOUNT"])))
        result = self.run_op("apply", self.b, **args)
        self.assertEqual(result["version"], 1)
        with self.assertRaisesRegex(ValueError, "已有更新"):
            self.run_op("apply", self.b, **args)
        stored = mapping_store.load(self.s, self.b)["book"]
        self.assertEqual(len(stored["sheets"]), 8)
        self.assertTrue(all(not any(row[2:]) for row in stored["sheets"][3]["rows"][1:]))
        data = self.run_op("usage", self.b, id=result["id"])
        self.assertEqual(data["plan"], p)
        self.assertEqual(data["reviewNote"], "未独立复核")
        self.assertEqual(self.run_op("index", self.b)["uses"][0]["reviewNote"], "未独立复核")
        with self.assertRaisesRegex(ValueError, "本项目"):
            self.run_op("usage", self.a, id=result["id"])
        with self.run_op("report", self.b, id=result["id"]).stream as stream:
            x = mapping_excel.read_workbook("alignment.xlsx", base64.b64encode(stream.read()).decode())
            self.assertEqual(len(x["sheets"]), 4)
            self.assertIn("未独立复核", str(x["sheets"][0]["rows"]))
        p, args = self.preview(key, 1)
        self.assertFalse(p["modified"])
        self.assertEqual(p["counts"]["kept"], 6)
        repeat = self.run_op("apply", self.b, **args)
        self.assertTrue(repeat["existing"])
        self.assertEqual(repeat["id"], result["id"])
        self.assertEqual(self.run_op("index", self.a)["items"][0]["uses"], 1)
        self.assertEqual(self.run_op("index", self.a)["uses"], [])
        with self.s.db() as db:
            summary = json.loads(
                db.execute("SELECT summary FROM standard_uses WHERE id=?", (result["id"],)).fetchone()[0]
            )
            summary.pop("reviewNote")
            db.execute(
                "UPDATE standard_uses SET summary=? WHERE id=?",
                (spec.dump(summary), result["id"]),
            )
        self.s.team_enabled = True
        owner = team.Principal("cc", "组长", False, {self.b: "owner"})
        kept = self.run_op("usage", self.b, owner, id=result["id"])
        self.assertEqual(kept["reviewNote"], "未独立复核")
        self.assertEqual(self.run_op("index", self.b, owner)["uses"][0]["reviewNote"], "未独立复核")
        with self.run_op("report", self.b, owner, id=result["id"]).stream as stream:
            book = mapping_excel.read_workbook("legacy.xlsx", base64.b64encode(stream.read()).decode())
            self.assertIn("未独立复核", str(book["sheets"][0]["rows"]))
            self.assertNotIn("团队模式采纳", str(book["sheets"][0]["rows"]))

    def test_revisions_optimistic_concurrency_scope_and_deleted_fields(self):
        key = self.publish()
        _, stale = self.preview(key)
        with self.assertRaisesRegex(ValueError, "一致"):
            self.publish(parent=key)
        data = project_sample()
        data[0]["fields"].pop()
        data[0]["fields"][2][1] = "币种代码"
        body = self.proposal(parent=key, source=upload(data))
        preview = self.run_op("prepare", **body)
        self.assertEqual(preview["difference"]["counts"], {"移除": 1, "新增": 0, "调整": 1, "保留": 4})
        confirm = body | dict(confirmed=True, authorized=True, token=preview["token"])
        with self.assertRaisesRegex(ValueError, "不再包含"):
            self.run_op("propose", **confirm)
        with self.assertRaisesRegex(ValueError, "授权"):
            self.run_op("propose", **(confirm | dict(acceptRemoved=True, authorized=False)))
        with self.assertRaisesRegex(ValueError, "预检"):
            self.run_op("propose", **(confirm | dict(title="替换名称")))
        other = self.run_op("propose", acceptRemoved=True, **confirm)["id"]
        with self.assertRaisesRegex(ValueError, "最新"):
            self.run_op("apply", self.b, **stale)
        self.assertEqual(self.run_op("detail", self.b, id=other)["item"]["version"], 2)
        self.assertIsNone(self.run_op("detail", self.b, id=key)["advice"])
        with self.assertRaisesRegex(ValueError, "修订"):
            self.run_op("propose", acceptRemoved=True, **confirm)

    def test_link_missing_physical_name_explicitly_and_keep_project_sources(self):
        raw = test_extracts.example()
        raw["sheets"][0]["rows"][2][1] = ""
        mapping_store.save(self.s, self.a, test_extracts.example(), 0, "模板来源")
        mapping_store.save(self.s, self.b, raw, 0, "工程尚未确认")
        key = self.publish(source=dict(mode="book", version=1, ids=["T02"]))
        d = self.run_op("detail", self.b, id=key)
        hint = d["advice"]["hints"]["RPT_G01"]
        self.assertEqual((hint["state"], hint["candidates"][0]["id"]), ("待绑定", "T02"))
        with self.assertRaisesRegex(ValueError, "先确认"):
            self.preview(key, 1)
        with self.assertRaisesRegex(ValueError, "未填写"):
            self.preview(key, 1, bindings={"RPT_G01": "T01"})
        plan, go = self.preview(key, 1, bindings={"RPT_G01": "T02"})
        self.assertEqual((plan["counts"]["linked"], plan["impact"]["after"]), (1, 1))
        self.run_op("apply", self.b, **go)
        result = mapping_store.load(self.s, self.b)["book"]
        raw["sheets"][0]["rows"][2][1] = "RPT_G01"
        self.assertEqual(result, raw)

    def test_changed_types_and_extra_local_mappings_survive_by_default(self):
        raw = test_extracts.example()
        mapping_store.save(self.s, self.b, raw, 0, "本地已有场景")
        data = copy.deepcopy(spec.SAMPLE)
        t = data[0]
        t.update(table="RPT_G01", label="产品总账")
        t["fields"][0][2] = "VARCHAR(42)"
        key = self.publish(source=upload([t]))
        p, req = self.preview(key, 1)
        self.assertGreater(p["counts"]["conflicts"], 0)
        self.assertEqual(p["counts"]["local"], 2)
        self.assertFalse(p["modified"])
        keep = self.run_op("apply", self.b, **req)
        self.assertEqual(keep["version"], 1)
        p, req = self.preview(key, 1, sync=True)
        self.assertTrue(p["modified"])
        with self.assertRaisesRegex(ValueError, "单独确认"):
            self.run_op("apply", self.b, **req)
        self.run_op("apply", self.b, acceptChanges=True, **req)
        updated = mapping_store.load(self.s, self.b)["book"]
        self.assertEqual(updated["sheets"][2:], raw["sheets"][2:])
        self.assertEqual(len(updated["sheets"][1]["rows"]), len(raw["sheets"][1]["rows"]))
        self.assertEqual(
            next(row[4] for row in updated["sheets"][1]["rows"] if row[2] == "account_id"), "VARCHAR(42)"
        )
        self.assertEqual(mapping_store.load(self.s, self.b, 1)["book"], raw)

    def test_new_field_impacts_two_scenarios_and_requires_confirmation(self):
        raw = test_extracts.example()
        mapping_store.save(self.s, self.a, raw, 0, "版本来源")
        mapping_store.save(self.s, self.b, raw, 0, "项目原版")
        data = self.run_op("prepare", **self.proposal(source=dict(mode="book", version=1, ids=["T01"])))[
            "definitions"
        ]
        data[0]["fields"].append(["new_col", "新增字段", "DATE", "N", "Y"])
        key = self.publish(source=upload(data))
        p, req = self.preview(key, 1)
        self.assertEqual((p["counts"]["fields"], p["counts"]["mappings"]), (1, 2))
        self.assertEqual(p["impact"]["regressions"], ["S01"])
        with self.assertRaisesRegex(ValueError, "联调"):
            self.run_op("apply", self.b, **req)
        self.assertEqual(len(mapping_store.load(self.s, self.b)["versions"]), 1)
        self.run_op("apply", self.b, **req, acceptBlocked=True)
        stored = mapping_store.load(self.s, self.b)["book"]
        after = stored["sheets"][3]["rows"]
        self.assertEqual(after[:-2], raw["sheets"][3]["rows"])
        self.assertEqual([r[0] for r in after[-2:]], ["S01", "S02"])

    def test_column_order_change_and_update_reminder(self):
        from . import worklist

        key = self.publish()
        _, args = self.preview(key)
        self.run_op("apply", self.b, **args)
        data = project_sample()
        data[1]["fields"].reverse()
        new = self.publish(source=upload(data), parent=key)
        current = self.run_op("detail", self.b, id=new)
        self.assertEqual(current["difference"]["counts"]["调整"], 2)

        def notices():
            return [
                r["id"]
                for r in worklist.handle(self.s, dict(op="inbox", project=self.b))["items"]
                if r["kind"] == "standard"
            ]

        self.assertEqual(notices(), [new])
        p, args = self.preview(new, 1)
        self.assertFalse(p["modified"])
        self.assertEqual(p["counts"]["order"], 2)
        self.run_op("apply", self.b, **args)
        self.assertFalse(notices())
        self.assertTrue(
            any(
                r["id"] == new
                for r in worklist.handle(self.s, dict(op="search", q="ACCT", project=self.b))["items"]
            )
        )

    def test_weekly_interface_reuse_without_private_justification(self):
        from . import progress_report, report
        from unittest.mock import patch

        key = self.publish()
        _, req = self.preview(key)
        with patch("server.standards.time.time", return_value=1796572800):
            self.run_op("apply", self.b, **req)
        self.assertFalse(progress_report.events(self.s, self.a)["standards"])
        ctx = dict(project="使用方", tasks=[], activity=progress_report.events(self.s, self.b))
        weekly = report.run("weekly", dict(start="2026-12-07", end="2026-12-13"), ctx)
        self.assertEqual(weekly["reportStats"]["standardFields"], 6)
        self.assertEqual(weekly["reportStats"]["standardPending"], 6)
        self.assertNotIn(req["note"], weekly["content"])
        self.assertNotIn("SYN_BRANCH", weekly["content"])

    def test_team_adoption_after_independent_review_is_not_marked_unreviewed(self):
        self.s.team_enabled = True
        owner = team.Principal("cc", "组长", False, {self.a: "owner", self.b: "owner"})
        reviewer = team.Principal("bb", "复核员", False, {self.a: "reviewer"})
        key = self.publish(person=owner)
        token = self.run_op("detail", self.a, owner, id=key)["item"]["digest"]
        self.run_op(
            "resolve",
            self.a,
            reviewer,
            id=key,
            confirmed=True,
            token=token,
            decision="已发布",
            authorized=True,
            comment="已核对接线和脱敏",
        )
        detail = self.run_op("detail", self.b, owner, id=key)
        request = dict(id=key, base=0, tables=[t["table"] for t in detail["definitions"]])
        proof = self.run_op("preview", self.b, owner, **request)
        args = request | dict(confirmed=True, note="产品组确认本期范围", token=proof["token"])
        result = self.run_op("apply", self.b, owner, **args)
        data = self.run_op("usage", self.b, owner, id=result["id"])
        self.assertFalse(data.get("reviewNote"))

    def test_sample_standard_is_readonly_and_adopt_requires_renamed_tables(self):
        key = self.publish(source=upload(spec.SAMPLE), code="SAMPLE-CN")
        detail = self.run_op("detail", id=key)
        self.assertTrue(detail["item"]["sample"])
        self.assertTrue(detail["item"]["readonly"])
        listed = self.run_op("index")["items"][0]
        self.assertTrue(listed["sample"])
        self.assertTrue(listed["readonly"])
        with self.assertRaisesRegex(ValueError, "只读"):
            self.run_op(
                "prepare",
                **self.proposal(parent=key, code="SAMPLE-CN", source=upload(spec.SAMPLE)),
            )
        with self.assertRaisesRegex(ValueError, "样例表编号"):
            self.run_op("preview", self.b, id=key, base=0, tables=["RPT_ACCOUNT", "RPT_BRANCH"])
        with self.assertRaisesRegex(ValueError, "样例表编号"):
            self.run_op(
                "apply",
                self.b,
                id=key,
                base=0,
                tables=["RPT_ACCOUNT"],
                confirmed=True,
                note="不能沿用样例表",
                token="unused",
            )
        renamed = self.publish(code="ACCT-SYN")
        ready = self.run_op("detail", id=renamed)
        self.assertFalse(ready["item"]["sample"])
        self.assertFalse(ready["item"]["readonly"])
        plan, args = self.preview(renamed)
        self.assertTrue(plan["modified"])
        self.run_op("apply", self.b, **args)
        stored = mapping_store.load(self.s, self.b)["book"]
        names = [row[1] for row in stored["sheets"][0]["rows"][1:]]
        self.assertEqual(names, ["SYN_ACCOUNT", "SYN_BRANCH"])
        self.assertNotIn("RPT_ACCOUNT", names)
        self.assertNotIn("RPT_BRANCH", names)

    def test_role_mapping(self):
        for op, role in (
            ("preview", "mapping"),
            ("apply", "mapping"),
            ("resolve", "publish"),
            ("download", "internal"),
            ("propose", "share"),
            ("usage", "read"),
        ):
            self.assertEqual(access.action("/api/standards", dict(op=op))[0], role)

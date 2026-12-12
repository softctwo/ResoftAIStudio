"""Review, adoption and release feedback with distinct synthetic customer projects."""

import json
from . import collaboration, knowledge, mapping_excel
from .test_operations import ProjectTests


class CollaborationTests(ProjectTests):
    def act(self, op, **fields):
        return collaboration.handle(
            self.service, {"project": self.project, "op": op, "actor": "实施甲"} | fields
        )

    def draft(self, **values):
        case = self.manual(title="甲客户内部问题", evidence="账号绝不能外发")
        data = self.act("extract", kind="产品需求", ticket=case["id"])
        self.assertNotIn("甲客户", str(data))
        self.assertNotIn("外发", str(data))
        return data | dict(confirmed=True, ticket=case["id"]) | values

    def approve(self, draft):
        key = self.act("submit", **draft)["id"]
        return self.act(
            "resolve", id=key, decision="发布", confirmed=True, comment="内部复核保密说明", actor="复核乙"
        )["item"]

    def test_review_decisions_project_and_actor_scope(self):
        payload = self.draft()
        key = self.act("submit", **payload)["id"]
        self.assertEqual(self.act("inbox", project=self.other), [])
        self.assertEqual(self.act("products")["items"], [])
        with self.assertRaisesRegex(ValueError, "重复"):
            self.act("submit", **payload)
        review = dict(id=key, decision="发布", comment="已核对", confirmed=True)
        for patch in [
            {"project": self.other},
            {"actor": "实施甲"},
            {"comment": ""},
            {"confirmed": False},
            {"decision": "撤回"},
        ]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.act("resolve", **(review | {"actor": "复核乙"} | patch))
        with self.assertRaisesRegex(ValueError, "提报人"):
            self.act("withdraw", id=key, decision="撤回", actor="复核乙")
        self.act("withdraw", id=key, decision="撤回")
        with self.assertRaisesRegex(ValueError, "已处理"):
            self.act("resolve", **review, actor="复核乙")
        new = self.act("submit", **payload)["id"]
        self.act("resolve", id=new, decision="退回", actor="复核乙", comment="补充边界")
        self.assertEqual([x["state"] for x in self.act("inbox")], ["已退回", "已撤回"])
        self.assertEqual(self.act("products")["items"], [])

    def test_shared_knowledge_versions_exclude_private_fields(self):
        original = self.draft(kind="解决方案", status="已发布", title="差异校验")
        key = self.approve(original)
        alt = original | dict(id=key, version=1, title="差异校验和逐笔回归")
        stale = self.act("submit", **alt)["id"]
        self.publish(**(alt | {"title": "另一次修订"}))
        with self.assertRaisesRegex(ValueError, "已更新"):
            self.act("resolve", id=stale, actor="测试丙", decision="发布", comment="核对", confirmed=True)
        self.assertEqual(self.act("inbox")[0]["state"], "待复核")
        self.act("withdraw", id=stale, decision="撤回")
        self.approve(alt | {"version": 2})
        versions = self.act("versions", project=self.other, id=key, version=3)
        self.assertEqual([v["version"] for v in versions], [3, 2, 1])
        self.assertEqual(versions[-1]["data"]["title"], "差异校验")
        for word in [original["ticket"], "内部复核保密", "实施甲", "复核乙", "history"]:
            self.assertNotIn(word, str(versions))

    def test_screen_new_and_existing_items_and_rescreen_before_approval(self):
        draft = self.draft()
        for raw in (
            "虚拟示例乙组",
            self.project,
            "账号１２３４５６７８９０１",
            "https://project.invalid",
            "password=xyz",
            "jdbc://internal",
            "Bearer very_private_bearer",
            "SSH://server",
            "rp_" + "a" * 40,
        ):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "脱敏"):
                self.act("submit", **(draft | {"context": raw}))
        key = self.act("submit", **draft)["id"]
        self.service.new_project(draft["title"])
        with self.assertRaisesRegex(ValueError, "脱敏"):
            self.act("resolve", id=key, actor="复核乙", decision="发布", comment="核对", confirmed=True)
        self.assertEqual(self.act("products")["items"], [])

    def test_similar_issue_merges_only_share_counts(self):
        first = self.draft()
        key = self.approve(first)
        args = dict(id=key, version=1)
        related = self.act("related", project=self.other, **first)
        self.assertEqual(related[0]["score"], 100)
        self.assertNotIn(first["ticket"], str(related))
        with self.assertRaisesRegex(ValueError, "本项目"):
            self.act("signal", project=self.other, **args, ticket=first["ticket"])
        with self.assertRaisesRegex(ValueError, "已关联"):
            self.act("submit", **first)
        with self.assertRaisesRegex(ValueError, "已关联"):
            self.publish(**first)
        other = self.manual(project=self.other, title="私有工单")
        self.act("signal", project=self.other, **args, ticket=other["id"])
        self.act("signal", project=self.other, **args, ticket=self.manual(project=self.other)["id"])
        with self.assertRaisesRegex(ValueError, "重复"):
            self.act("signal", project=self.other, **args, ticket=other["id"])
        with self.assertRaisesRegex(ValueError, "已登记"):
            self.act("signal", project=self.other, **args)
        summary = self.act("products", project=self.other)["items"][0]
        self.assertEqual((summary["projects"], summary["evidence"]), (2, 3))
        self.assertNotIn(first["ticket"], str(summary))
        self.assertIn(other["id"], summary["tickets"])
        for project, own, hidden in (
            (self.project, first["ticket"], other["id"]),
            (self.other, other["id"], first["ticket"]),
        ):
            item = knowledge.handle(self.service, dict(project=project))[0]
            self.assertIn(own, item["projectTickets"])
            self.assertNotIn(hidden, str(item))

    def advance(self, key, version, status, **opts):
        return self.act(
            "move",
            **(
                dict(
                    id=key,
                    version=version,
                    status=status,
                    priority="P1",
                    confirmed=True,
                    owner="ETL 研发组",
                    release="3.1",
                    due="2027-01-15",
                    note="复测跟进",
                )
                | opts
            ),
        )

    def test_release_gates_versioning_private_notes_and_export(self):
        draft = self.draft()
        key = self.approve(draft)
        for opts in [
            dict(owner="待分派"),
            dict(priority="超高"),
            dict(due="2026-02-30"),
            dict(release=""),
            dict(note=""),
            dict(note="虚拟示例甲组"),
        ]:
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.advance(key, 1, "已排期", **opts)
        with self.assertRaisesRegex(ValueError, "研发流程"):
            self.advance(key, 1, "待验收")
        self.advance(key, 1, "已排期")
        with self.assertRaisesRegex(ValueError, "更新"):
            self.advance(key, 1, "已排期")
        with self.assertRaisesRegex(ValueError, "排期"):
            self.act("submit", **draft, id=key, version=2)
        self.advance(key, 2, "研发中")
        self.advance(key, 3, "待验收")
        reply = dict(id=key, version=4, note="本项目私有回访依据", state="通过", feedbackVersion=0)
        with self.assertRaisesRegex(ValueError, "回访通过"):
            self.advance(key, 4, "已验收")
        with self.assertRaisesRegex(ValueError, "先登记"):
            self.act("feedback", project=self.other, **reply)
        self.act("signal", project=self.other, id=key, version=4)
        t = self.worker("compare")
        self.assertEqual(t["status"], "waiting")
        with self.assertRaisesRegex(ValueError, "本项目"):
            self.act("feedback", **reply, ref=t["id"], kind="task")
        self.service.review(t["id"], self.project)
        with self.assertRaisesRegex(ValueError, "本项目"):
            self.act("feedback", project=self.other, ref=t["id"], kind="task", **reply)
        self.act("feedback", **reply, ref=t["id"], kind="task")
        with self.assertRaisesRegex(ValueError, "更新"):
            self.act("feedback", **reply)
        self.act("feedback", project=self.other, **(reply | dict(note="外项目私有依据", state="未通过")))
        report = self.act("products")["items"][0]
        self.assertEqual((report["passed"], report["failed"], report["response"]), (1, 1, "通过"))
        self.assertNotIn("外项目私有依据", str(report))
        other = self.act("products", project=self.other)["items"][0]
        self.assertNotIn(t["id"], str(other))
        with self.assertRaisesRegex(ValueError, "回访通过"):
            self.advance(key, 4, "已验收")
        self.advance(key, 4, "研发中")
        self.advance(key, 5, "待验收", release="3.1.1")
        report = self.act("products")["items"][0]
        self.assertEqual(
            (report["cycle"], report["passed"], report["failed"], report["feedbackVersion"]), (2, 0, 0, 0)
        )
        self.assertEqual(report["comments"][0]["ref"], t["id"])
        self.act("feedback", **(reply | dict(version=6)))
        with self.assertRaisesRegex(ValueError, "更换"):
            self.advance(key, 6, "已验收")
        self.advance(key, 6, "已验收", release="3.1.1")
        export = mapping_excel.read_workbook("产品.xlsx", self.act("export")["encoded"])
        data = json.dumps(export, ensure_ascii=False)
        self.assertIn("已验收", data)
        self.assertIn("3.1.1", data)
        for private in ["私有", "实施甲", "甲客户", draft["ticket"], "复核乙", "外项目", t["id"]]:
            self.assertNotIn(private, data)
        self.advance(key, 7, "研发中")

    def test_weekly_reconstructs_only_linked_products_as_of_period_end(self):
        import datetime as dt
        from .report import CST
        from unittest.mock import patch

        def when(day):
            return int(dt.datetime(2026, 12, day, 22, 30, tzinfo=CST).timestamp())

        with patch("time.time", return_value=when(1)):
            key = self.approve(self.draft(title="回访跟踪功能"))
            self.publish(kind="产品需求", project=self.other, status="待评估", title="他组专有功能")
        with patch("time.time", return_value=when(3)):
            self.advance(key, 1, "已排期")
        with patch("time.time", return_value=when(7)):
            self.advance(key, 2, "研发中")
            self.advance(key, 3, "待验收")
        with patch("time.time", return_value=when(8)):
            self.act(
                "feedback",
                id=key,
                version=4,
                actor="专用回访人",
                note="保密回访",
                state="通过",
                feedbackVersion=0,
            )
            self.advance(key, 4, "已验收")
        for day, stage, response in [
            (1, "待评估", "—"),
            (3, "已排期", "—"),
            (7, "待验收", "待回访"),
            (9, "已验收", "通过"),
        ]:
            with self.subTest(day=day):
                r = self.worker("weekly", start="2026-12-01", end=f"2026-12-{day:02d}")["result"]
                self.assertEqual(r["reportStats"]["productRequests"], 1)
                row = next(s for s in r["sections"] if s["title"] == "产品需求与本项目回访")["rows"][0]
                self.assertEqual((row[2], row[-1]), (stage, response))
                for private in ["专用回访人", "保密回访", "他组专有功能"]:
                    self.assertNotIn(private, r["content"])
        r = self.worker("weekly", start="2026-12-09", end="2026-12-10")["result"]
        self.assertNotIn("productRequests", r["reportStats"])

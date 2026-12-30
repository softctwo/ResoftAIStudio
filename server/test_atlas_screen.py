"""专业知识库公司范围发布前的敏感筛查。全部使用合成数据。"""

import unittest

from . import atlas, knowledge, knowledge_screen, team
from .reuse_sandbox import isolated
from .test_atlas import dictionary, document


class AtlasScreenTests(unittest.TestCase):
    def setUp(self):
        ctx = isolated()
        t = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        self.s = t.s
        self.p = t.project
        self.other = self.s.new_project("分隔项目")["id"]
        self.admin = team.Principal("a", "资料管理员", True, {})
        self.author = team.Principal("e", "小陈", False, {self.p: "engineer"})
        self.reviewer = team.Principal("r", "小李", False, {self.p: "reviewer"})
        self.peer = team.Principal("b", "其他项目成员", False, {self.other: "owner"})

    def call(self, op, person=None, project=None, **kw):
        return atlas.handle(self.s, dict(project=project or self.p, op=op, **kw), person)

    def add(self, b=None, person=None, **kw):
        return self.call("upload", person, **(b or document()), **kw)["id"]

    def request(self, key, person=None):
        d = self.call("detail", person, id=key)["doc"]
        return dict(
            id=key,
            stamp=d["stamp"],
            version=d["version"],
            confirmed=True,
            note="已与原始资料和版本核对",
            shared=d["space"] == "company",
        )

    def review(self, key, person=None):
        self.call("publish", person, **self.request(key, person))
        return key

    def test_company_publish_blocks_synthetic_alias_tail_and_address(self):
        doc = self.add(
            document(
                "# 合成说明\n客户简称：合成客户甲。账号后四位 7890。地址：合成省合成市合成区合成路88号。",
                file="合成说明.md",
                title="合成说明",
            ),
            self.admin,
            space="company",
            shared=True,
        )
        with self.assertRaisesRegex(ValueError, "客户简称|账号后四位|中文地址"):
            self.review(doc, self.reviewer)
        detail = self.call("detail", self.admin, id=doc)
        self.assertEqual(detail["doc"]["state"], "草稿")
        kinds = {item["kind"] for item in detail.get("hits") or []}
        self.assertTrue({"客户简称", "账号后四位", "中文地址"} <= kinds)
        self.assertTrue(detail.get("hits"))

    def test_company_publish_blocks_hard_secret_without_override(self):
        doc = self.add(
            document("# 合成说明\npassword=synthetic-secret", file="合成口令.md", title="合成口令"),
            self.admin,
            space="company",
            shared=True,
        )
        with self.assertRaisesRegex(ValueError, "password=synthetic-secret"):
            self.call(
                "publish",
                self.reviewer,
                **self.request(doc, self.reviewer),
                screenExempt=True,
                screenReason="合成误报说明",
            )
        self.assertEqual(self.call("detail", self.admin, id=doc)["doc"]["state"], "草稿")

    def test_project_publish_keeps_local_scope_without_company_screen(self):
        doc = self.add(
            document(
                "# 项目说明\n客户简称：合成客户甲。账号后四位 7890。",
                file="项目说明.md",
                title="项目说明",
            ),
            self.author,
        )
        self.review(doc, self.reviewer)
        self.assertEqual(self.call("detail", self.author, id=doc)["doc"]["state"], "已发布")
        self.assertFalse(self.call("catalog", self.peer, self.other)["docs"])

    def test_clean_company_document_still_publishes(self):
        doc = self.add(person=self.admin, space="company", shared=True)
        self.review(doc, self.reviewer)
        self.assertEqual(self.call("detail", self.admin, id=doc)["doc"]["state"], "已发布")

    def test_knowledge_and_atlas_screens_are_accepted_separately(self):
        text = "客户简称：合成客户甲。账号后四位 7890。合成省合成市合成区合成路88号。"
        with self.s.db() as db:
            knowledge_hits = knowledge_screen.inspect(db, text, self.p, knowledge.SENSITIVE)
        doc = self.add(
            document("# 合成说明\n" + text, file="合成对照.md", title="合成对照"),
            self.admin,
            space="company",
            shared=True,
        )
        with self.assertRaises(ValueError):
            self.review(doc, self.reviewer)
        atlas_hits = self.call("detail", self.admin, id=doc).get("hits") or []
        self.assertEqual(
            {item["kind"] for item in knowledge_hits},
            {item["kind"] for item in atlas_hits},
        )
        self.assertTrue(knowledge_hits)
        self.assertTrue(atlas_hits)

    def test_company_publish_blocks_registered_two_character_institution(self):
        self.add(dictionary(institution="甲行"), self.author)
        doc = self.add(
            document("# 合成说明\n按甲行内部要求处理。", file="合成简称.md", title="合成简称"),
            self.admin,
            space="company",
            shared=True,
        )
        with self.assertRaisesRegex(ValueError, "客户简称"):
            self.review(doc, self.reviewer)
        detail = self.call("detail", self.admin, id=doc)
        self.assertEqual(detail["doc"]["state"], "草稿")
        self.assertTrue(any(item["kind"] == "客户简称" and item["snippet"] == "甲行" for item in detail.get("hits") or []))

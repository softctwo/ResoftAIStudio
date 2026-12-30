"""交付经验库共享前敏感扫描测试。全部使用合成数据。"""

import json
import tempfile
import unittest

from . import collaboration, knowledge, knowledge_screen
from . import workbench


class KnowledgeScreenTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.service = workbench.Workbench(tmp.name)
        self.addCleanup(self.service.workers.shutdown)
        self.project = self.service.new_project("合成共享组")["id"]

    def draft(self, **extra):
        return dict(
            kind="解决方案",
            title="合成共享条目",
            area="合成模块",
            context="合成场景说明",
            solution="合成处理步骤",
            acceptance="合成验收标准",
            status="已发布",
            confirmed=True,
        ) | extra

    def test_preview_lists_spaced_id_and_grouped_account(self):
        with self.service.db() as db:
            preview = knowledge_screen.preview(
                db,
                self.project,
                self.draft(context="合成证件 110101 19900101 123X，账号 6222 0212 3456 7890"),
                knowledge.SENSITIVE,
            )
        kinds = {item["kind"] for item in preview["hits"]}
        self.assertIn("分隔证件号", kinds)
        self.assertIn("账号片段", kinds)
        self.assertTrue(any("11010119900101123X" in item["snippet"] or "110101" in item["snippet"] for item in preview["hits"]))
        with self.service.db() as db:
            paired = knowledge_screen.preview(
                db,
                self.project,
                self.draft(context="合成证件 110101 19900101 1234\n合成证件 110101 19900101 5678"),
                knowledge.SENSITIVE,
            )
        snippets = {item["snippet"] for item in paired["hits"] if item["kind"] == "分隔证件号"}
        self.assertEqual(snippets, {"110101199001011234", "110101199001015678"})

    def test_custom_word_blocks_publish_until_reasoned_override(self):
        with self.service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            knowledge_screen.save_words(db, self.project, ["合成客户甲"])
        body = self.draft(solution="请勿写入合成客户甲的内部称呼")
        with self.assertRaisesRegex(ValueError, "禁止词"):
            knowledge.handle(self.service, dict(project=self.project, op="publish") | body)
        published = knowledge.handle(
            self.service,
            dict(project=self.project, op="publish", screenExempt=True, screenReason="合成分部代称，不是客户简称")
            | body,
        )
        self.assertTrue(any(item["title"] == "合成共享条目" for item in published))
        with self.service.db() as db:
            row = db.execute(
                "SELECT actor,reason,hits FROM knowledge_screen_audits WHERE project=?",
                (self.project,),
            ).fetchone()
        self.assertIn("合成分部代称", row["reason"])
        self.assertIn("合成客户甲", row["hits"])
        with self.service.db() as db:
            preview = knowledge_screen.preview(db, self.project, body, knowledge.SENSITIVE)
        self.assertTrue(any(item["kind"] == "禁止词" and item["snippet"] == "合成客户甲" for item in preview["hits"]))

    def test_hard_secret_cannot_be_overridden(self):
        body = self.draft(context="password=synthetic-secret")
        with self.assertRaisesRegex(ValueError, "password=synthetic-secret"):
            knowledge.handle(
                self.service,
                dict(project=self.project, op="publish", screenExempt=True, screenReason="合成误报说明") | body,
            )

    def test_team_submit_preview_and_override_are_kept_for_review(self):
        with self.service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            knowledge_screen.save_words(db, self.project, ["合成客户甲"])
        preview = collaboration.handle(
            self.service,
            dict(project=self.project, op="submit", preview=True) | self.draft(title="合成客户甲方案"),
        )
        self.assertTrue(any(item["kind"] == "禁止词" for item in preview["hits"]))
        submitted = collaboration.handle(
            self.service,
            dict(
                project=self.project,
                op="submit",
                actor="合成提交人",
                screenExempt=True,
                screenReason="合成条目名称沿用演练标题",
            )
            | self.draft(title="合成客户甲方案"),
        )
        self.assertTrue(submitted["id"])
        published = collaboration.handle(
            self.service,
            dict(
                project=self.project,
                op="resolve",
                id=submitted["id"],
                decision="发布",
                confirmed=True,
                comment="合成复核已核对手工放行理由",
                actor="合成复核人",
            ),
        )
        self.assertTrue(published["item"])
        with self.service.db() as db:
            count = db.execute(
                "SELECT COUNT(*) FROM knowledge_screen_audits WHERE project=?",
                (self.project,),
            ).fetchone()[0]
        self.assertGreaterEqual(count, 1)

    def test_calendar_date_is_not_treated_as_account_fragment(self):
        with self.service.db() as db:
            preview = knowledge_screen.preview(
                db,
                self.project,
                self.draft(context="合成核对日期 2026-12-30"),
                knowledge.SENSITIVE,
            )
        self.assertFalse(any(item["kind"] == "账号片段" for item in preview["hits"]))

    def test_custom_word_blocks_outward_screen(self):
        with self.service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            knowledge_screen.save_words(db, self.project, ["合成客户甲"])
            with self.assertRaisesRegex(ValueError, "禁止词"):
                knowledge.screen(db, "对外说明含合成客户甲", self.project)

    def test_preview_ignores_rules_unless_publishing_test_rules(self):
        hidden = self.draft(
            kind="解决方案",
            rules="id,field,check,arg,message\nR01,account_id,required,,password=synthetic-secret",
        )
        with self.service.db() as db:
            skipped = knowledge_screen.preview(db, self.project, hidden, knowledge.SENSITIVE)
            kept = knowledge_screen.preview(
                db, self.project, hidden | dict(kind="测试规则"), knowledge.SENSITIVE
            )
        self.assertFalse(skipped["hits"])
        self.assertTrue(any(item["hard"] for item in kept["hits"]))

    def test_preview_lists_synthetic_alias_account_tail_and_address(self):
        with self.service.db() as db:
            preview = knowledge_screen.preview(
                db,
                self.project,
                self.draft(
                    context="客户简称：合成客户甲。账号后四位 7890。地址：合成省合成市合成区合成路88号。"
                ),
                knowledge.SENSITIVE,
            )
        kinds = {item["kind"] for item in preview["hits"]}
        self.assertIn("客户简称", kinds)
        self.assertIn("账号后四位", kinds)
        self.assertIn("中文地址", kinds)
        self.assertTrue(any(item["snippet"] == "合成客户甲" for item in preview["hits"]))
        self.assertTrue(any("7890" in item["snippet"] for item in preview["hits"] if item["kind"] == "账号后四位"))
        self.assertTrue(any("合成路88号" in item["snippet"] for item in preview["hits"] if item["kind"] == "中文地址"))

    def test_plain_four_digits_are_not_account_tails(self):
        with self.service.db() as db:
            preview = knowledge_screen.preview(
                db,
                self.project,
                self.draft(context="合成批次共 7890 笔，报告日 2026-12-30"),
                knowledge.SENSITIVE,
            )
        self.assertFalse(any(item["kind"] == "账号后四位" for item in preview["hits"]))

    def test_registered_customer_system_blocks_until_reasoned_override(self):
        with self.service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT INTO customer_versions(
                    id,project,system,system_key,version,parent,created,actor,note,digest,config,summary
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "cust-synth-1",
                    self.project,
                    "合成客户甲",
                    "合成客户甲",
                    1,
                    "",
                    1,
                    "合成登记人",
                    "合成字典",
                    "0" * 64,
                    "{}",
                    "{}",
                ),
            )
        body = self.draft(solution="请按合成客户甲的内部作业说明处理")
        with self.service.db() as db:
            preview = knowledge_screen.preview(db, self.project, body, knowledge.SENSITIVE)
        self.assertTrue(any(item["kind"] == "客户简称" and item["snippet"] == "合成客户甲" for item in preview["hits"]))
        with self.assertRaisesRegex(ValueError, "客户简称"):
            knowledge.handle(self.service, dict(project=self.project, op="publish") | body)
        published = knowledge.handle(
            self.service,
            dict(project=self.project, op="publish", screenExempt=True, screenReason="合成分部代称，不是对外客户简称")
            | body,
        )
        self.assertTrue(any(item["title"] == "合成共享条目" for item in published))

    def test_registered_two_character_customer_system_is_screened(self):
        with self.service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT INTO customer_versions(
                    id,project,system,system_key,version,parent,created,actor,note,digest,config,summary
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "cust-synth-2",
                    self.project,
                    "甲行",
                    "甲行",
                    1,
                    "",
                    1,
                    "合成登记人",
                    "合成字典",
                    "0" * 64,
                    "{}",
                    "{}",
                ),
            )
        body = self.draft(solution="按甲行内部要求处理")
        with self.service.db() as db:
            preview = knowledge_screen.preview(db, self.project, body, knowledge.SENSITIVE)
        self.assertTrue(any(item["kind"] == "客户简称" and item["snippet"] == "甲行" for item in preview["hits"]))
        with self.assertRaisesRegex(ValueError, "客户简称"):
            knowledge.handle(self.service, dict(project=self.project, op="publish") | body)

    def test_registered_two_character_institution_is_screened(self):
        with self.service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT INTO atlas_docs(
                    id,project,space,kind,series,revision,previous,actor,member,created,
                    state,version,published,reviewer,title,filename,sha,bytes,stamp,metadata,summary,demo
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "atlas-synth-1",
                    self.project,
                    self.project,
                    "dictionary",
                    "series-synth-1",
                    1,
                    "",
                    "合成登记人",
                    "e",
                    1,
                    "草稿",
                    1,
                    0,
                    "",
                    "合成字典",
                    "合成字典.xlsx",
                    "0" * 64,
                    1,
                    "stamp-synth-1",
                    json.dumps({"institution": "甲行"}, ensure_ascii=False),
                    "",
                    0,
                ),
            )
        body = self.draft(solution="按甲行内部要求处理")
        with self.service.db() as db:
            preview = knowledge_screen.preview(db, self.project, body, knowledge.SENSITIVE)
        self.assertTrue(any(item["kind"] == "客户简称" and item["snippet"] == "甲行" for item in preview["hits"]))
        with self.assertRaisesRegex(ValueError, "客户简称"):
            knowledge.handle(self.service, dict(project=self.project, op="publish") | body)

    def test_single_character_registered_name_is_ignored(self):
        with self.service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT INTO customer_versions(
                    id,project,system,system_key,version,parent,created,actor,note,digest,config,summary
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "cust-synth-3",
                    self.project,
                    "甲",
                    "甲",
                    1,
                    "",
                    1,
                    "合成登记人",
                    "合成字典",
                    "0" * 64,
                    "{}",
                    "{}",
                ),
            )
            preview = knowledge_screen.preview(
                db, self.project, self.draft(solution="按甲内部要求处理"), knowledge.SENSITIVE
            )
        self.assertFalse(any(item["kind"] == "客户简称" and item["snippet"] == "甲" for item in preview["hits"]))

    def test_alias_tail_and_address_enter_review_queue_until_override(self):
        body = self.draft(context="客户简称：合成客户甲。尾号7890。合成省合成市合成区合成路88号。")
        with self.assertRaisesRegex(ValueError, "客户简称|账号后四位|中文地址"):
            knowledge.handle(self.service, dict(project=self.project, op="publish") | body)
        published = knowledge.handle(
            self.service,
            dict(project=self.project, op="publish", screenExempt=True, screenReason="合成演练字段，已人工核对可共享")
            | body,
        )
        self.assertTrue(any(item["title"] == "合成共享条目" for item in published))

"""Private verified evidence to portable generic product scenarios."""

import json
import unittest
from unittest.mock import patch

from . import collaboration, knowledge, reuse_patterns, team, test_delta_parts, delta_review


def verified(t):
    args, cfg = t.mixed()
    args["form"].update(owner="私有实施部门", finding="单据流水 HJ884 追到未共享实体", title="特定客户案例")
    row = t.send(args, t.maker)
    approved = t.sign("approve", row, t.reviewer, receipt="内部专项凭据 P-84")
    good = t.start(cfg("A,102,CNY\nB,106,CNY", "A,102.00,CNY\nB,106.00,CNY"))
    r = t.sign("verify", approved, t.reviewer, retest=good["id"], sha=good["sha"], receipt="更正凭据 QA-82")
    return t.req(r)


class Reuse(unittest.TestCase):
    def setUp(self):
        t = self.t = test_delta_parts.Flow()
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.req = verified(t)

    def draft(self, cause="系统加工逻辑", kind="产品需求", **extras):
        body = self.req | dict(cause=cause, kind=kind) | extras
        v = self.t.op("reuseDraft", self.t.maker, **body)
        return v, body | dict(token=v["token"], confirmed=True)

    def resolve(self, key, who, decision="发布"):
        return collaboration.handle(
            self.t.s,
            dict(
                op="resolve",
                decision=decision,
                comment="已核对范围",
                confirmed=True,
                id=key,
                project=self.t.p,
            ),
            who,
        )

    def test_mixed_links_only_current_checked_rows_and_no_raw_customer_text(self):
        t = self.t
        plan = t.op("reusePlan", t.maker, **self.req)
        self.assertEqual(len(plan["topics"]), 4)
        topics = {r["cause"]: r for r in plan["topics"]}
        self.assertNotEqual(topics["手工台账缺口"]["refs"], topics["历史报送差错"]["refs"])
        self.assertIn("mandatory", topics["人工调整"]["checks"])
        self.assertIn("compound", topics["人工调整"]["checks"])
        self.assertNotIn("compound", topics["手工台账缺口"]["checks"])
        draft, body = self.draft()
        self.assertIn("加工偏差", draft["content"]["title"])
        self.assertIn("合成用例", draft["content"]["solution"])
        submitted = t.op("reusePublish", t.maker, **body, queue=False)
        self.assertNotIn("item", submitted)
        self.assertFalse(knowledge.handle(t.s, dict(project=t.q)))
        with self.assertRaisesRegex(ValueError, "复核"):
            t.op("reusePublish", t.maker, **body)
        with self.assertRaisesRegex(ValueError, "另一位"):
            self.resolve(submitted["pending"], t.maker)
        reply = self.resolve(submitted["pending"], t.reviewer)
        self.assertTrue(reply["item"])
        public = knowledge.handle(t.s, dict(project=t.q))[0]
        local = knowledge.handle(t.s, dict(project=t.p))[0]
        self.assertEqual(local["investigations"][0]["report"], self.req["id"])
        self.assertEqual(public["id"], reply["item"])
        self.assertNotIn("investigations", public)
        payload = json.dumps(public, ensure_ascii=False)
        for private in (
            "私有实施",
            "HJ884",
            "特定客户案例",
            "P-84",
            "QA-82",
            "A,102",
            "CNY",
            "T-07",
            "L-04",
            self.req["id"],
            self.req["digest"],
            t.p,
        ):
            self.assertNotIn(private, payload)
        with t.s.db() as db:
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM product_signals WHERE project=? AND ticket=''", (t.p,)
                ).fetchone()[0],
                1,
            )
        with self.assertRaisesRegex(ValueError, "已有"):
            t.op("reusePublish", t.maker, **body)

    def test_stale_tamper_and_authorization(self):
        t = self.t
        v, body = self.draft()
        for k in ("reusePlan", "reuseDraft", "reusePublish", "reuseLink"):
            with self.assertRaises(team.Denied):
                t.op(k, t.guest, **body)
        for error in [
            dict(token="bad"),
            dict(kind="测试规则"),
            dict(cause="源数据质量"),
            dict(checks=["rollup"]),
            dict(confirmed=False),
            dict(version=1),
            dict(project=t.q),
            dict(checks=["compound", "compound"]),
        ]:
            with self.subTest(change=error), self.assertRaises(ValueError):
                t.op("reusePublish", **(body | error))
        item = t.op("reusePublish", t.maker, **body)
        inbox = collaboration.handle(t.s, dict(op="inbox", project=t.p), t.maker)[0]
        ref = inbox["draft"]["investigation"]
        for change in (
            dict(title="客户名 T-001"),
            dict(investigation=ref | dict(cause="人工调整")),
            dict(investigation=ref | dict(extra="private")),
        ):
            with self.assertRaises(ValueError):
                collaboration.handle(
                    t.s, dict(op="submit", confirmed=True, project=t.p) | inbox["draft"] | change, t.maker
                )
        self.resolve(item["pending"], t.reviewer, "退回")
        retried = t.op("reusePublish", **body)
        self.assertEqual(retried["mode"], "已发布")

    def test_model_only_receives_allowed_vocabulary_and_cannot_create_new_topic(self):
        t = self.t
        with patch("server.local_model._generate", return_value=dict(first="人工调整")) as generate:
            result = t.op("reusePlan", t.maker, **self.req, model=True)
            self.assertEqual(result["guide"]["first"], "人工调整")
            values = generate.call_args.args[1]["可复用核查场景"]
            self.assertEqual(set(values), set(r["cause"] for r in result["topics"]))
            self.assertTrue(
                all(
                    v in {s[0] for s in reuse_patterns.EXTRAS.values()}
                    for names in values.values()
                    for v in names
                )
            )
        with patch("server.local_model._generate", return_value=dict(first="错误推断")):
            result = t.op("reusePlan", t.maker, **self.req, model=True)
            self.assertTrue(result["guide"]["warning"])
            self.assertNotIn("错误推断", str(result))

    def test_catalog_screen_and_no_direct_publish_before_verification(self):
        t = self.t
        self.assertEqual(set(reuse_patterns.PATTERNS), set(delta_review.CAUSES))
        with t.s.db() as db:
            for cause in reuse_patterns.PATTERNS:
                for kind in ("产品需求", "解决方案"):
                    data = reuse_patterns.content(cause, kind, list(reuse_patterns.EXTRAS))
                    knowledge.validate(db, t.p, data | dict(confirmed=True))
        r = t.op("save", t.maker, **t.work())
        with self.assertRaisesRegex(ValueError, "验证"):
            t.op("reusePlan", t.maker, **t.req(r))

    # Existing knowledge carries the reusable text; the new project owns only its own source pointer.
    def test_link_existing_external_demand_pins_version_and_source_only_in_participating_project(self):
        t = self.t
        draft, body = self.draft()
        # Create four close variants first to ensure an exact item remains visible in the shortlist.
        for n in range(4):
            knowledge.handle(
                t.s,
                draft["content"]
                | dict(project=t.q, confirmed=True, op="publish", acceptance=f"验收变体 {n}"),
            )
        approved = knowledge.handle(t.s, draft["content"] | dict(project=t.q, confirmed=True, op="publish"))[
            0
        ]
        proposed, body = self.draft()
        match = proposed["candidates"][0]
        self.assertTrue(match["exact"])
        self.assertEqual(match["id"], approved["id"])
        with self.assertRaisesRegex(ValueError, "相同"):
            t.op("reusePublish", t.maker, **body)
        with self.assertRaisesRegex(ValueError, "更新"):
            t.op("reuseLink", t.maker, **body, item=match["id"], edition=0)
        r = t.op("reuseLink", t.maker, **body, item=match["id"], edition=1)
        self.assertEqual(r["mode"], "已关联")
        self.assertEqual(t.op("reusePlan", **self.req)["topics"][0]["links"][0]["item"], r["item"])
        with self.assertRaisesRegex(ValueError, "已有"):
            t.op("reuseLink", t.maker, **body, item=match["id"], edition=1)
        for project in (t.p, t.q):
            product = next(
                v
                for v in collaboration.handle(t.s, dict(project=project, op="products"))["items"]
                if v["id"] == r["item"]
            )
            self.assertEqual(product["projects"], 2)
            self.assertEqual("investigations" in product, project == t.p)
            self.assertEqual(product["tickets"], [])
            if project == t.q:
                self.assertNotIn(self.req["id"], json.dumps(product))
        with t.s.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM knowledge").fetchone()[0], 5)
            self.assertEqual(
                tuple(db.execute("SELECT cause,edition,method FROM delta_publications").fetchone()),
                ("系统加工逻辑", 1, "关联"),
            )

    def test_unconfirmed_or_mixed_topic_checklist_is_rejected(self):
        t = self.t
        v, body = self.draft("人工调整", "解决方案", checks=["mandatory"])
        self.assertIn("独立审批", v["content"]["acceptance"])
        with self.assertRaises(ValueError):
            t.op("reusePublish", **(body | dict(checks=[])))
        saved = t.op("reusePublish", **body)
        other = knowledge.handle(t.s, dict(project=t.q))[0]
        self.assertEqual(saved["item"], other["id"])
        self.assertEqual(other["status"], "已发布")
        self.assertFalse(collaboration.handle(t.s, dict(project=t.p, op="products"))["items"])

    # The portable packet and the curated text must not include project evidence.
    def test_offline_exchange_removes_internal_investigation_and_keeps_examples(self):
        from .test_library_exchange import send
        from base64 import b64decode

        t = self.t
        v, body = self.draft()
        item = t.op("reusePublish", **body)
        packet = b64decode(send(t.s, t.p, dict(id=item["item"], version=1))).decode()
        for marker in (
            "investigation",
            "delta_publications",
            self.req["id"],
            self.req["digest"],
            "更正凭据",
            t.p,
            "私有实施",
            "HJ884",
            "QA-82",
        ):
            self.assertNotIn(marker, packet)
        self.assertIn(v["content"]["title"], packet)
        self.assertIn("合成用例", packet)

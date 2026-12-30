"""合成制度版本绑定与升版复核。测试只用明确标注为合成/示例的版本。"""

import unittest

from . import access, dossier_sources, dossiers, regime, regime_pack
from .test_cross import Cross

# 合成示例版本，不对应任何真实制度名称、文号或版本号。
PACK_R1 = dict(
    catalog="synthetic-example",
    title="合成制度示例",
    source="合成制度示例",
    version="示例-R1",
    versionDate="2026-01-15",
)
PACK_R2 = dict(
    catalog="synthetic-example",
    title="合成制度示例",
    source="合成制度示例",
    version="示例-R2",
    versionDate="2026-02-01",
)
PACK_R3 = dict(
    catalog="synthetic-example",
    title="合成制度示例",
    source="合成制度示例",
    version="示例-R3",
    versionDate="2026-03-01",
)


class CrossEdition(unittest.TestCase):
    def setUp(self):
        self.base = Cross("test_exact_sum_precision_signs_and_units")
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.service = self.base.service
        self.project = self.base.project

    def call(self, op, **data):
        return self.base.call(op, **data)

    def start(self, data, parent=""):
        return self.base.start(data, parent)

    def pair(self):
        return self.base.pair()

    def demo(self, n):
        return self.base.demo(n)

    def adopt(self, pack):
        body = dict(op="import", project=self.project, actor="张测试", pack=pack)
        access.guard(self.service, None, "/api/regime", body)
        return regime.handle(self.service, body)

    def bound(self, pack=PACK_R1):
        self.adopt(pack)
        return self.pair() | dict(edition=pack["catalog"])

    def cross_item(self):
        with self.service.db() as db:
            items = list(dossier_sources.inventory(db, self.project).values())
        return next(item for item in items if item["kind"] == "cross")

    def test_plan_binds_synthetic_edition(self):
        run = self.start(self.bound())
        edition = run["config"]["edition"]
        self.assertEqual(edition["catalog"], "synthetic-example")
        self.assertEqual(edition["version"], "示例-R1")
        self.assertEqual(edition["versionDate"], "2026-01-15")
        self.assertEqual(edition["title"], "合成制度示例")
        self.assertEqual(edition["source"], "合成制度示例")
        self.assertEqual(run["regime"]["state"], "已绑定")
        self.assertEqual(self.cross_item()["blocks"], [])

    def test_registered_catalog_requires_edition(self):
        self.adopt(PACK_R1)
        with self.assertRaisesRegex(ValueError, "制度版本"):
            self.call("check", **self.pair())

    def test_upgrade_marks_old_plan_pending_and_blocks_formal_delivery(self):
        run = self.start(self.bound())
        self.adopt(PACK_R2)
        detail = self.call("detail", id=run["id"])
        self.assertEqual(detail["regime"]["state"], "待复核")
        self.assertIn("示例-R1", detail["regime"]["message"])
        self.assertIn("示例-R2", detail["regime"]["message"])
        self.assertIn("待复核", detail["regime"]["message"])
        item = self.cross_item()
        self.assertTrue(any("待复核" in block for block in item["blocks"]))
        listed = self.call("runs")[0]
        self.assertEqual(listed["regime"]["state"], "待复核")

    def test_unreviewed_stale_plan_cannot_enter_client_dossier(self):
        self.start(self.bound())
        self.adopt(PACK_R2)
        item = self.cross_item()
        with self.service.db() as db:
            outline = dossiers._outline(
                "测试交付",
                [item],
                dict(high=0, open=0, unassigned=0),
            )
        self.assertTrue(any("待复核" in block for block in outline["blocks"]))

    def test_review_clears_pending_until_next_upgrade(self):
        run = self.start(self.bound())
        self.adopt(PACK_R2)
        current = self.call("detail", id=run["id"])["regime"]["current"]
        reviewed = self.call(
            "reviewEdition",
            id=run["id"],
            confirmed=True,
            note="已按合成制度示例的示例-R2 核对原计划规则仍适用",
            actor="张测试",
            edition=current,
        )
        self.assertEqual(reviewed["regime"]["state"], "已复核")
        self.assertFalse(any("待复核" in block for block in self.cross_item()["blocks"]))
        self.adopt(PACK_R3)
        again = self.call("detail", id=run["id"])
        self.assertEqual(again["regime"]["state"], "待复核")
        self.assertTrue(any("待复核" in block for block in self.cross_item()["blocks"]))

    def test_retest_binds_current_synthetic_edition(self):
        first = self.start(self.bound())
        self.adopt(PACK_R2)
        second = self.start(self.pair() | dict(edition="synthetic-example"), first["id"])
        self.assertEqual(second["config"]["edition"]["version"], "示例-R2")
        self.assertEqual(second["regime"]["state"], "已绑定")
        self.assertEqual(self.call("detail", id=first["id"])["regime"]["state"], "待复核")
        self.assertEqual(self.cross_item()["id"], second["id"])
        self.assertFalse(any("待复核" in block for block in self.cross_item()["blocks"]))

    def test_demo_binds_synthetic_exercise_edition(self):
        run = self.start(self.demo(1))
        edition = run["config"]["edition"]
        self.assertIn("合成", edition["title"])
        self.assertIn("演练", edition["version"])
        self.assertEqual(run["regime"]["state"], "已绑定")
        again = self.start(self.demo(2) | dict(edition=edition["catalog"]), run["id"])
        self.assertEqual(again["config"]["edition"]["catalog"], "synthetic-exercise")
        self.assertEqual(again["regime"]["state"], "已绑定")

    def test_unbound_plan_cannot_enter_formal_delivery(self):
        self.start(self.pair())
        item = self.cross_item()
        self.assertTrue(any("未绑定制度版本" in block for block in item["blocks"]))

    def test_sample_edition_cannot_enter_formal_delivery(self):
        with self.service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            regime_pack.mark_sample(
                db,
                self.project,
                "synthetic-example",
                "合成制度示例",
                "合成制度示例",
                "示例-样板",
            )
        run = self.start(self.pair() | dict(edition="synthetic-example"))
        self.assertEqual(run["config"]["edition"]["status"], "sample")
        self.assertTrue(any("示例" in block for block in self.cross_item()["blocks"]))
        with self.service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            regime_pack.mark_sample(
                db,
                self.project,
                "synthetic-example",
                "合成制度示例",
                "合成制度示例",
                "示例-样板-2",
            )
        self.assertEqual(self.call("detail", id=run["id"])["regime"]["state"], "待复核")
        current = self.call("detail", id=run["id"])["regime"]["current"]
        reviewed = self.call(
            "reviewEdition",
            id=run["id"],
            confirmed=True,
            note="已按合成制度示例的示例-样板-2 核对原计划规则仍适用",
            actor="张测试",
            edition=current,
        )
        self.assertEqual(reviewed["regime"]["state"], "示例")
        self.assertTrue(any("示例" in block for block in self.cross_item()["blocks"]))

    def test_review_rejects_edition_changed_after_display(self):
        run = self.start(self.bound())
        self.adopt(PACK_R2)
        shown = self.call("detail", id=run["id"])["regime"]["current"]
        self.adopt(PACK_R3)
        with self.assertRaisesRegex(ValueError, "制度版本已变化"):
            self.call(
                "reviewEdition",
                id=run["id"],
                confirmed=True,
                note="已按合成制度示例的示例-R2 核对原计划规则仍适用",
                actor="张测试",
                edition=shown,
            )
        self.assertEqual(self.call("detail", id=run["id"])["regime"]["state"], "待复核")
        self.assertTrue(any("待复核" in block for block in self.cross_item()["blocks"]))

    def test_delivery_fingerprint_tracks_edition_review(self):
        run = self.start(self.bound())
        bound = self.cross_item()["digest"]
        self.adopt(PACK_R2)
        stale = self.cross_item()["digest"]
        self.assertNotEqual(bound, stale)
        current = self.call("detail", id=run["id"])["regime"]["current"]
        self.call(
            "reviewEdition",
            id=run["id"],
            confirmed=True,
            note="已按合成制度示例的示例-R2 核对原计划规则仍适用",
            actor="张测试",
            edition=current,
        )
        reviewed = self.cross_item()["digest"]
        self.assertNotEqual(stale, reviewed)
        self.assertFalse(any("待复核" in block for block in self.cross_item()["blocks"]))

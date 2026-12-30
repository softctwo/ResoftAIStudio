"""G01 演示、报表比对与跨表勾稽分开标注。测试只用合成数据和示例版本。"""

import unittest

from . import access, dossier_sources, dossiers, g01_entry, quality_evidence, regime, regime_pack, test_batches, test_cross
from .test_cross_edition import PACK_R1, PACK_R2


def g01_plan():
    plan = test_cross.simple()
    plan["name"] = "示例 G01 合成勾稽"
    plan["sources"][0]["name"] = "示例 G01 资产"
    plan["sources"][1]["name"] = "示例 总账对照"
    return plan


class G01Entry(unittest.TestCase):
    def setUp(self):
        self.base = test_cross.Cross("test_exact_sum_precision_signs_and_units")
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.service = self.base.service
        self.project = self.base.project

    def listing(self):
        return dossiers.handle(
            self.service, dict(op="index", project=self.project, actor="张测试"), None
        )

    def status(self):
        with self.service.db() as db:
            return g01_entry.status(self.service, db, self.project)

    def adopt(self, pack=PACK_R1):
        body = dict(op="import", project=self.project, actor="张测试", pack=pack)
        access.guard(self.service, None, "/api/regime", body)
        return regime.handle(self.service, body)

    def start_g01(self, pack=PACK_R1):
        self.adopt(pack)
        return self.base.start(self.base.pair(plan=g01_plan()) | dict(edition=pack["catalog"]))

    def test_source_name_detects_g01_token_only(self):
        self.assertTrue(g01_entry.covers_g01(g01_plan()))
        self.assertFalse(g01_entry.covers_g01(test_cross.simple()))
        other = test_cross.simple()
        other["sources"][0]["name"] = "示例 G010001 明细"
        self.assertFalse(g01_entry.covers_g01(other))

    def test_empty_project_does_not_claim_g01_verified(self):
        info = self.status()
        self.assertFalse(info["verified"])
        self.assertNotEqual(info["label"], "G01 一致性已核对")
        listed = self.listing()
        self.assertFalse(listed["g01"]["verified"])
        self.assertNotIn("G01 一致性已核对", listed["g01"]["label"])

    def test_sandbox_release_does_not_claim_g01_verified(self):
        with self.service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT INTO tasks(id,project,kind,title,status,created,prompt,payload,result)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                ("g01-sandbox", self.project, "deploy", "sandbox", "done", 1, "", "{}", "{}"),
            )
            db.execute(
                """INSERT INTO release_jobs(id,project,mode,target,version,action,created,updated,actor,
                   requester,state,summary,plan) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "g01-sandbox",
                    self.project,
                    "local",
                    "sandbox",
                    "1.0.0",
                    "发布",
                    1,
                    1,
                    "张测试",
                    "",
                    "verified",
                    "",
                    "{}",
                ),
            )
        info = self.status()
        self.assertFalse(info["verified"])
        self.assertNotEqual(self.listing()["g01"]["label"], "G01 一致性已核对")
        with self.service.db() as db:
            items = list(dossier_sources.inventory(db, self.project).values())
        self.assertTrue(any(item["kind"] == "release" for item in items))

    def test_report_compare_plan_does_not_claim_g01_verified(self):
        self.adopt()
        run = self.base.start(self.base.pair() | dict(edition="synthetic-example"))
        self.assertEqual(run["issues"], 0)
        self.assertFalse(self.status()["verified"])
        self.assertNotEqual(self.listing()["g01"]["label"], "G01 一致性已核对")

    def test_failed_g01_plan_does_not_claim_verified(self):
        self.adopt()
        run = self.base.start(
            self.base.pair(test_cross.A1.replace("0.30", "0.40"), test_cross.B1, plan=g01_plan())
            | dict(edition="synthetic-example")
        )
        self.assertGreater(run["issues"], 0)
        self.assertFalse(self.status()["verified"])
        self.assertNotEqual(self.listing()["g01"]["label"], "G01 一致性已核对")

    def test_missing_evidence_does_not_claim_verified(self):
        run = self.start_g01()
        with self.service.db() as db:
            row = db.execute("SELECT * FROM quality_runs WHERE id=?", (run["id"],)).fetchone()
            path = quality_evidence.path_for(self.service, row)
        path.unlink()
        info = self.status()
        self.assertFalse(info["verified"])
        self.assertNotEqual(self.listing()["g01"]["label"], "G01 一致性已核对")

    def test_passing_g01_cross_plan_marks_delivery_verified(self):
        run = self.start_g01()
        self.assertEqual(run["issues"], 0)
        info = self.status()
        self.assertTrue(info["verified"])
        self.assertEqual(info["label"], "G01 一致性已核对")
        self.assertEqual(info["run"], run["id"])
        listed = self.listing()["g01"]
        self.assertTrue(listed["verified"])
        self.assertEqual(listed["label"], "G01 一致性已核对")

    def test_stale_g01_plan_clears_verified_label(self):
        run = self.start_g01()
        self.adopt(PACK_R2)
        info = self.status()
        self.assertFalse(info["verified"])
        self.assertNotEqual(self.listing()["g01"]["label"], "G01 一致性已核对")
        current = self.base.call("detail", id=run["id"])["regime"]["current"]
        self.base.call(
            "reviewEdition",
            id=run["id"],
            confirmed=True,
            note="已按合成制度示例的示例-R2 核对原计划规则仍适用",
            actor="张测试",
            edition=current,
        )
        restored = self.status()
        self.assertTrue(restored["verified"])
        self.assertEqual(self.listing()["g01"]["label"], "G01 一致性已核对")

    def test_batch_compare_named_g01_does_not_claim_verified(self):
        batch = test_batches.BatchTests("test_manual_reuse_retains_synthetic_flag")
        batch.setUp()
        self.addCleanup(batch.doCleanups)
        batch.start(batch.config("A,1\n", "A,1\n", name="合成 G01 初始化与历史报送比对"))
        with batch.s.db() as db:
            info = g01_entry.status(batch.s, db, batch.p)
        self.assertFalse(info["verified"])
        self.assertNotEqual(info["label"], "G01 一致性已核对")

    def test_sample_g01_plan_does_not_claim_verified(self):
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
        run = self.base.start(self.base.pair(plan=g01_plan()) | dict(edition="synthetic-example"))
        self.assertEqual(run["issues"], 0)
        self.assertFalse(self.status()["verified"])
        self.assertNotEqual(self.listing()["g01"]["label"], "G01 一致性已核对")

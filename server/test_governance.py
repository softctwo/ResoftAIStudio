"""治理门禁：非正式口径、独立复核和外部模型默认关闭。全部使用合成数据。作者：张彦龙"""

import base64
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import mapping_excel, model_hub, regime, regime_pack, requirements, rulebooks, workbench
from . import test_rulebooks


class CatalogGate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.service = workbench.Workbench(tmp.name)
        self.addCleanup(self.service.workers.shutdown)
        self.project = self.service.new_project("口径治理组")["id"]

    def run_op(self, op, **args):
        return regime.handle(self.service, dict(project=self.project, op=op) | args)

    def test_builtin_catalog_is_labeled_sample(self):
        index = self.run_op("index")
        self.assertEqual(index["label"], "示例/非正式口径")
        self.assertTrue(index["sample"])
        self.assertTrue(all(item["label"] == "示例/非正式口径" for item in index["items"]))
        table = self.run_op("table", catalog="ybt-2.0", table="T_1_1")
        self.assertEqual(table["label"], "机构信息")
        self.assertEqual(table["sampleLabel"], "示例/非正式口径")
        journey = self.run_op("journey")
        self.assertEqual(journey["label"], "示例/非正式口径")

    def test_exports_carry_sample_label(self):
        download = self.run_op("download", kind="mapping", catalog="ybt-2.0", tables=["T_1_1"])
        with download.stream:
            raw = download.stream.read()
        book = mapping_excel.read_workbook("mapping.xlsx", base64.b64encode(raw).decode())
        text = "\n".join(cell for sheet in book["sheets"] for row in sheet["rows"] for cell in row)
        self.assertIn("示例/非正式口径", text)

    def test_official_pack_requires_source_and_date_and_unblocks_publish(self):
        self.run_op("download", kind="standard", catalog="ybt-2.0", tables=["T_1_1"])
        with self.service.db() as db:
            self.assertEqual(regime_pack.current(db, self.project)["status"], "sample")
            with self.assertRaisesRegex(ValueError, "示例/非正式口径"):
                regime_pack.require_replaced(db, self.project)
        with self.assertRaisesRegex(ValueError, "来源"):
            self.run_op("import", pack=dict(title="缺来源", versionDate="2026-06-30"))
        with self.assertRaisesRegex(ValueError, "版本日期"):
            self.run_op("import", pack=dict(title="缺日期", source="合成正式口径"))
        with self.assertRaisesRegex(ValueError, "YYYY-MM-DD"):
            self.run_op(
                "import",
                pack=dict(title="坏日期", source="合成正式口径", versionDate="2026-99-99", catalog="ybt-2.0"),
            )
        adopted = self.run_op(
            "import",
            pack=dict(
                title="合成正式口径",
                source="项目组确认的合成口径",
                versionDate="2026-06-30",
                catalog="ybt-2.0",
                version="2.0.1",
            ),
        )
        self.assertEqual(adopted["status"], "official")
        self.assertEqual(adopted["source"], "项目组确认的合成口径")
        self.assertEqual(adopted["versionDate"], "2026-06-30")
        with self.service.db() as db:
            self.assertEqual(regime_pack.require_replaced(db, self.project)["status"], "official")

    def test_failed_download_does_not_mark_sample(self):
        with self.assertRaisesRegex(ValueError, "口径表"):
            self.run_op("download", kind="standard", catalog="ybt-2.0", tables=["T_MISSING"])
        with self.service.db() as db:
            self.assertEqual(regime_pack.current(db, self.project)["status"], "unused")

    def test_other_catalog_sample_still_blocks_after_partial_official_import(self):
        self.run_op("download", kind="standard", catalog="ybt-2.0", tables=["T_1_1"])
        self.run_op(
            "import",
            pack=dict(
                title="合成正式口径",
                source="项目组确认的合成口径",
                versionDate="2026-06-30",
                catalog="ybt-2.0",
                version="2.0.1",
            ),
        )
        self.run_op("download", kind="standard", catalog="trusted-2.0", tables=["T_CD_LEDGER_DATA"])
        with self.service.db() as db:
            state = regime_pack.current(db, self.project)
            self.assertEqual(state["status"], "sample")
            with self.assertRaisesRegex(ValueError, "示例/非正式口径"):
                regime_pack.require_replaced(db, self.project)


class ReviewGate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.service = workbench.Workbench(tmp.name)
        self.addCleanup(self.service.workers.shutdown)
        self.project = "huadong"

    def test_requirement_cannot_self_review_without_exemption(self):
        docs = requirements.handle(self.service, dict(op="index", project=self.project))
        item = requirements.handle(
            self.service, dict(op="matrix", project=self.project, asset=docs["items"][0]["id"])
        )["items"][0]
        detail = requirements.handle(
            self.service,
            dict(op="detail", project=self.project, id=item["id"], actor="顾问甲"),
        )
        fields = detail["details"] | dict(
            owner="实施组",
            due="2026-12-30",
            category="不适用",
            conclusion="标题，无实施动作",
        )
        submitted = requirements.handle(
            self.service,
            dict(
                op="submit",
                project=self.project,
                id=item["id"],
                version=detail["version"],
                actor="顾问甲",
                confirmed=True,
                details=fields,
            ),
        )
        with self.assertRaisesRegex(ValueError, "自审自发"):
            requirements.handle(
                self.service,
                dict(
                    op="review",
                    project=self.project,
                    id=submitted["id"],
                    version=submitted["version"],
                    actor="顾问甲",
                    confirmed=True,
                    note="自行验收",
                ),
            )
        approved = requirements.handle(
            self.service,
            dict(
                op="review",
                project=self.project,
                id=submitted["id"],
                version=submitted["version"],
                actor="负责人",
                confirmed=True,
                note="独立核对标题条款",
            ),
        )
        self.assertEqual(approved["state"], "不适用")

    def test_requirement_exemption_keeps_audit(self):
        docs = requirements.handle(self.service, dict(op="index", project=self.project))
        item = requirements.handle(
            self.service, dict(op="matrix", project=self.project, asset=docs["items"][0]["id"])
        )["items"][1]
        detail = requirements.handle(self.service, dict(op="detail", project=self.project, id=item["id"]))
        fields = detail["details"] | dict(
            owner="实施组",
            due="2026-12-30",
            category="不适用",
            conclusion="标题，无实施动作",
        )
        submitted = requirements.handle(
            self.service,
            dict(
                op="submit",
                project=self.project,
                id=item["id"],
                version=detail["version"],
                actor="顾问甲",
                confirmed=True,
                details=fields,
            ),
        )
        approved = requirements.handle(
            self.service,
            dict(
                op="review",
                project=self.project,
                id=submitted["id"],
                version=submitted["version"],
                actor="顾问甲",
                confirmed=True,
                exempt=True,
                reason="单人值守且已书面说明",
                note="个人豁免验收",
            ),
        )
        self.assertEqual(approved["state"], "不适用")
        with self.service.db() as db:
            row = db.execute(
                "SELECT action,reason FROM review_audits WHERE project=? AND kind='requirement'",
                (self.project,),
            ).fetchone()
        self.assertEqual(row["action"], "豁免")
        self.assertIn("单人值守", row["reason"])


class RuleStandalone(test_rulebooks.Workflow):
    def test_standalone_submit_stays_pending_until_other_reviewer(self):
        body = self.base()
        row = rulebooks.handle(
            self.service,
            dict(op="submit", actor="实施人员", project=self.project) | self.confirmed(body),
        )
        self.assertEqual(row["state"], "待复核")
        with self.assertRaisesRegex(ValueError, "自审自发"):
            rulebooks.handle(
                self.service,
                dict(
                    op="approve",
                    actor="实施人员",
                    project=self.project,
                    id=row["id"],
                    digest=row["digest"],
                    confirmed=True,
                    note="自行发布",
                ),
            )
        approved = rulebooks.handle(
            self.service,
            dict(
                op="approve",
                actor="复核乙",
                project=self.project,
                id=row["id"],
                digest=row["digest"],
                confirmed=True,
                note="独立复核通过",
            ),
        )
        self.assertEqual(approved["state"], "已发布")
        self.assertEqual(approved["reviewer"], "复核乙")

    def test_approve_rechecks_sample_catalog_after_submit(self):
        body = self.base()
        row = rulebooks.handle(
            self.service,
            dict(op="submit", actor="实施人员", project=self.project) | self.confirmed(body),
        )
        self.assertEqual(row["state"], "待复核")
        regime.handle(
            self.service,
            dict(project=self.project, op="download", kind="standard", catalog="ybt-2.0", tables=["T_1_1"]),
        )
        with self.assertRaisesRegex(ValueError, "示例/非正式口径"):
            rulebooks.handle(
                self.service,
                dict(
                    op="approve",
                    actor="复核乙",
                    project=self.project,
                    id=row["id"],
                    digest=row["digest"],
                    confirmed=True,
                    note="独立复核通过",
                ),
            )


class ModelDefault(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(
            os.environ,
            {
                "RESOFT_DATA_DIR": self.temp.name,
                "RESOFT_KEYCHAIN": "memory",
                "RESOFT_MODEL_HUB": "1",
            },
        )
        env.start()
        self.addCleanup(env.stop)

    def test_new_install_disables_external_models(self):
        self.assertTrue(model_hub.load()["disable_external"])
        self.assertTrue(model_hub.snapshot()["disable_external"])

    def test_enable_external_requires_confirmation_and_writes_audit(self):
        with self.assertRaisesRegex(ValueError, "确认风险"):
            model_hub.handle({"op": "disableExternal", "disable": False})
        snap = model_hub.handle(
            {
                "op": "disableExternal",
                "disable": False,
                "confirmed": True,
                "reason": "联调环境临时对照外部接口",
                "actor": "管理员甲",
            }
        )
        self.assertFalse(snap["disable_external"])
        audit = Path(self.temp.name, "model-hub-audit.jsonl").read_text(encoding="utf-8")
        self.assertIn("打开外部模型", audit)
        self.assertIn("联调环境临时对照外部接口", audit)
        self.assertNotIn("sk-", audit)

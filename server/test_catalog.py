"""Synthetic metadata stays linked to the correct task, workbook and project."""

import json
import tempfile
import unittest

from server import blueprint, catalog, mapping_store, workbench


class CatalogTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.service = workbench.Workbench(root.name)
        self.addCleanup(self.service.workers.shutdown, wait=True)
        self.project = self.service.new_project("目录测试")["id"]
        self.payload = dict(
            document="字段 client_code 不得为空。",
            dictionary="field,type,label,nullable,table\ncust_id,TEXT,客户编号,否,CORE",
            mapping="source,target,type,transform,sourceTable,targetTable\ncust_id,client_code,TEXT,COPY,CORE,RPT",
        )

    def view(self):
        return catalog.handle(self.service, self.project)

    def submit(self, kind="metadata", **changes):
        payload = self.payload | changes
        key = self.service.submit(
            dict(project=self.project, title="业务口径核查", jobs=[dict(kind=kind, payload=payload)]),
            seed_time=1780011000,
        )[0]
        task = self.service.task(key, self.project)
        self.assertIn(task["status"], ("done", "waiting"), task["summary"])
        return key

    def test_metadata_reuse_update_and_retrieval_through_original_task(self):
        original = self.submit()
        self.submit(kind="policy")
        view = self.view()
        self.assertEqual(len(view["assets"]), 2)
        self.assertEqual({a["kind"] for a in view["assets"]}, {"metadata", "policy"})
        self.assertEqual({a["task"] for a in view["assets"]}, {original})
        self.assertEqual({a["version"] for a in view["assets"]}, {1})
        for row in view["fields"]:
            self.assertTrue(all(isinstance(v, str) for v in row.values()))
        self.assertIn("CORE.cust_id", view["fields"][1]["source"])
        self.assertNotIn(self.payload["document"], str(view))
        self.assertEqual(
            self.service.task(original, self.project)["payload"]["document"], self.payload["document"]
        )
        self.submit(dictionary=self.payload["dictionary"].replace("客户编号", "统一编号"))
        updated = self.view()
        self.assertEqual(len(updated["assets"]), 3)
        assets = [a for a in updated["assets"] if a["kind"] == "metadata"]
        self.assertEqual([a["version"] for a in assets], [2, 1])
        self.assertEqual(
            [f["name"] for f in updated["fields"] if f["table"] == "CORE"], ["统一编号", "客户编号"]
        )

    def test_workbook_fields_link_to_immutable_versions_and_ignore_unstructured_tabs(self):
        sheets = blueprint.sample()
        sheets.append(dict(name="附件", rows=[["真实值不应进入字段索引"]]))
        book = dict(name="合成测试.xlsx", sheets=sheets)
        mapping_store.save(self.service, self.project, book, 0, "初稿")
        mapping_store.save(self.service, self.project, book, 1, "复核")
        view = self.view()
        self.assertEqual([a["version"] for a in view["assets"]], [2, 1])
        self.assertEqual({a["kind"] for a in view["assets"]}, {"mapping"})
        self.assertNotIn("真实值不应进入字段索引", str(view))
        self.assertNotIn("担保客户评级是否", str(view))
        latest = view["assets"][0]
        fields = [f for f in view["fields"] if f["asset"] == latest["id"]]
        source = next(f for f in fields if f["field"] == "CUST_ID" and f["table"] == "T_CUST")
        self.assertIn("核心", source["source"])
        target = next(f for f in fields if f["field"] == "cust_id" and f["table"] == "RPT_CORP_CUST")
        self.assertEqual(target["nullable"], "否")
        self.assertIn("T_CUST.CUST_ID", target["source"])
        self.assertIn("T_GUARANTOR.CUST_ID", target["source"])
        self.assertEqual(mapping_store.load(self.service, self.project, latest["version"])["book"], book)

    def test_no_leakage_across_projects_or_sample_fallback(self):
        key = self.submit(kind="policy")
        other = self.service.new_project("隔离项目")["id"]
        with self.service.db() as db:
            catalog.register(db, other, key, "policy", self.payload)
        self.assertEqual(catalog.handle(self.service, other), {"assets": [], "fields": [], "notices": []})
        with self.assertRaises(ValueError):
            catalog.handle(self.service, "missing")
        payload = {f["key"]: f["value"] for f in workbench.templates()["policy"]}
        payload["document"] = "变更通知。"
        self.service.submit(
            dict(project=other, title="新通知", jobs=[dict(kind="policy", payload=payload)]),
            seed_time=1780011100,
        )
        result = catalog.handle(self.service, other)
        self.assertEqual([a["kind"] for a in result["assets"]], ["policy"])
        self.assertEqual(result["fields"], [])

    def test_backfill_before_upgrade_and_corrupt_rows_are_isolated(self):
        with self.service.db() as db:
            for key, kind, status, payload in (
                ("ok", "metadata", "waiting", json.dumps(self.payload)),
                ("oops", "policy", "done", "{"),
                ("unfinished", "policy", "failed", json.dumps({"document": "不能加入"})),
            ):
                db.execute(
                    "INSERT INTO tasks (id,project,kind,status,title,created,payload) VALUES (?,?,?,?,?,?,?)",
                    (key, self.project, kind, status, "任务", 1750000100, payload),
                )
            db.execute("INSERT INTO mapping_books VALUES(?,1,1750000100,'损坏','','bad')", (self.project,))
            catalog.backfill(db)
        first = self.view()
        self.assertEqual({a["task"] for a in first["assets"]}, {"ok"})
        self.assertEqual(len(first["fields"]), 2)
        with self.service.db() as db:
            catalog.backfill(db)
        self.assertEqual(first, self.view())

    def test_unfamiliar_workbook_has_an_asset_but_no_private_row_values(self):
        book = dict(name="未归类.xlsx", sheets=[dict(name="原始访谈", rows=[["说明", "敏感内容"]])])
        mapping_store.save(self.service, self.project, book, 0, "")
        self.assertEqual(self.view()["fields"], [])
        self.assertEqual(self.view()["assets"][0]["version"], 1)
        self.assertNotIn("敏感内容", json.dumps(self.view(), ensure_ascii=False))

"""Empty project defaults and reproducible in-project input reuse."""

import hashlib
import io
import json
import tempfile
import unittest

from . import blueprint, customer, intake, mapping_store, materials, workbench
from .test_customer import BASE, NEW, BIND

DOC = "第一条 余额应保留两位小数，账户标识不得为空。\n第二条 每月完成汇总复核。"


class ProjectInputTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.service = workbench.Workbench(d.name)
        self.addCleanup(self.service.workers.shutdown)
        self.p = self.service.new_project("本组")["id"]
        self.q = self.service.new_project("对照组")["id"]

    def csv(self, body):
        b = body.encode()
        return materials.store(self.service, self.p, "客户清单.csv", len(b), io.BytesIO(b))

    def load(self, kind="workbook", **opts):
        return intake.handle(
            self.service, dict(project=self.p, op="resolve", request=dict(kind=kind, **opts))
        )

    def book(self):
        mapping_store.save(self.service, self.p, dict(name="账表.xlsx", sheets=blueprint.sample()), 0, "首版")

    def source(self, text):
        body = dict(project=self.p, system="核心", columns=BIND, source={"id": self.csv(text)["id"]})
        preview = customer.handle(self.service, body | dict(op="preview"))
        return customer.handle(
            self.service,
            body
            | dict(
                op="save",
                actor="甲",
                confirmed=True,
                acceptRemoved=True,
                parent=preview["parent"],
                token=preview["token"],
            ),
        )["id"]

    def submit(self, kind, payload, assets=None):
        job = dict(kind=kind, payload=payload, assets=assets or {})
        return self.service.submit(dict(project=self.p, jobs=[job]))[0]

    def test_no_fictional_defaults_or_catalog_leaks(self):
        trial = workbench.templates("huadong")
        real = workbench.templates(self.p)
        self.assertEqual(trial, workbench.templates())
        for kind, fields in real.items():
            for f in fields:
                if f["key"] in intake.ASSET_KEYS or kind in ("ssh", "package"):
                    self.assertEqual(f["value"], "")
        task = self.submit("policy", dict(document=DOC))
        self.service.workers.shutdown()
        record = self.service.task(task, self.p)
        self.assertNotEqual(record["status"], "failed", record["summary"])
        self.assertEqual(record["payload"], dict(document=DOC, dictionary="", mapping=""))
        self.assertEqual(record["result"]["lineage"], [])
        self.assertIn("document_only", [t["code"] for t in record["result"]["warnings"]])
        with self.service.db() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM task_inputs WHERE task=?", (task,)).fetchone()[0], 0
            )

    def test_scope_and_manual_changes(self):
        self.book()
        key = self.source(BASE)
        options = dict(version=1, scene="S03")
        fallback = self.load(**options)
        self.assertIn("VARCHAR(32)", fallback["values"]["dictionary"])
        first = self.load(mode="customer", **options)
        self.assertEqual(first["request"]["editions"]["核心"], key)
        self.assertIn("VARCHAR(60)", first["values"]["dictionary"])
        self.assertEqual(first["summary"]["matched"], 6)
        self.source(NEW)
        current = self.load(mode="customer", **options)
        self.assertEqual(current["summary"]["matched"], 5)
        self.assertIn("gl_item", current["summary"]["missing"][0])
        # An old version remains usable if requested by its immutable id.
        assets = {k: first["request"] for k in first["values"]}
        with self.assertRaisesRegex(ValueError, "不一致"):
            self.submit("metadata", current["values"], assets)
        with self.assertRaises(ValueError):
            self.load(mode="customer", editions={"核心": "other"}, **options)
        t = self.submit("metadata", first["values"], assets)
        self.service.workers.shutdown()
        job = self.service.task(t, self.p)
        self.assertNotEqual(job["status"], "failed", job["summary"])
        self.assertEqual({x["field"]: x["sha"] for x in job["origins"]}, first["hashes"])
        self.assertEqual(job["result"]["coverage"]["dictionaryHits"], 6)
        self.assertEqual(job["result"]["clauses"], [])
        self.assertTrue(any(w["code"] == "type_mismatch" for w in job["result"]["warnings"]))
        self.assertEqual(len(self.service.tasks(self.p)), 1)

    def test_material_and_result_reuse_keeps_evidence_and_scope(self):
        doc = self.csv("导出日,,\ncode,name\n001,用户甲\n002,用户乙\n")
        pair = self.load("material", field="data", source={"id": doc["id"], "header": 2})
        self.assertEqual(pair["values"]["data"], "code,name\n001,用户甲\n002,用户乙\n")
        spec = dict(data=pair["request"])
        rules = "id,field,check,arg,message\nR1,code,required,,编号非空"
        with self.assertRaisesRegex(ValueError, "不一致"):
            self.submit("test", dict(data="code,name\n,,", rules=rules), spec)
        self.assertEqual(materials.list_files(self.service, self.p)[0]["uses"], 0)
        t = self.submit("test", dict(rules=rules, **pair["values"]), spec)
        self.service.workers.shutdown()
        task = self.service.task(t, self.p)
        self.assertEqual(task["status"], "done", task["summary"])
        with self.assertRaisesRegex(ValueError, "保留"):
            materials.drop(self.service, self.p, doc["id"])
        again = self.load("task", id=t, field="rules")
        self.assertEqual(again["hashes"]["rules"], hashlib.sha256(rules.encode()).hexdigest())
        for ref in (pair["request"], again["request"]):
            with self.assertRaises(ValueError):
                intake.handle(self.service, dict(project=self.q, op="resolve", request=ref))

    def test_no_truncation_or_auto_assignment(self):
        doc = self.csv("a,b\n" + "1,2\n" * 1501)
        with self.assertRaisesRegex(ValueError, "截断"):
            self.load("material", field="history", source={"id": doc["id"]})
        self.book()
        with self.assertRaisesRegex(ValueError, "客户字典"):
            self.load(mode="customer", scene="S03", version=1)
        with self.assertRaisesRegex(ValueError, "版本"):
            self.load(mode="book", scene="S03")
        scoped = self.load(mode="mapping", scene="S03", version=1)
        self.assertEqual(set(scoped["values"]), {"mapping"})
        self.assertNotIn("2000-01-01", scoped["values"]["mapping"])
        self.assertEqual(len(json.loads(scoped["values"]["mapping"])["rows"]), 6)

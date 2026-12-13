"""Integration checks for the disposable regression lab, versions and project isolation."""

import base64
from hashlib import sha256
import io
import json
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from xml.etree import ElementTree

from . import (
    access,
    knowledge,
    product,
    reuse_patterns as patterns,
    reuse_trials as lab,
    reuse_sandbox,
    team,
    test_library_exchange as transfer,
)


class Lab(unittest.TestCase):
    setUp = transfer.Transfer.setUp
    instance = transfer.Transfer.instance

    def call(self, op="rehearse", person=None, **params):
        body = dict(op=op, project=self.p, scope="suite") | params
        access.guard(self.a, person, "/api/knowledge", body)
        return knowledge.handle(self.a, body)

    def check(self, mode="产品需求"):
        return transfer.add(self.a, self.p, **patterns.content("系统加工逻辑", mode, ["compound", "key"]))

    def test_synthetic_archive_and_isolation(self):
        def counts():
            with self.a.db() as db:
                return [
                    (name, db.execute('SELECT COUNT(*) FROM "' + name + '"').fetchone()[0])
                    for (name,) in db.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                    )
                ]

        before = counts()
        r = self.call()
        self.assertEqual((len(r["steps"]), r["checks"], r["passed"], len(r["files"])), (33, 68, 68, 54))
        exported = self.call("rehearsalPack", token=r["token"])
        self.assertEqual(counts(), before)
        with exported.stream as f, ZipFile(f) as z:
            self.assertIsNone(z.testzip())
            manifest = json.loads(z.read("manifest.json"))
            self.assertEqual(manifest["token"], r["token"])
            self.assertEqual(len(manifest["files"]), len(z.namelist()) - 1)
            for item in manifest["files"]:
                data = z.read(item["name"])
                self.assertEqual((sha256(data).hexdigest(), len(data)), (item["sha256"], item["bytes"]))
                self.assertNotIn(self.p.encode(), data)
            with ZipFile(io.BytesIO(z.read("合成回归.xlsx"))) as sheet:
                for name in sheet.namelist():
                    if name.endswith(".xml"):
                        ElementTree.fromstring(sheet.read(name))
                self.assertIn("逐项验证", sheet.read("xl/workbook.xml").decode())
            self.assertEqual(json.loads(z.read("result.json")), r)

    def test_latest_adopted_product(self):
        ref = self.check()
        item = self.call("list")[0]
        with self.a.db() as db:
            self.assertEqual(product.dashboard(db, self.p)["items"][0]["exercise"], item["exercise"])
        expected = self.call(scope="latest", **ref, edition=1)
        self.assertEqual(len(expected["steps"]), 5)
        self.assertEqual(expected["scenario"]["checks"], ["compound", "key"])
        other = self.a.new_project("合成二部")["id"]
        self.call("adopt", project=other, **ref)
        args = dict(scope="adopted", **ref, edition=1)
        with self.assertRaisesRegex(ValueError, "引用版本"):
            self.call(**args)
        v2 = transfer.add(
            self.a,
            self.p,
            **ref,
            **(patterns.content("系统加工逻辑", "产品需求", []) | dict(solution="另定方法")),
        )
        with self.assertRaisesRegex(ValueError, "已变化"):
            self.call(scope="latest", **ref, edition=1)
        with self.assertRaisesRegex(ValueError, "没有匹配"):
            self.call(scope="latest", **v2, edition=1)
        entry = self.call("list", project=other)[0]
        self.assertNotIn("exercise", entry)
        self.assertEqual(entry["snapshot"]["exercise"], item["exercise"])
        self.assertEqual(self.call(project=other, **args)["steps"], expected["steps"])

    def test_offline_source_recognized_without_scripts_or_lineage(self):
        ref = self.check("解决方案")
        packet = transfer.send(self.a, self.p, ref)
        self.assertNotIn("exercise", base64.b64decode(packet).decode())
        transfer.receive(self.b, self.q, packet)
        item = knowledge.handle(self.b, dict(project=self.q))[0]
        self.assertEqual(item["exercise"]["checks"], ["compound", "key"])
        out = knowledge.handle(
            self.b, dict(project=self.q, scope="latest", op="rehearse", id=item["id"], version=1, edition=1)
        )
        self.assertEqual(out["passed"], out["checks"])
        self.assertNotIn(self.p, json.dumps(out))

    def test_gate_and_stale(self):
        ref = self.check("解决方案")
        args = dict(scope="latest", edition=1, **ref)
        guest = team.Principal("g", "访客", False, {self.p: "reader"})
        for op in lab.OPS:
            with self.assertRaises(team.Denied):
                self.call(op, guest, **args)
        with self.assertRaisesRegex(ValueError, "先运行"):
            self.call("rehearsalPack", **args)
        with self.assertRaisesRegex(ValueError, "变化"):
            self.call("rehearsalPack", token="0" * 64, **args)
        with patch.object(lab.CAPACITY, "acquire", return_value=False):
            with self.assertRaisesRegex(ValueError, "运行中"):
                self.call(**args)

    def test_nonstandard_and_nested_failures_never_present_as_passing(self):
        for name in patterns.PATTERNS:
            row = patterns.content(name, "解决方案", list(patterns.EXTRAS))
            self.assertIsNotNone(lab.identify(row))
            for k in ("context", "area", "title", "solution", "acceptance", "rules"):
                self.assertIsNone(lab.identify(row | {k: row[k] + "测试"}))

        def not_ready(t):
            t.check("反例", "拦截", "模拟偏差", "", {"值": True}, {"值": False})

        with patch("server.reuse_runs.transform", side_effect=not_ready), reuse_sandbox.isolated() as t:
            r = lab.run(t, dict(causes=["系统加工逻辑"], checks=[]))
            self.assertEqual((r["checks"], r["passed"]), (1, 0))
            self.assertFalse(r["steps"][0]["ok"])

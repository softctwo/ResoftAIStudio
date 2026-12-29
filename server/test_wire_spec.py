"""合成报文规范包的导入、生成、校验和本机密钥。不使用客户材料或未核实的监管报文格式。"""

from __future__ import annotations

import base64
import io
import json
import os
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from . import access, wire_crypto, wire_desk, wire_spec, workbench


def example_doc(**extra):
    doc = json.loads((Path(__file__).resolve().parent / "wire_specs" / "example-delimited.json").read_text(encoding="utf-8"))
    doc.update(extra)
    return doc


class WireSpec(unittest.TestCase):
    def setUp(self):
        os.environ["RESOFT_KEYCHAIN"] = "memory"
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.service = workbench.Workbench(Path(temp.name))
        self.addCleanup(self.service.workers.shutdown)
        self.project = self.service.new_project("甲实施组")["id"]

    def call(self, op, **data):
        body = dict(op=op, project=self.project, actor="张测试") | data
        access.guard(self.service, None, "/api/wire-spec", body)
        return wire_desk.handle(self.service, body)

    def test_sm3_sm4_official_vectors(self):
        self.assertEqual(
            wire_crypto.sm3_digest(b"abc").hex(),
            "66c7f0f462eeedd9d1f2d46bdc10e4e24167c4875cf2f7a2297da02b8f4ba8e0",
        )
        key = bytes.fromhex("0123456789abcdeffedcba9876543210")
        block = bytes.fromhex("0123456789abcdeffedcba9876543210")
        self.assertEqual(wire_crypto.sm4_block(key, block).hex(), "681edf34d206965e86b3e94f536e4246")

    def test_builtin_packs_are_labeled_examples(self):
        catalog = self.call("packs")
        self.assertEqual(catalog["format"], "resoft-wire-spec")
        self.assertGreaterEqual(len(catalog["items"]), 3)
        for item in catalog["items"]:
            self.assertEqual(item["kind"], "example")
            self.assertIn("示例", item["title"] + item["source"] + item["disclaimer"])
            pack = self.call("pack", id=item["id"])
            self.assertEqual(pack["sourceDate"], item["sourceDate"])
            self.assertTrue(pack["sampleCsv"])

    def test_import_requires_source_and_example_mark(self):
        with self.assertRaisesRegex(ValueError, "来源日期"):
            wire_spec.parse(example_doc(sourceDate=""))
        bad = example_doc(title="分隔报文", source="合成", disclaimer="只演示格式")
        with self.assertRaisesRegex(ValueError, "示例"):
            wire_spec.parse(bad)
        cited = example_doc(kind="cited", title="引用包", source="示例文件", disclaimer="待核实")
        with self.assertRaisesRegex(ValueError, "出处"):
            wire_spec.parse(cited)
        with self.assertRaisesRegex(ValueError, "file-drop"):
            wire_spec.parse(example_doc(channel={"protocol": "https"}))

    def test_generate_validate_and_land_delimited(self):
        generated = self.call("generate", id="example-delimited", org="0101", date="20261130", seq="01")
        self.assertEqual(generated["file"], "EX_0101_20261130_01.txt")
        self.assertEqual(generated["records"], 2)
        self.assertTrue(generated["manifest"]["digest"])
        self.assertTrue(generated["material"])
        leftover = self.call(
            "generate",
            id="example-delimited",
            org="0101",
            date="20261130",
            seq="02",
            signKey="sign-01",
            cipherKey="cipher-01",
        )
        self.assertTrue(leftover["file"].endswith(".txt"))
        self.assertFalse(leftover["manifest"]["encrypted"])
        checked = self.call("validate", id="example-delimited", archive=generated["archive"], signKey="", cipherKey="")
        self.assertTrue(checked["ok"], checked["issues"])
        self.assertEqual(checked["records"], 2)
        receipt = self.call("land", archive=generated["archive"], protocol="file-drop")
        self.assertFalse(receipt["remote"])
        self.assertIn("未连接", receipt["note"])
        download = self.call("download", archive=generated["archive"])
        self.assertEqual(download.filename, generated["archive"])
        download.stream.close()

    def test_fixed_and_signed_roundtrip(self):
        fixed = self.call("generate", id="example-fixed")
        self.assertTrue(fixed["file"].endswith(".dat"))
        checked = self.call("validate", id="example-fixed", archive=fixed["archive"])
        self.assertTrue(checked["ok"], checked["issues"])
        self.call("makeKey", keyId="sign-01", kind="sm2")
        self.call("makeKey", keyId="cipher-01", kind="sm4")
        signed = self.call("generate", id="example-signed", signKey="sign-01", cipherKey="cipher-01")
        self.assertTrue(signed["file"].endswith(".sm4"))
        self.assertTrue(signed["manifest"]["encrypted"])
        self.assertFalse(signed["preview"])
        verified = self.call(
            "validate",
            id="example-signed",
            archive=signed["archive"],
            signKey="sign-01",
            cipherKey="cipher-01",
        )
        self.assertTrue(verified["ok"], verified["issues"])

    def test_tampered_digest_and_missing_trailer_are_blocked(self):
        generated = self.call("generate", id="example-delimited")
        path = self.service.root / self.project / "wire-out" / generated["archive"]
        raw = path.read_bytes()
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            payload = archive.read(generated["file"]).decode("utf-8")
            manifest = json.loads(archive.read("manifest.json"))
        broken = payload.replace("END|2", "END|9")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(generated["file"], broken.encode("utf-8"))
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        checked = self.call(
            "validate",
            id="example-delimited",
            name="broken.zip",
            encoded=base64.b64encode(buffer.getvalue()).decode("ascii"),
        )
        self.assertFalse(checked["ok"])
        codes = {item["code"] for item in checked["issues"]}
        self.assertTrue({"digest", "count"} & codes)

    def test_failed_generate_leaves_no_partial_file(self):
        folder = self.service.root / self.project / "wire-out"
        with self.assertRaisesRegex(ValueError, "缺少字段"):
            self.call("generate", id="example-delimited", csv="机构号,余额\n0101,1\n")
        leftovers = list(folder.glob("*")) if folder.exists() else []
        self.assertEqual(leftovers, [])

    def test_keys_stay_off_database_and_logs(self):
        created = self.call("makeKey", keyId="sign-01", kind="sm2")
        self.assertEqual(created["kind"], "sm2")
        self.assertTrue(created["public"])
        listed = self.call("keys")
        self.assertEqual(listed["items"][0]["id"], "sign-01")
        self.assertNotIn("secret", json.dumps(listed))
        db_path = Path(self.service.root) / "workbench.sqlite3"
        blob = db_path.read_bytes()
        index = json.loads((Path(self.service.root) / "wire-keys" / "index.json").read_text(encoding="utf-8"))
        self.assertNotIn("secret", json.dumps(index))
        with sqlite3.connect(db_path) as db:
            tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        self.assertFalse(any("wire" in name and "key" in name for name in tables))
        self.assertNotIn(created["public"].encode("ascii"), blob)
        with self.assertRaisesRegex(ValueError, "file-drop"):
            self.call("channel", protocol="sftp")

    def test_channel_definition_is_file_drop_only(self):
        info = self.call("channel")
        self.assertEqual(info["id"], "file-drop")
        self.assertFalse(info["remote"])
        self.assertEqual(access.action("/api/wire-spec", {"op": "generate"})[0], "batch")
        self.assertEqual(access.action("/api/wire-spec", {"op": "download"})[0], "internal")

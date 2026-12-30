"""合成报文规范包的导入、生成、校验和本机密钥。不使用客户材料或未核实的监管报文格式。"""

from __future__ import annotations

import base64
import io
import json
import os
import sqlite3
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from . import access, keychain, materials, quality, wire_crypto, wire_desk, wire_generate, wire_spec, wire_validate, workbench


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
        self.assertIn("digest", codes)
        self.assertIn("count", codes)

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

    def test_import_rejects_unsafe_rules(self):
        bad_pattern = example_doc()
        bad_pattern["structure"]["fields"][0]["pattern"] = "(a+)+$"
        with self.assertRaisesRegex(ValueError, "回溯"):
            wire_spec.parse(bad_pattern)
        broken = example_doc()
        broken["structure"]["fields"][0]["pattern"] = "("
        with self.assertRaisesRegex(ValueError, "格式无效"):
            wire_spec.parse(broken)
        newline = example_doc()
        newline["structure"]["delimiter"] = "\n"
        with self.assertRaisesRegex(ValueError, "换行"):
            wire_spec.parse(newline)
        xml = json.loads((Path(__file__).resolve().parent / "wire_specs" / "example-signed.json").read_text(encoding="utf-8"))
        xml["structure"]["fields"][0]["name"] = "account id"
        xml["sampleCsv"] = "account id,合同编号,报告日,余额\n0101,K0001,2026-11-30,100.00\n"
        with self.assertRaisesRegex(ValueError, "XML"):
            wire_spec.parse(xml)
        same = json.loads((Path(__file__).resolve().parent / "wire_specs" / "example-signed.json").read_text(encoding="utf-8"))
        same["structure"]["control"]["countField"] = "record"
        with self.assertRaisesRegex(ValueError, "笔数"):
            wire_spec.parse(same)
        mode = json.loads((Path(__file__).resolve().parent / "wire_specs" / "example-signed.json").read_text(encoding="utf-8"))
        mode["encryption"]["mode"] = "ECB"
        with self.assertRaisesRegex(ValueError, "CBC"):
            wire_spec.parse(mode)
        naming = example_doc(naming={"pattern": "EX_{org}_{seq!s}.txt"})
        with self.assertRaisesRegex(ValueError, "命名"):
            wire_spec.parse(naming)

    def test_generate_rejects_delimiter_and_keeps_zero_scale(self):
        doc = example_doc()
        doc["structure"]["fields"][1] = {"name": "备注", "type": "text", "required": True, "length": 16}
        pack = wire_spec.parse(doc)
        with self.assertRaisesRegex(ValueError, "分隔符"):
            wire_generate.render_payload(
                pack,
                [{"机构号": "0101", "备注": "a|b", "报告日": "2026-11-30", "币种": "CNY", "余额": "100.00"}],
            )
        zero = example_doc()
        zero["structure"]["fields"][-1]["scale"] = 0
        packed = wire_spec.parse(zero)
        payload, _cleaned = wire_generate.render_payload(
            packed,
            [{"机构号": "0101", "合同编号": "K0001", "报告日": "2026-11-30", "币种": "CNY", "余额": "100"}],
        )
        self.assertIn(b"|100\n", payload)
        self.assertNotIn(b"100.00", payload)

    def test_validate_blocks_empty_payload_bad_names_and_trailer(self):
        plain = example_doc()
        plain["digest"] = {"alg": "", "required": False}
        empty = wire_validate.validate(
            self.service,
            self.project,
            wire_spec.parse(plain),
            b"",
            "EX_0101_20261130_01.txt",
        )
        self.assertFalse(empty["ok"])
        self.assertIn("empty", {item["code"] for item in empty["issues"]})
        generated = self.call("generate", id="example-delimited")
        path = self.service.root / self.project / "wire-out" / generated["archive"]
        with zipfile.ZipFile(path) as archive:
            payload = archive.read(generated["file"])
            manifest = json.loads(archive.read("manifest.json"))
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("wrong.txt", payload)
            manifest["file"] = "wrong.txt"
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        named = self.call(
            "validate",
            id="example-delimited",
            name="wrong.zip",
            encoded=base64.b64encode(buffer.getvalue()).decode("ascii"),
        )
        self.assertFalse(named["ok"])
        self.assertIn("name", {item["code"] for item in named["issues"]})
        broken = payload.decode("utf-8").replace("END|2", "END|garbage").encode("utf-8")
        checked = self.call(
            "validate",
            id="example-delimited",
            name=generated["file"],
            encoded=base64.b64encode(broken).decode("ascii"),
        )
        self.assertFalse(checked["ok"])
        self.assertIn("count", {item["code"] for item in checked["issues"]})

    def test_xml_declaration_follows_pack_encoding(self):
        doc = json.loads((Path(__file__).resolve().parent / "wire_specs" / "example-signed.json").read_text(encoding="utf-8"))
        doc["structure"]["encoding"] = "gb18030"
        pack = wire_spec.parse(doc)
        payload, _cleaned = wire_generate.render_payload(
            pack,
            [{"机构号": "0101", "合同编号": "K0001", "报告日": "2026-11-30", "余额": "100.00"}],
        )
        self.assertTrue(payload.startswith(b'<?xml version="1.0" encoding="GB18030"?>'))
        payload.decode("gb18030")

    def test_macos_keychain_put_keeps_secret_off_argv(self):
        seen = {}

        def fake_run(args, **kwargs):
            seen["args"] = args
            seen["input"] = kwargs.get("input", b"")
            return subprocess.CompletedProcess(args, 0, b"", b"")

        with patch.dict(os.environ, {"RESOFT_KEYCHAIN": "macos"}):
            with patch("server.keychain.subprocess.run", side_effect=fake_run):
                keychain.put("wireabc", "s3cret-value")
        self.assertEqual(seen["args"], ["security", "-i"])
        self.assertNotIn("s3cret-value", " ".join(seen["args"]))
        self.assertIn(b"s3cret-value", seen["input"])

    def test_east_and_ybt_example_packs_load_in_one_step(self):
        catalog = {item["id"]: item for item in self.call("packs")["items"]}
        for pack_id, regime in (("east-example", "EAST"), ("ybt-example", "一表通")):
            self.assertIn(pack_id, catalog)
            item = catalog[pack_id]
            self.assertEqual(item["kind"], "example")
            self.assertEqual(item["regime"], regime)
            text = item["title"] + item["source"] + item["disclaimer"]
            self.assertIn("示例", text)
            self.assertIn("不代表", text)
            pack = self.call("pack", id=pack_id)
            generated = self.call("generate", id=pack_id)
            checked = self.call("validate", id=pack_id, archive=generated["archive"])
            self.assertTrue(checked["ok"], checked["issues"])
            self.assertEqual(checked["records"], 2)
            self.assertTrue(pack["sampleCsv"])

    def test_east_example_missing_trailer_or_count_mismatch_is_blocked(self):
        generated = self.call("generate", id="east-example")
        path = self.service.root / self.project / "wire-out" / generated["archive"]
        with zipfile.ZipFile(path) as archive:
            payload = archive.read(generated["file"]).decode("utf-8")
        missing = "\n".join(line for line in payload.splitlines() if not line.startswith("END"))
        blocked = self.call(
            "validate",
            id="east-example",
            name=generated["file"],
            encoded=base64.b64encode(missing.encode("utf-8")).decode("ascii"),
        )
        self.assertFalse(blocked["ok"])
        self.assertIn("trailer", {item["code"] for item in blocked["issues"]})
        mismatched = payload.replace("END|2", "END|9")
        counted = self.call(
            "validate",
            id="east-example",
            name=generated["file"],
            encoded=base64.b64encode(mismatched.encode("utf-8")).decode("ascii"),
        )
        self.assertFalse(counted["ok"])
        self.assertIn("count", {item["code"] for item in counted["issues"]})

    def test_ybt_example_missing_count_is_blocked(self):
        generated = self.call("generate", id="ybt-example")
        path = self.service.root / self.project / "wire-out" / generated["archive"]
        with zipfile.ZipFile(path) as archive:
            payload = archive.read(generated["file"]).decode("utf-8")
        missing = payload.replace("<笔数>2</笔数>", "")
        blocked = self.call(
            "validate",
            id="ybt-example",
            name=generated["file"],
            encoded=base64.b64encode(missing.encode("utf-8")).decode("ascii"),
        )
        self.assertFalse(blocked["ok"])
        self.assertIn("count", {item["code"] for item in blocked["issues"]})
        mismatched = payload.replace("<笔数>2</笔数>", "<笔数>9</笔数>")
        counted = self.call(
            "validate",
            id="ybt-example",
            name=generated["file"],
            encoded=base64.b64encode(mismatched.encode("utf-8")).decode("ascii"),
        )
        self.assertFalse(counted["ok"])
        self.assertIn("count", {item["code"] for item in counted["issues"]})

    def test_quality_material_loads_east_example_and_blocks_missing_trailer(self):
        generated = self.call("generate", id="east-example")
        material = generated["material"]
        self.assertTrue(material)
        checked = self.call(
            "validate",
            id="east-example",
            material=material["id"],
            checkName=False,
        )
        self.assertTrue(checked["ok"], checked["issues"])
        path = self.service.root / self.project / "wire-out" / generated["archive"]
        with zipfile.ZipFile(path) as archive:
            payload = archive.read(generated["file"]).decode("utf-8")
        missing = "\n".join(line for line in payload.splitlines() if not line.startswith("END")) + "\n"
        broken = materials.store(
            self.service,
            self.project,
            "合成缺控制尾.txt",
            len(missing.encode("utf-8")),
            io.BytesIO(missing.encode("utf-8")),
        )
        blocked = self.call(
            "validate",
            id="east-example",
            material=broken["id"],
            checkName=False,
        )
        self.assertFalse(blocked["ok"])
        self.assertIn("trailer", {item["code"] for item in blocked["issues"]})

    def test_quality_material_loads_ybt_example_and_blocks_missing_count(self):
        generated = self.call("generate", id="ybt-example")
        material = generated["material"]
        self.assertTrue(material)
        checked = self.call(
            "validate",
            id="ybt-example",
            material=material["id"],
            checkName=False,
        )
        self.assertTrue(checked["ok"], checked["issues"])
        path = self.service.root / self.project / "wire-out" / generated["archive"]
        with zipfile.ZipFile(path) as archive:
            payload = archive.read(generated["file"]).decode("utf-8")
        missing = payload.replace("<笔数>2</笔数>", "")
        broken = materials.store(
            self.service,
            self.project,
            "合成缺声明笔数.xml",
            len(missing.encode("utf-8")),
            io.BytesIO(missing.encode("utf-8")),
        )
        blocked = self.call(
            "validate",
            id="ybt-example",
            material=broken["id"],
            checkName=False,
        )
        self.assertFalse(blocked["ok"])
        self.assertIn("count", {item["code"] for item in blocked["issues"]})

    def quality(self, op, **data):
        body = dict(op=op, project=self.project, actor="张测试") | data
        access.guard(self.service, None, "/api/quality", body)
        return quality.handle(self.service, body)

    def test_east_example_single_preview_excludes_validated_trailer(self):
        generated = self.call("generate", id="east-example")
        material = generated["material"]
        source = dict(
            id=material["id"],
            method="plain",
            header=1,
            names=[],
            sep="|",
            terminated=False,
            single=dict(date="2026-11-30"),
            formatPack="east-example",
        )
        preview = self.quality("singlePreview", source=source)
        self.assertEqual(preview["sample"]["headers"], ["机构号", "合同编号", "报告日", "币种", "余额"])
        self.assertEqual(len(preview["sample"]["rows"]), 2)
        self.assertEqual(preview["sample"]["rows"][0]["values"][1], "K0001")
        self.assertTrue(all("END" not in row["values"] for row in preview["sample"]["rows"]))
        checked = self.quality(
            "check",
            source=source,
            plan=dict(name="合成 EAST 示例", keys=["合同编号"], rules=[dict(id="A01", field="余额", check="nonnegative", arg="", message="核对余额")]),
            confirmed=True,
        )
        self.assertEqual(checked["singleReport"]["rows"], 2)
        self.assertEqual(preview["sample"]["source"]["formatPack"], "east-example")
        self.assertEqual(preview["sample"]["source"]["skipTrailer"], "END")
        path = self.service.root / self.project / "wire-out" / generated["archive"]
        with zipfile.ZipFile(path) as archive:
            payload = archive.read(generated["file"]).decode("utf-8")
        padded = materials.store(
            self.service,
            self.project,
            "合成尾空行试读.txt",
            len((payload + "\n").encode("utf-8")),
            io.BytesIO((payload + "\n").encode("utf-8")),
        )
        padded_preview = self.quality(
            "singlePreview",
            source=source | dict(id=padded["id"]),
        )
        self.assertEqual(len(padded_preview["sample"]["rows"]), 2)
        self.assertTrue(all("END" not in row["values"] for row in padded_preview["sample"]["rows"]))

    def test_east_example_single_preview_blocks_missing_trailer(self):
        generated = self.call("generate", id="east-example")
        path = self.service.root / self.project / "wire-out" / generated["archive"]
        with zipfile.ZipFile(path) as archive:
            payload = archive.read(generated["file"]).decode("utf-8")
        missing = "\n".join(line for line in payload.splitlines() if not line.startswith("END")) + "\n"
        broken = materials.store(
            self.service,
            self.project,
            "合成缺控制尾试读.txt",
            len(missing.encode("utf-8")),
            io.BytesIO(missing.encode("utf-8")),
        )
        with self.assertRaisesRegex(ValueError, "阻断"):
            self.quality(
                "singlePreview",
                source=dict(
                    id=broken["id"],
                    method="plain",
                    header=1,
                    names=[],
                    sep="|",
                    terminated=False,
                    single=dict(date="2026-11-30"),
                    formatPack="east-example",
                ),
            )

    def test_ybt_example_single_preview_reads_records_after_format_check(self):
        generated = self.call("generate", id="ybt-example")
        material = generated["material"]
        preview = self.quality(
            "singlePreview",
            source=dict(
                id=material["id"],
                method="xml",
                xml=dict(record="/wire/record", count="/wire/笔数", day=""),
                single=dict(date="2026-11-30"),
                formatPack="ybt-example",
            ),
        )
        self.assertEqual(len(preview["sample"]["rows"]), 2)
        self.assertEqual(preview["sample"]["source"]["formatPack"], "ybt-example")
        self.assertEqual(preview["sample"]["rows"][0]["values"][1], "K0001")

"""Versioning and rollback guarantees when several source catalogs arrive together."""

import io
import unittest
import zipfile
from unittest.mock import patch
from . import access, blend_lab, customer, materials, test_customer as single


class Batch(unittest.TestCase):
    setUp = single.CustomerTests.setUp
    op = single.CustomerTests.op
    upload = single.CustomerTests.upload
    args = single.CustomerTests.args
    save = single.CustomerTests.save
    ready = single.CustomerTests.ready

    def from_book(self):
        with zipfile.ZipFile(io.BytesIO(blend_lab.package())) as z:
            data = z.read("02-五系统数据字典.xlsx")
        doc = materials.store(self.s, self.p, "全部.xlsx", len(data), io.BytesIO(data))
        return [
            dict(
                system=t["name"],
                source=dict(id=doc["id"], sheet=t["name"]),
                columns=single.BIND | dict(tableName="table_label"),
            )
            for t in doc["sheets"]
        ]

    def test_5_sheets_preflight_and_immutable_versions(self):
        items = self.from_book()
        with patch.object(materials, "_excel", wraps=materials._excel) as parse:
            prev = self.op("batchPreview", items=items)
            self.assertEqual(parse.call_count, 1)
        self.assertEqual((prev["summary"]["fields"], prev["summary"]["changed"]), (27, 5))
        self.assertFalse(self.op("versions")["items"])
        token = prev["token"]
        with self.assertRaisesRegex(ValueError, "授权"):
            self.op("batchSave", items=items, token=token, confirmed=False)
        with self.assertRaisesRegex(ValueError, "顺序"):
            self.op("batchSave", items=items[::-1], token=token)
        self.assertFalse(self.op("versions")["items"])
        results = self.op("batchSave", items=items, token=token, note="五套系统，基线B")
        self.assertTrue(all(v["version"] == 1 for v in results["items"]))
        self.assertEqual(len(self.op("versions")["items"]), 5)
        for entry in results["items"]:
            v = self.op("detail", id=entry["id"])["asset"]
            self.assertEqual(
                (v["actor"], v["note"], v["config"]["source"]["sheet"]),
                ("实施甲", "五套系统，基线B", entry["system"]),
            )
        unchanged = self.op("batchPreview", items=items)
        self.assertEqual(unchanged["summary"]["changed"], 0)
        with self.assertRaisesRegex(ValueError, "无需"):
            self.op("batchSave", items=items, token=unchanged["token"])
        with self.assertRaisesRegex(ValueError, "保留|使用"):
            materials.drop(self.s, self.p, items[0]["source"]["id"])

    def test_save_all_or_none_after_partial_write(self):
        items = self.from_book()
        prev = self.op("batchPreview", items=items)
        original = customer.prepare

        def wrapped(service, project, item, cache):
            v, persist = original(service, project, item, cache)
            if item["system"] == items[-1]["system"]:

                def failure(db):
                    self.assertEqual(
                        db.execute(
                            "SELECT COUNT(*) FROM customer_versions WHERE project=?", (project,)
                        ).fetchone()[0],
                        4,
                    )
                    raise ValueError("末项基线变化")

                return v, failure
            return v, persist

        with (
            patch.object(customer, "prepare", side_effect=wrapped),
            self.assertRaisesRegex(ValueError, "末项"),
        ):
            self.op("batchSave", items=items, token=prev["token"])
        self.assertFalse(self.op("versions")["items"])
        with self.s.db() as db:
            self.assertFalse(
                db.execute(
                    "SELECT 1 FROM material_uses WHERE material=?", (items[0]["source"]["id"],)
                ).fetchone()
            )

    def test_stale_removal_ambiguity_and_other_project(self):
        items = [self.args(system="账务"), self.args(raw=single.NEW)]
        prev = self.op("batchPreview", items=items)
        self.save()
        token = self.op("batchPreview", items=items)["token"]
        with self.assertRaisesRegex(ValueError, "移除"):
            self.op("batchSave", items=items, token=token)
        items[-1]["acceptRemoved"] = True
        with self.assertRaisesRegex(ValueError, "基线"):
            self.op("batchSave", items=items, token=prev["token"])
        with self.assertRaisesRegex(ValueError, "项目"):
            self.op("batchPreview", items=items, project=self.q)
        with self.assertRaisesRegex(ValueError, "同一系统"):
            self.op(
                "batchPreview",
                items=items + [self.args(system="账务", raw=single.BASE.replace("ccy", "currency"))],
            )
        with self.assertRaisesRegex(ValueError, "同一来源"):
            self.op("batchPreview", items=items + [items[0] | dict(system="三方")])
        v = self.op("batchSave", items=items, token=token)
        self.assertEqual([a["version"] for a in v["items"]], [1, 2])
        items.append(self.args(raw=single.BASE.replace("gl_item", "gl_code"), system="追加"))
        token = self.op("batchPreview", items=items)["token"]
        result = self.op("batchSave", items=items, token=token)
        self.assertEqual(result["summary"]["changed"], 1)
        self.assertEqual(len(self.op("versions")["items"]), 4)

    def test_permission_and_invalid_inputs(self):
        for op in ("batchPreview", "batchSave"):
            self.assertEqual(access.CUSTOMER[op][0], "mapping")
        cfg = self.args()
        for sample in (None, "abc", [], [2], [cfg] * 25, [cfg | dict(collect="wrong")]):
            with self.assertRaises(ValueError):
                self.op("batchPreview", items=sample)
        wrong = self.args(system="二期", raw=single.BASE + "T_LEDGER,balance_fen,DATE,冲突,N,N\n")
        view = self.op("batchPreview", items=[cfg, wrong])
        self.assertTrue(view["summary"]["invalid"])
        with self.assertRaisesRegex(ValueError, "修复"):
            self.op("batchSave", items=[cfg, wrong], token=view["token"])
        self.assertFalse(self.op("versions")["items"])

    # A single file supplied by the customer may contain many upstream systems.
    def test_split_keeps_physical_line_numbers_and_individual_approvals(self):
        data = blend_lab.combined().decode("utf-8-sig")
        item = dict(
            system="ignored",
            source=dict(id=self.upload(data)["id"]),
            columns=single.BIND | dict(system="system", tableName="table_label"),
            split=True,
        )
        pre = self.op("batchPreview", items=[item])
        self.assertEqual(pre["summary"]["changed"], 5)
        ids = self.op("batchSave", items=[item], token=pre["token"])["items"]
        with self.s.db() as db:
            self.assertEqual(
                db.execute(
                    "SELECT max(line) FROM customer_fields WHERE asset=?", (ids[-1]["id"],)
                ).fetchone()[0],
                28,
            )
        dropped = self.upload("\n".join(data.splitlines()[:-1]) + "\n")
        second = item | dict(source=dict(id=dropped["id"]), acceptRemoved=True)
        review = self.op("batchPreview", items=[second])
        self.assertEqual(review["summary"]["removed"], 1)
        with self.assertRaisesRegex(ValueError, "移除"):
            self.op("batchSave", items=[second], token=review["token"], acceptRemovedFor=["客户主数据"])
        saved = self.op("batchSave", items=[second], token=review["token"], acceptRemovedFor=["网贷系统"])
        self.assertEqual(saved["summary"]["changed"], 1)
        empty = self.upload(data.replace("统一授信", "", 1))
        with self.assertRaisesRegex(ValueError, "第 2 行"):
            self.op("batchPreview", items=[item | dict(source=dict(id=empty["id"]))])

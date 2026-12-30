"""A group can pass every child and still be unsafe to compare as a single target."""

import base64
import csv
import hashlib
import io
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from .test_job_wait import await_job
from . import access, extracts, materials, mapping_excel, vault_inventory
from . import test_extract_groups as tg


class Merges(TestCase):
    setUp = tg.Groups.setUp
    upload = tg.Groups.upload
    demo = tg.Groups.demo
    submit_lab = tg.Groups.submit_lab
    prepare = tg.Groups.prepare
    op = tg.Groups.op
    done = tg.Groups.done

    def plan(self, group):
        items = [self.done(key) for key in group["keys"]]
        args = dict(group=group["id"], target=items[0]["target"])
        return args | dict(token=self.op("mergePlan", **args)["token"])

    def run_check(self, params, state="ready"):
        row = self.op("mergeBuild", **params)
        # An immediately detected evidence error may already be retryable on the next request.
        # The queue test below verifies duplicates while a job is still outstanding.
        row = await_job(lambda: self.op("mergeRecord", id=row["id"]), extracts.ACTIVE)

        self.assertEqual(row["state"], state, row["step"])
        if state not in ("failed", "cancelled"):
            self.assertEqual(row["id"], self.op("mergeBuild", **params)["id"])
        self.assertEqual(self.op("mergePlan", **params)["current"], row)
        return row

    def lab(self, num=3, state="ready"):
        return self.run_check(self.plan(self.submit_lab(self.demo()[num])), state)

    def publish(self, r, **kwargs):
        return self.op(
            "mergeUse", id=r["id"], token=r["sha"], note="按两类贷款余额核对，已确认取数范围", **kwargs
        )

    def test_exact_once_private_result_can_be_reused_and_backed_up(self):
        r = self.lab()
        s = r["summary"]
        self.assertEqual(
            [s[k] for k in ("rows", "covered", "reused", "missing", "selected", "duplicate")],
            [12, 12, 0, 0, 12, 0],
        )
        self.assertEqual(r["config"]["keys"], ["account_id", "as_of"])
        self.assertEqual(access.EXTRACTS["mergeFile"][0], "internal")
        self.assertEqual(access.EXTRACTS["mergeUse"][0], "batch")
        with self.assertRaisesRegex(ValueError, "本项目"):
            self.op("mergeRecord", id=r["id"], project=self.q)
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.publish(r, confirmed=False)
        original = self.op("mergeRows", id=r["id"])["items"]
        final = self.publish(r)
        self.assertEqual(final, self.publish(r))
        doc = final["output"]
        self.assertEqual(doc["mergeId"], r["id"])
        with self.s.db() as db:
            self.assertTrue(materials.is_exercise(db, self.p, doc["sha"]))
            files, counts = vault_inventory.inventory(db)
            self.assertEqual(files[f"{self.p}/extracts/{r['id']}.sqlite3"].sha, r["sha"])
            self.assertEqual(counts["extracts"], 3)
        with materials.table(self.s, self.p, doc, {"id": doc["id"]}) as (headers, rows):
            self.assertEqual(headers, r["config"]["headers"])
            values = [v for line, v in rows]
            self.assertEqual(values[0][0], "000001")
            self.assertEqual(
                values, [[str(v) if v is not None else "" for v in item["values"]] for item in original]
            )
        with self.assertRaisesRegex(ValueError, "原始证据"):
            materials.drop(self.s, self.p, doc["id"])
        with self.assertRaisesRegex(ValueError, "已.*送测"):
            self.publish(r, actor="他人")

    def test_two_clean_children_but_duplicate_and_gap_with_auditable_export(self):
        r = self.lab(7, "blocked")
        s = r["summary"]
        self.assertEqual(
            [s[k] for k in ("rows", "covered", "selected", "duplicate", "conflict", "affected")],
            [12, 11, 11, 1, 1, 2],
        )
        key = r["id"]
        hits = self.op("mergeRows", id=key, kind="conflict")["items"]
        self.assertEqual([v["key"] for v in hits], [["000001", "2026-11-30"]] * 2)
        self.assertNotEqual(hits[0]["values"], hits[1]["values"])
        self.assertIn(4, hits[0]["changed"])
        self.assertEqual(hits[0]["changed"], hits[1]["changed"])
        self.assertEqual(self.op("mergeRows", id=key, kind="gap")["items"][0]["line"], 12)
        with self.assertRaisesRegex(ValueError, "禁止"):
            self.publish(r, acceptExceptions=True)
        with self.assertRaisesRegex(ValueError, "授权"):
            self.op("mergeFile", id=key, confirmed=False)
        with self.op("mergeFile", id=key).stream as stream, ZipFile(stream) as z:
            self.assertEqual(len(z.namelist()), 5)
            for entry in z.read("SHA256.txt").decode().splitlines():
                digest, path = entry.split("  ")
                self.assertEqual(hashlib.sha256(z.read(path)).hexdigest(), digest)
            book = mapping_excel.read_workbook(
                "核对底稿.xlsx", base64.b64encode(z.read("核对底稿.xlsx")).decode()
            )
            self.assertEqual(len(book["sheets"]), 4)
            self.assertIn(r["sha"], str(book["sheets"][0]))
            self.assertEqual(
                len(list(csv.reader(io.StringIO(z.read("同键不同值.csv").decode("utf-8-sig"))))), 3
            )
            self.assertIn("000011", z.read("主表01-未取.csv").decode("utf-8-sig"))

    def test_overlap_and_same_key_are_separate_dimensions_never_silently_deduplicate(self):
        book = tg.ledger()
        book["sheets"][2]["rows"][4][3] = "biz_date=:day8"
        group = self.op("groupStart", **self.prepare(book=book, raw=tg.DATA.replace("abc", "10")))
        r = self.run_check(self.plan(group), "blocked")
        s = r["summary"]
        self.assertEqual(
            [s[k] for k in ("rows", "covered", "selected", "duplicate", "conflict", "reused")],
            [2, 2, 3, 1, 0, 1],
        )
        for kind in ("reuse", "same"):
            self.assertEqual(
                [v["line"] for v in self.op("mergeRows", id=r["id"], kind=kind)["items"]], [2, 2]
            )
        with self.assertRaisesRegex(ValueError, "禁止"):
            self.publish(r, acceptExceptions=True)
        self.assertFalse(s["exclusive"])
        self.assertTrue(s["overlaps"])
        self.assertTrue(s["overlapKeys"])

    def test_unproven_exclusion_blocks_merge_export_and_shows_overlap_samples(self):
        book = tg.ledger()
        book["sheets"][2]["rows"][3][3] = "biz_date=:day8"
        book["sheets"][2]["rows"][4][3] = "biz_date=:day8"
        for row in book["sheets"][3]["rows"]:
            if row[0] == "S04" and row[1] == "T02-F06":
                row[5] = "常量"
                row[6] = "2026-11-29"
        group = self.op("groupStart", **self.prepare(book=book, raw=tg.DATA.replace("abc", "10")))
        r = self.run_check(self.plan(group), "blocked")
        self.assertEqual(r["summary"]["duplicate"], 0)
        self.assertGreater(r["summary"]["reused"], 0)
        self.assertIn("互斥未证明", r["step"])
        self.assertFalse(r["summary"]["exclusive"])
        self.assertTrue(r["summary"]["overlaps"][0]["sample"])
        self.assertTrue(r["summary"]["overlapKeys"])
        with self.assertRaisesRegex(ValueError, "禁止"):
            self.publish(r, acceptExceptions=True)

    def test_prior_period_literal_does_not_block_the_current_report_date(self):
        book = tg.ledger()
        book["sheets"][2]["rows"][3][3] = "biz_date=:day8"
        book["sheets"][2]["rows"][4][3] = "biz_date='20261031'"
        raw = tg.DATA.replace("abc", "10") + "0003,001,code,cny,30,20261031,B\n"
        group = self.op("groupStart", **self.prepare(book=book, raw=raw))
        r = self.run_check(self.plan(group))
        self.assertTrue(r["summary"]["exclusive"])
        self.assertEqual(r["summary"]["overlaps"], [])
        self.assertEqual(r["summary"]["reused"], 0)
        self.assertTrue(self.publish(r, acceptExceptions=True)["output"])

    def test_omitted_scope_multiline_record_and_bound_columns_only(self):
        raw = (
            tg.DATA.replace("abc", "10")
            .replace("\n", ",敏感\n", 1)
            .replace(",A\n", ',A,"多\n行"\n')
            .replace(",B\n", ",B,秘密\n")
        )
        raw += "\n0003,001,code,cny,30,20261130,X02,私有\n"
        group = self.op("groupStart", **self.prepare(book=tg.ledger(3), raw=raw))
        r = self.run_check(self.plan(group))
        self.assertEqual(r["config"]["omitted"], ["S05"])
        self.assertEqual(r["summary"]["missing"], 1)
        gap = self.op("mergeRows", id=r["id"], kind="gap")
        self.assertNotIn("私有", str(gap))
        self.assertEqual(gap["items"][0]["line"], 6)
        with self.assertRaisesRegex(ValueError, "未取"):
            self.publish(r)
        self.assertTrue(self.publish(r, acceptExceptions=True)["output"])

    # Test project access independently from the UI, including retries and a superseding ETL.
    def test_modified_selection_proof_or_prior_generation_will_not_release(self):
        fil = self.demo()
        args = self.plan(self.submit_lab(fil[3]))
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.op("mergeBuild", **(args | dict(token="old")))
        with self.assertRaisesRegex(ValueError, "当前|找不到"):
            self.op("mergePlan", project=self.q, **args)
        r = self.run_check(args)
        with self.assertRaisesRegex(ValueError, "页码"):
            self.op("mergeRows", id=r["id"], page=True)
        with self.assertRaisesRegex(ValueError, "清单"):
            self.op("mergeRows", id=r["id"], kind="unknown")
        child = self.op("detail", id=r["config"]["parts"][0]["id"])
        cfg = child["config"]
        new = self.op(
            "submit",
            parent=child["id"],
            version=cfg["version"],
            scene=cfg["scene"],
            digest=cfg["digest"],
            bindings=cfg["bindings"],
        )
        self.done(new["id"])
        with self.assertRaisesRegex(ValueError, "新一轮"):
            self.publish(r)
        path = self.s.root / self.p / "extracts" / (r["id"] + ".sqlite3")
        with path.open("ab") as f:
            f.write(b"broken")
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.op("mergeRows", id=r["id"])
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.publish(r)

    def test_queued_stop_worker_restart_and_backup_interlock(self):
        args = self.plan(self.submit_lab(self.demo()[3]))
        with patch.object(self.s.workers, "submit") as queue:
            r = self.op("mergeBuild", **args)
            self.assertEqual(self.op("mergeBuild", **args), r)
            queue.assert_called_once()
            with self.s.db() as db, self.assertRaisesRegex(vault_inventory.Invalid, "跨场景"):
                vault_inventory.inventory(db)
            self.op("mergeCancel", id=r["id"])
            fn, *a = queue.call_args.args
            fn(*a)
            self.assertEqual(self.op("mergeRecord", id=r["id"])["state"], "cancelled")
            r2 = self.op("mergeBuild", **args)
            self.assertNotEqual(r["id"], r2["id"])
            with self.s.db() as db:
                extracts.init(db)
            self.assertEqual(self.op("mergeRecord", id=r2["id"])["state"], "failed")
        self.run_check(args)

    def test_missing_or_blocked_siblings_can_never_be_skipped(self):
        group = self.submit_lab(self.demo()[2])
        one = self.done(group["keys"][0])
        self.done(group["keys"][1], "blocked")
        with self.assertRaisesRegex(ValueError, "未通过"):
            self.op("mergePlan", group=group["id"], target=one["target"], keys=[one["id"]])
        with self.assertRaisesRegex(ValueError, "至少两个"):
            self.op("mergePlan", group=group["id"], target="T_OTHER")

    def test_single_evidence_corruption_rolls_back_no_output(self):
        args = self.plan(self.submit_lab(self.demo()[3]))
        cfg = self.op("mergePlan", **args)["config"]
        path = self.s.root / self.p / "extracts" / (cfg["parts"][1]["id"] + ".sqlite3")
        original = path.read_bytes()
        path.write_bytes(b"broken")
        r = self.run_check(args, "failed")
        self.assertIn("摘要", r["step"])
        self.assertIsNone(r["output"])
        self.assertEqual(r["sha"], "")
        self.assertFalse(list(path.parent.glob(r["id"] + ".*")))
        path.write_bytes(original)
        retry = self.run_check(args)
        self.assertNotEqual(retry["id"], r["id"])
        self.assertEqual(self.op("mergeRecord", id=r["id"]), r)

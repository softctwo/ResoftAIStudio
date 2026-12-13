"""Independent source totals across multiple postings, with exact additions and unique row identities."""

import unittest
from copy import deepcopy

from . import test_delta_lookup


class Rollup(unittest.TestCase):
    def setUp(self):
        self.t = t = test_delta_lookup.Lookup()
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.b = t.setup()

    def config(self, raw="k,12000,A\nl,10500,B\nm,5500,C\nk,-2000,D\nm,0,E", header="key,amt,票号", **extra):
        t = self.t
        src = t.source(raw, "底层流水.csv", header)
        return (
            t.cfg(source=src, aggregate=dict(method="sum", identity=["票号"], note="核实逐笔应计和红冲方向"))
            | extra
        )

    def apply(self, cfg, confirm=True, selection=None):
        b = self.b
        v = self.t.see(b, cfg)
        if selection is None:
            selection = [x["ref"] for x in v["rows"] if x["ready"]]
        b["form"] = self.t.op(
            "proofApply",
            self.t.maker,
            **b,
            config=cfg,
            selection=selection,
            token=v["token"],
            confirmed=True,
            aggregateConfirmed=confirm,
        )["form"]
        return v

    def test_exact_credit_and_debit_offset_and_independent_review(self):
        t = self.t
        cfg = self.config()
        self.assertEqual(
            t.see(self.b, {k: v for k, v in cfg.items() if k != "aggregate"})["states"],
            {"重复键": 2, "可带入": 1},
        )
        with self.assertRaisesRegex(ValueError, "冲销方向"):
            self.apply(cfg, False)
        cfg["aggregate"]["expected"] = 5
        view = self.apply(cfg)
        self.assertEqual(view["states"], {"可带入": 3})
        record = next(r for r in view["rows"] if r["lines"] == [2, 5])
        self.assertEqual(
            [record[k] for k in ("positive", "negative", "gross", "offset", "value", "raw", "hits", "last")],
            ["120", "-20", "140", "20", "100", "10000", 2, 5],
        )
        self.assertEqual(record["examples"][1], dict(line=5, ids=["D"], raw="-2000", value="-20"))
        self.assertEqual(sum(r["zeros"] for r in view["rows"]), 1)
        wrong = deepcopy(self.b)
        wrong["form"]["lookups"]["base"]["config"]["aggregate"]["note"] = "修改核算口径"
        with self.assertRaisesRegex(ValueError, "匹配依据"):
            t.op("save", t.maker, **wrong)
        proof = t.op("preview", t.maker, **self.b)
        self.assertFalse(proof["missing"])
        archived = t.send(self.b, t.maker)
        passed = t.sign("approve", archived, t.reviewer)
        self.assertEqual(passed["state"], "待验证")
        self.assertEqual(t.op("detail", id=passed["id"])["proof"]["matches"], proof["matches"])

    def test_group_rejected_for_duplicate_inside_outside_or_blank_id(self):
        for raw in [
            "k,1,A\nk,2,A\nl,0,C\nm,1,",
            "k,1,A\nz,1,A\nl,0,C\nm,1,",
            "z,1,A\nk,1,A\nl,0,C\nm,1,",
            ",1,A\nk,1,A\nl,0,C\nm,1,",
        ]:
            with self.subTest(raw=raw):
                v = self.t.see(self.b, self.config(raw))
                self.assertEqual(v["states"], {"流水标识重复": 1, "可带入": 1, "流水标识无效": 1})
                self.assertEqual((v["stats"]["badIds"], v["stats"]["duplicates"]), (1, 1))
                self.assertTrue(
                    all(not r.get("value") and "examples" not in r for r in v["rows"] if not r["ready"])
                )
        collision = self.config("k,1,001\nl,2,001\nm,3,001")
        self.assertEqual(self.t.see(self.b, collision)["states"], {"流水标识重复": 3})
        collision["aggregate"]["identity"] = ["key", "票号"]
        self.assertEqual(self.t.see(self.b, collision)["states"], {"可带入": 3})

    def test_period_control_total_signs_and_group_currency(self):
        raw = "k,10,X,20261130,CNY\nk,-10,Y,20261130,CNY\nk,20,X,20261031,CNY\nl,9,D,20261130,USD\nl,7,F,20261130,CNY\nm,8,G,20261130,CNY\nm,,H,20261130,CNY"
        cfg = self.config(raw, "key,amt,票号,日期,币种", day="日期", currency="币种")
        self.assertFalse(any(r["ready"] for r in self.t.see(self.b, cfg)["rows"]))
        cfg["onlyDay"] = True
        cfg["aggregate"]["expected"] = 8
        with self.assertRaisesRegex(ValueError, "7 条非空"):
            self.t.see(self.b, cfg)
        cfg["aggregate"]["expected"] = 7
        v = self.apply(cfg)
        self.assertEqual(v["states"], {"可带入": 1, "币种不符": 1, "金额无效": 1})
        self.assertEqual(v["stats"]["filtered"], 1)
        row = next(x for x in v["rows"] if x["ready"])
        self.assertEqual((row["value"], row["offset"], row["gross"]), ("0", "0.1", "0.2"))
        self.assertEqual(self.b["form"]["answers"][row["ref"]]["base"], "0")

    def test_configuration_rejected_and_no_fallback_to_partial(self):
        cfg = self.config()
        for patch in [
            dict(method="first"),
            dict(identity=None),
            dict(identity=["票号", "票号"]),
            dict(identity=["key"]),
            dict(identity=["金额"]),
            dict(identity=["amt"]),
            dict(note=" "),
            dict(expected=True),
            dict(expected=0),
            dict(identity=["1", "2", "3", "4", "5"]),
        ]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.t.see(self.b, cfg | dict(aggregate=cfg["aggregate"] | patch))
        for v in [None, True, {}, []]:
            with self.assertRaises(ValueError):
                self.t.see(self.b, cfg | dict(aggregate=v))

    def test_precision_distinct_ids_and_malformed_day(self):
        cfg = self.config(
            "k,900719925474099312345678.12345678,001,20261130\nk,-900719925474099312345678,1,20261130\nl,1,L,20260230\nm,1,M,",
            "key,amt,票号,日期",
            day="日期",
            onlyDay=True,
        )
        v = self.apply(cfg)
        self.assertEqual(v["states"], {"可带入": 1, "日期无效": 2})
        self.assertEqual(next(r["value"] for r in v["rows"] if r["ready"]), "0.0012345678")

    def test_different_matching_methods_do_not_double_count(self):
        t = self.t
        cfg = self.config()
        self.apply(cfg)
        ledger = cfg | dict(kind="ledger")
        with self.assertRaisesRegex(ValueError, "重复计算"):
            self.apply(ledger)
        del ledger["aggregate"]
        with self.assertRaisesRegex(ValueError, "重复计算"):
            t.apply(self.b, ledger)

    # Validation of the warm path must have the same force as on first use.
    def test_cached_result_checks_bytes_period_configuration_and_ownership(self):
        from . import delta_lookup, delta_scan, materials
        from unittest.mock import patch

        t = self.t
        cfg = self.config()
        with patch.object(delta_lookup, "scan_material", wraps=delta_lookup.scan_material) as work:
            v = t.see(self.b, cfg)
            v["rows"][0]["value"] = "改动已返回的结果"
            self.assertNotEqual(t.see(self.b, cfg)["rows"], v["rows"])
            self.assertEqual(work.call_count, 1)
            with t.s.db() as db:
                doc = materials.get(db, t.p, cfg["source"]["id"])
            f = materials.verify(t.s, t.p, doc)
            before = f.read_bytes()
            f.write_bytes(before.replace(b"12000", b"12001"))
            with self.assertRaisesRegex(ValueError, "校验值"):
                t.see(self.b, cfg)
            f.write_bytes(before)
            with patch.object(materials, "require_current", side_effect=ValueError("已过期")):
                with self.assertRaisesRegex(ValueError, "已过期"):
                    t.see(self.b, cfg)
            self.assertEqual(work.call_count, 1)
            t.see(self.b, cfg | dict(unit="元"))
            self.assertEqual(work.call_count, 2)
            with patch.object(delta_scan, "TTL", -1):
                self.apply(cfg)
            self.assertEqual(work.call_count, 4)

    def test_cold_save_releases_database_and_rechecks_revision(self):
        from . import delta_lookup, delta_scan
        from unittest.mock import patch

        t = self.t
        initial = t.op("save", t.maker, **self.b)
        self.b.update(t.req(initial))
        other = deepcopy(self.b)
        self.apply(self.config())
        fn = delta_lookup.scan_material

        def competing(*args):
            other["form"]["owner"] = "另一工位新保存"
            second = t.op("save", t.maker, **other)
            self.assertEqual(second["current"], 2)
            return fn(*args)

        with (
            patch.object(delta_scan, "TTL", -1),
            patch.object(delta_lookup, "scan_material", side_effect=competing),
        ):
            with self.assertRaisesRegex(ValueError, "版本已更新"):
                t.op("save", t.maker, **self.b)
        latest = t.op("detail", id=initial["id"])
        self.assertEqual(latest["proof"]["form"]["owner"], "另一工位新保存")
        self.assertNotIn("matches", latest["proof"])

    # The trace must be linked to the archived subset and leave other customer records out of downloads.
    def test_download_and_search_only_revision_selected_movements(self):
        import hashlib
        import json
        import zipfile
        import csv
        import io
        from . import team

        t = self.t
        raw = "l,300,outside-not-in-export\nm,300,unselected\nz,500,secret"
        raw += "\n" + "\n".join(f"k,{i},ID{i:05d}" for i in range(201)) + "\nk,1,=SENSITIVE"
        cfg = self.config(raw)
        v = t.see(self.b, cfg)
        ref = next(r["ref"] for r in v["rows"] if r["hits"] > 1)
        self.apply(cfg, selection=[ref])
        r = t.op("save", t.maker, **self.b)
        d = t.op("detail", id=r["id"])
        args = dict(id=r["id"], revision=1, kind="base", proof=d["proof"]["digest"])
        t.check_documents(r)
        for op in ("proofLines", "proofTrail"):
            with self.assertRaises(team.Denied):
                t.op(op, t.guest, **args, ref=ref)
            for patch in (dict(proof=""), dict(revision=True), dict(revision=2), dict(kind="before")):
                with self.assertRaises(ValueError):
                    t.op(op, t.maker, **(args | patch), ref=ref)
        for page, size in [(1, 100), (2, 100), (3, 2)]:
            info = t.op("proofLines", t.reviewer, **args, ref=ref, page=page)
            self.assertEqual(len(info["items"]), size)
            self.assertEqual(info["total"], 202)
            self.assertEqual(info["items"][0]["line"], 5 + (page - 1) * 100)
        read = t.op("proofLines", t.reviewer, **args, ref=ref, query="id00106")
        self.assertEqual((read["total"], read["items"][0]["value"]), (1, "1.06"))
        with self.assertRaisesRegex(ValueError, "未在"):
            t.op("proofLines", t.reviewer, **args, ref=next(r["ref"] for r in v["rows"] if r["ref"] != ref))
        result = t.op("proofTrail", t.reviewer, **args)
        with result.stream as f, zipfile.ZipFile(f) as z:
            self.assertIsNone(z.testzip())
            manifest = json.loads(z.read("manifest.json"))
            self.assertEqual(manifest["revision"]["digest"], r["digest"])
            for item in manifest["files"]:
                self.assertEqual(hashlib.sha256(z.read(item["name"])).hexdigest(), item["sha256"])
            payload = z.read("引用流水.csv").decode("utf-8-sig")
            table = list(csv.reader(io.StringIO(payload)))
            self.assertEqual(len(table), 203)
            self.assertNotIn("secret", payload)
            self.assertNotIn("unselected", payload)
            self.assertNotIn("outside-not-in-export", payload)
            self.assertEqual(table[-1][3], "'=SENSITIVE")

    # The review is separate from the original alert and must not be backdated into an earlier file.
    def test_decision_scope_in_excel_and_word(self):
        import zipfile

        t = self.t
        self.apply(self.config())
        record = t.send(self.b, t.maker)
        record = t.sign("approve", record, t.reviewer, receipt="复核回执 RR-307")
        for op in ("excel", "word"):
            for revision in (1, 2):
                report = t.op(op, t.reviewer, id=record["id"], revision=revision)
                with report.stream as f, zipfile.ZipFile(f) as book:
                    xml = "".join(book.read(n).decode() for n in book.namelist() if n.endswith(".xml"))
                    self.assertIn("编制时调整核查", xml)
                    self.assertIn("流水汇总", xml)
                    self.assertEqual("复核记录" in xml, revision == 2)
                    self.assertEqual("复核回执 RR-307" in xml, revision == 2)

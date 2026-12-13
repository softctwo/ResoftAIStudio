"""Run actual filtered, grouped extracts with separate findings, lineage and outputs."""

import base64
import io
from copy import deepcopy
from zipfile import ZipFile
from unittest import TestCase
from unittest.mock import patch

from . import access, extract_groups, extracts, mapping_store, team, materials, mapping_excel, etl_group_lab
from . import test_extracts as ts

HEAD = "账号,branch_no,gl_item,ccy,balance_fen,biz_date,record_type\n"
DATA = HEAD + "0001,001,code,cny,12980,20261130,A\n0002,001,code,cny,abc,20261130,B\n"


def ledger(count=2, separate=False):
    book = ts.example()
    scenes = book["sheets"][2]["rows"]
    links = book["sheets"][3]["rows"]
    src = book["sheets"][4]["rows"]
    scenes[3][3] = "biz_date=:day8 AND record_type='A'"
    if separate:
        src.extend([["代理", *r[1:]] for r in src if r[1] == "T_LEDGER"])
    template = [r for r in links if r[0] == "S03"]
    for i in range(1, count):
        key = f"S{i + 3:02d}"
        code = "B" if i == 1 else f"X{i:02d}"
        scenes.append([key, "T02", "代理 " + code, f"biz_date=:day8 AND record_type='{code}'", "代理组"])
        for r in template:
            links.append([key, r[1], "代理" if separate else r[2], *r[3:]])
    return book


def inputs(plan, docs):
    return [
        dict(
            key=s["key"],
            source=dict(id=doc["id"]),
            columns={f: "账号" if f == "acct_no" else f for f in s["fields"]},
        )
        for s, doc in zip(plan["sources"], docs, strict=True)
    ]


class Groups(TestCase):
    setUp = ts.ExtractTests.setUp
    upload = ts.ExtractTests.upload
    op = ts.ExtractTests.op
    done = ts.ExtractTests.done

    def demo(self):
        with self.op("groupLab").stream as stream, ZipFile(stream) as zip:
            self.assertEqual(len(zip.namelist()), 9)
            workbook = zip.read("01-贷款余额-访谈初稿.xlsx")
            info = mapping_excel.read_workbook("演练.xlsx", base64.b64encode(workbook).decode())
            mapping_store.save(
                self.s, self.p, dict(name="演练.xlsx", sheets=info["sheets"]), 1, "合成贷款演练"
            )
            files = {}
            for name in zip.namelist():
                if name.endswith(".csv"):
                    data = zip.read(name)
                    files[int(name[:2])] = materials.store(self.s, self.p, name, len(data), io.BytesIO(data))
        return files

    def submit_lab(self, material, scenes=None):
        review = self.op("review", version=2)
        args = dict(version=2, digest=review["digest"], scenes=scenes or ["LOAN_A", "LOAN_B"])
        plan = self.op("groupPlan", **args)
        s = plan["sources"][0]
        binding = dict(key=s["key"], source=dict(id=material["id"]), columns={f: f for f in s["fields"]})
        args.update(scope=plan["scope"], bindings=[binding])
        check = self.op("groupCheck", **args)
        self.assertTrue(check["bindings"][0]["demo"])
        return self.op("groupStart", **args, token=check["token"], note="合成贷款演练测试分组")

    def test_practice_archive_with_a_staged_fault_and_cross_scene_conflicts(self):
        files = self.demo()
        self.assertEqual(set(files), set(range(2, 9)))
        with self.s.db() as db:
            for doc in files.values():
                self.assertTrue(materials.is_exercise(db, self.p, doc["sha"]))
        initial = self.submit_lab(files[2])
        a = self.done(initial["keys"][0])
        b = self.done(initial["keys"][1], "blocked")
        self.assertEqual((a["rows"], b["rows"], b["issues"]), (6, 6, 1))
        self.assertTrue(a["demo"] and b["demo"])
        self.assertIn("金额待核", str(self.op("records", id=b["id"], issues=True)))
        for source in [files[3], files[7]]:
            g = self.submit_lab(source)
            first = self.done(g["keys"][0])
            second = self.done(g["keys"][1])
            self.assertEqual(first["rows"], 6)
            self.assertEqual(second["rows"], 6 if source == files[3] else 5)
            self.assertEqual(second["summary"]["headers"], etl_group_lab.TARGET)
            row = self.op("records", id=second["id"])["items"][1]["values"]
            self.assertEqual(str(row[0]), "000008")
            self.assertEqual(str(row[4]), "8126.36")
            self.assertEqual(row[5], etl_group_lab.DAY)

    def prepare(self, separate=False, book=None, raw=DATA):
        mapping_store.save(self.s, self.p, book or ledger(separate=separate), 1, "添加新场景")
        review = self.op("review", version=2)
        args = dict(version=2, digest=review["digest"], scenes=["S03", "S04"])
        plan = self.op("groupPlan", **args)
        self.source = self.upload(raw)
        self.design = plan
        args.update(scope=plan["scope"], bindings=inputs(plan, [self.source] * len(plan["sources"])))
        check = self.op("groupCheck", **args)
        return args | dict(note="合成场景分别核对，确认授权", token=check["token"])

    def test_once_per_table_real_filters_error_isolation_and_retest(self):
        args = self.prepare()
        self.assertEqual(len(args["bindings"]), 1)
        self.assertEqual(self.design["references"], 2)
        self.assertIn("record_type", args["bindings"][0]["columns"])
        g = self.op("groupStart", **args)
        one = self.done(g["keys"][0])
        two = self.done(g["keys"][1], "blocked")
        for idx, r in enumerate([one, two], 1):
            self.assertEqual(r["summary"]["rows"], 1)
            self.assertEqual(r["summary"]["excluded"], 1)
            self.assertEqual(r["group"]["index"], idx)
            self.assertEqual(r["group"]["id"], g["id"])
            self.assertEqual(r["group"]["token"], args["token"])
            self.assertEqual(r["id"], r["family"])
        self.assertEqual(self.op("records", id=one["id"])["items"][0]["values"][0], "0001")
        self.assertTrue(one["output"])
        self.assertFalse(two["output"])
        self.assertTrue(two["tickets"])
        history = self.op("groupList")
        self.assertEqual((history[0]["active"], history[0]["blocked"], history[0]["ready"]), (0, 1, 1))
        st = self.op("groupStatus", id=g["id"])
        self.assertEqual([r["id"] for r in st["items"]], g["keys"])
        self.assertNotEqual(st["items"][0]["where"], st["items"][1]["where"])
        self.assertEqual(st["items"][0]["inputs"][0]["sha"], self.source["sha"])
        # Individual retest still belongs to its original series and cannot rewrite a group receipt.
        sample = deepcopy(args["bindings"][0])
        sample["key"] = "t_ledger"
        sample["source"]["id"] = self.upload(DATA.replace("abc", "451"))["id"]
        new = self.op(
            "submit", parent=two["id"], version=2, scene="S04", bindings=[sample], digest=args["digest"]
        )
        self.assertEqual(self.done(new["id"])["family"], two["id"])
        self.assertEqual(self.op("groupStatus", id=g["id"]), st)
        with self.assertRaisesRegex(ValueError, "找不到"):
            self.op("groupStatus", id=g["id"], project=self.q)

    def test_homonyms_need_two_choices_and_explicit_confirmation_for_a_shared_document(self):
        args = self.prepare(separate=True)
        self.assertEqual([s["system"] for s in self.design["sources"]], ["核心", "代理"])
        self.assertEqual(len(args["bindings"]), 2)
        self.assertEqual(len(self.op("groupCheck", **args)["reused"]), 1)
        with self.assertRaisesRegex(ValueError, "跨表"):
            self.op("groupStart", **args)
        g = self.op("groupStart", acceptShared=True, **args)
        self.done(g["keys"][0])
        self.done(g["keys"][1], "blocked")
        self.assertEqual(self.op("groupStatus", id=g["id"])["group"]["shared"], 1)

    def test_only_union_fields_in_one_input_scene_subsets_are_kept(self):
        book = ledger()
        book["sheets"][2]["rows"][4][3] = "biz_date=:day8"
        args = self.prepare(book=book)
        self.assertEqual([r["size"] for r in self.design["sources"][0]["refs"]], [7, 6])
        g = self.op("groupStart", **args)
        a = self.done(g["keys"][0])
        b = self.done(g["keys"][1], "blocked")
        self.assertIn("record_type", a["config"]["bindings"][0]["columns"])
        self.assertNotIn("record_type", b["config"]["bindings"][0]["columns"])
        p = self.op("groupPlan", **(args | dict(scenes=["S01", "S03"])))
        aux = next(s for s in p["sources"] if s["table"] == "T_ADDR")
        self.assertEqual(aux["refs"][0]["role"], "关联表")
        self.assertIn("cust_id", aux["fields"])

    def test_stale_digest_malformed_headers_foreign_material_and_hold_no_partials(self):
        args = self.prepare()
        for invalid in (
            {"scenes": []},
            {"scenes": ["S03", "S03"]},
            {"scenes": ["S01", "S02"]},
            {"scenes": ["S03", "S99"]},
            {"scenes": list(map(str, range(51)))},
            {"digest": "x"},
            {"metaTag": "x"},
            {"token": "x"},
            {"scope": "x"},
            {"date": "2026-11-29"},
            {"scenes": ["S04", "S03"]},
            {"bindings": []},
            {"confirmed": False},
            {"note": ""},
        ):
            with self.assertRaises(ValueError, msg=invalid):
                self.op("groupStart", **(args | invalid))
        for f in [
            lambda b: b.update(key="oops"),
            lambda b: b["columns"].update(acct_no="不存在"),
            lambda b: b["columns"].update(acct_no="branch_no"),
            lambda b: b["columns"].pop("record_type"),
            lambda b: b["source"].update(id=self.upload(DATA, self.q)["id"]),
            lambda b: b["source"].update(id=self.upload(DATA.replace("0001", "1111"))["id"]),
            lambda b: b["source"].update(id=self.upload(HEAD)["id"]),
            lambda b: b["source"].update(header=3),
        ]:
            bad = deepcopy(args)
            f(bad["bindings"][0])
            with self.assertRaises(ValueError):
                self.op("groupStart", **bad)
        self.assertFalse(self.op("runs"))
        self.assertFalse(self.op("groupList"))

    def test_concurrency_and_atomic_admission(self):
        args = self.prepare()
        original = extracts.enqueue

        def fail_second(*a, **kw):
            if kw["group"]["index"] == 2:
                raise ValueError("第二项模拟失败")
            original(*a, **kw)

        with (
            patch.object(extracts, "enqueue", side_effect=fail_second),
            self.assertRaisesRegex(ValueError, "第二项"),
        ):
            self.op("groupStart", **args)
        with self.s.db() as db:
            for table in ("tasks", "extract_runs"):
                self.assertEqual(
                    db.execute(f"SELECT count(*) FROM {table} WHERE project=?", (self.p,)).fetchone()[0], 0
                )
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM material_uses WHERE material=?", (self.source["id"],)
                ).fetchone()[0],
                0,
            )
        with patch.object(self.s.workers, "submit") as submit:
            group = self.op("groupStart", **args)
            self.assertEqual(group, self.op("groupStart", **args))
            self.assertEqual(submit.call_count, 1)
            latest = self.op("groupCheck", **args)
            with self.assertRaisesRegex(ValueError, "相同联调"):
                self.op("groupStart", **(args | dict(token=latest["token"])))
            with self.assertRaisesRegex(ValueError, "相同联调"):
                self.op(
                    "submit",
                    version=2,
                    digest=args["digest"],
                    bindings=[args["bindings"][0] | dict(key="t_ledger")],
                )
            with self.assertRaises(ValueError):
                self.op("groupStop", id=group["id"], confirmed=False)
            with self.assertRaises(ValueError):
                self.op("groupStop", id=group["id"], project=self.q)
            st = self.op("groupStop", id=group["id"])
            self.assertTrue(all(x["state"] == "stopping" for x in st["items"]))
        extract_groups.run(self.s, self.p, group["keys"])
        self.assertTrue(all(r["state"] == "cancelled" for r in self.op("runs")))

    def test_idempotent_after_completion_but_separate_explicit_preflight_can_run_again(self):
        args = self.prepare(raw=DATA.replace("abc", "450"))
        first = self.op("groupStart", **args)
        for k in first["keys"]:
            self.done(k)
        self.assertEqual(first, self.op("groupStart", **args))
        self.assertEqual(len(self.op("runs")), 2)
        with self.assertRaisesRegex(ValueError, "已提交"):
            self.op("groupStart", **(args | dict(note="换理由")))
        next_token = self.op("groupCheck", **args)["token"]
        second = self.op("groupStart", **(args | dict(token=next_token)))
        self.assertNotEqual(first["id"], second["id"])
        for k in second["keys"]:
            self.done(k)
        self.assertEqual(len(self.op("runs")), 4)

    def test_executor_shutdown_and_team_guard(self):
        args = self.prepare()
        member = team.Principal("u", "复核岗", False, {self.p: "reviewer"})
        for op in ["groupCheck", "groupStart", "groupStop"]:
            with self.assertRaises(team.Denied):
                access.guard(self.s, member, "/api/extract", dict(op=op, project=self.p))
        for op in ["groupList", "groupStatus", "groupPlan"]:
            access.guard(self.s, member, "/api/extract", dict(op=op, project=self.p))
        with (
            patch.object(self.s.workers, "submit", side_effect=RuntimeError),
            self.assertRaisesRegex(ValueError, "队列"),
        ):
            self.op("groupStart", **args)
        self.assertTrue(all(r["state"] == "failed" for r in self.op("runs")))

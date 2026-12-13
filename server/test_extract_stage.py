"""Shared staging must preserve original semantics, issue isolation and row anchors."""

from unittest import TestCase
from unittest.mock import patch

from . import extract_stage, extracts, mapping_store, materials
from . import test_extract_groups as g, test_extracts as ts


class Stage(TestCase):
    setUp = g.Groups.setUp
    op = g.Groups.op
    prepare = g.Groups.prepare
    upload = g.Groups.upload
    done = g.Groups.done

    def start(self, args):
        with patch.object(self.s.workers, "submit") as queue:
            group = self.op("groupStart", **args)
        fn, *params = queue.call_args.args
        fn(*params)
        self.assertFalse(list((self.s.root / self.p / "extracts").glob(".group-*")))
        return group["keys"]

    def test_two_filters_load_once_checked_per_scene_preserve_order_and_aliases(self):
        raw = g.DATA.replace("abc", "10") + "0003,001,code,cny,32,20261130,A\n"
        args = self.prepare(raw=raw)
        with (
            patch.object(materials, "table", wraps=materials.table) as reads,
            patch.object(materials, "verify", wraps=materials.verify) as checks,
        ):
            first, second = self.start(args)
            self.assertEqual(reads.call_count, 1 + 1)  # submission preflight, then exactly one full load
            self.assertEqual(checks.call_count, 1 + 2)
        a, b = self.done(first), self.done(second)
        self.assertEqual(a["summary"]["sources"][0]["stage"], "first")
        self.assertEqual(b["summary"]["sources"][0]["stage"], "reuse")
        status = self.op("groupStatus", id=a["group"]["id"])["items"]
        self.assertEqual([(s["loaded"], s["cached"]) for s in status], [(1, 0), (0, 1)])
        self.assertEqual([r["line"] for r in self.op("records", id=first)["items"]], [2, 4])
        self.assertEqual(self.op("records", id=second)["items"][0]["line"], 3)
        for run in (a, b):
            cfg = run["config"]
            key = self.op(
                "submit", version=2, digest=cfg["digest"], scene=run["scene"], bindings=cfg["bindings"]
            )["id"]
            single = self.done(key)
            self.assertNotIn("stage", single["summary"]["sources"][0])
            self.assertEqual(run["output"]["sha"], single["output"]["sha"])
            self.assertEqual(self.op("records", id=run["id"]), self.op("records", id=key))

    def test_bound_column_union_preserves_a_filter_not_in_the_first_contract(self):
        book = g.ledger()
        book["sheets"][2]["rows"][3][3] = "biz_date=:day8 AND branch_no='001'"
        args = self.prepare(book=book, raw=g.DATA.replace("0002,001", "0002,002").replace("abc", "10"))
        first, second = self.start(args)
        a, b = self.done(first), self.done(second)
        self.assertNotIn("record_type", a["config"]["bindings"][0]["columns"])
        self.assertIn("record_type", b["config"]["bindings"][0]["columns"])
        self.assertEqual(b["summary"]["sources"][0]["stage"], "reuse")
        self.assertEqual(a["rows"], b["rows"])
        self.assertEqual(self.op("records", id=second)["items"][0]["values"][0], "0002")

    def prepare_join(self, extra=""):
        book = ts.example()
        rows = book["sheets"][2]["rows"]
        rows[1][3] = "CUST_ID='01'"
        rows.append(["S11", "T01", "其他客户", "CUST_ID='02'", "数据组"])
        links = book["sheets"][3]["rows"]
        links.extend([["S11", *v[1:]] for v in links if v[0] == "S01"])
        mapping_store.save(self.s, self.p, book, 1, "两组客户")
        args = dict(version=2, scenes=["S01", "S11"], digest=self.op("review", version=2)["digest"])
        plan = self.op("groupPlan", **args)
        cols = plan["sources"][0]["fields"]
        data = dict(ID_TYPE="A", PHONE="", OPEN_DATE="20261129", CAP_FEN="12345", CCY="cny")
        a = self.upload(
            ",".join(cols)
            + "\n"
            + ",".join(data.get(c, "01") for c in cols)
            + "\n"
            + ",".join((data | dict(CUST_ID="02", PHONE="primary")).get(c, "02") for c in cols)
        )
        b = self.upload("CUST_ID,MOBILE\n02,second\n01,phone\n" + extra)
        args.update(scope=plan["scope"], bindings=g.inputs(plan, [a, b]))
        return args | dict(token=self.op("groupCheck", **args)["token"], note="两个客户分场景测试")

    def test_primary_and_left_join_keep_order_backup_and_cardinality(self):
        args = self.prepare_join()
        with patch.object(materials, "table", wraps=materials.table) as read:
            a, b = self.start(args)
            self.assertEqual(read.call_count, 2 + 2)
        for key, lines, value in [(a, [2, 3], "phone"), (b, [3, 2], "primary")]:
            item = self.op("records", id=key)["items"][0]
            self.assertEqual(item["refs"], lines)
            self.assertEqual(item["values"][7], value)
        self.assertEqual([r["stage"] for r in self.done(b)["summary"]["sources"]], ["reuse", "reuse"])

    def test_duplicate_related_key_is_blocked_in_every_projection(self):
        args = self.prepare_join("02,extra\n")
        for key in self.start(args):
            row = self.done(key, "blocked")
            self.assertFalse(row["output"])
            self.assertEqual(row["issues"], 2)
            self.assertEqual(row["summary"]["groups"][0]["reason"], "关联键重复")

    def test_when_attach_limit_is_reached_remaining_tables_are_loaded_normally(self):
        args = self.prepare_join()
        with (
            patch.object(extract_stage, "LIMIT", 1),
            patch.object(materials, "table", wraps=materials.table) as read,
        ):
            _, b = self.start(args)
            self.assertEqual(read.call_count, 2 + 3)
        self.assertEqual([r.get("stage") for r in self.done(b)["summary"]["sources"]], ["reuse", None])

    def test_change_of_original_or_cache_does_not_return_a_stale_second_result(self):
        args = self.prepare(raw=g.DATA.replace("abc", "10"))
        real = extracts.execute
        calls = []

        def alter(*args, shared):
            real(*args, shared=shared)
            calls.append(True)
            if len(calls) == 1:
                cache = next(iter(shared.cache.values()))
                cache[0].write_bytes(b"bad")

        with patch.object(extracts, "execute", side_effect=alter):
            a, b = self.start(args)
        self.done(a)
        self.assertIn("临时库摘要", self.done(b, "failed")["step"])
        calls.clear()

        def alter_original(*args, shared):
            real(*args, shared=shared)
            calls.append(True)
            if len(calls) == 1:
                materials._path(self.s, self.p, self.source).write_bytes(b"bad")

        args["token"] = self.op("groupCheck", **args)["token"]
        with patch.object(extracts, "execute", side_effect=alter_original):
            a, b = self.start(args)
        self.done(a)
        self.assertIn("校验值", self.done(b, "failed")["step"])

    def test_different_systems_do_not_share_the_same_document_cache(self):
        args = self.prepare(separate=True, raw=g.DATA.replace("abc", "10"))
        with patch.object(materials, "table", wraps=materials.table) as read:
            a, b = self.start(args | dict(acceptShared=True))
            self.assertEqual(read.call_count, 1 + 2)
        for key in (a, b):
            self.assertNotIn("stage", self.done(key)["summary"]["sources"][0])

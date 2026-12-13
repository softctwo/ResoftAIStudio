"""Do not collapse distinct textual transitions when selecting an investigation across pages."""

from unittest import TestCase

from . import test_delta_queue as queue, test_wire as wire, test_batches as batches, delta_pairs


class Pairs(TestCase):
    setUp = queue.Queue.setUp
    call = queue.Queue.call
    start = queue.Queue.start
    done = queue.Queue.done
    source = queue.Queue.source
    config = queue.Queue.config
    upload = queue.Queue.upload
    items = queue.Queue.items
    scope = queue.Queue.scope
    op = queue.Queue.op
    work = queue.Queue.work
    args = queue.Queue.args
    overview = queue.Queue.overview
    rows = queue.Queue.rows
    execute = queue.Queue.execute
    plan = queue.Queue.plan

    def sample(self, n=2):
        left = []
        right = []
        for i in range(n):
            for j, (a, b) in enumerate([("02", "01"), ("02", "01"), ("1", "01"), ("02", "03"), ("", "02")]):
                k = f"L{i:05}{j}"
                left.append(f"{k},{100 + (-1 if i % 2 else 1)},{a}")
                right.append(f"{k},100,{b}")
        r = self.start(
            self.config("\n".join(left), "\n".join(right), "key,amt,tag", fields=[batches.pair("tag")])
        )
        (g,) = self.overview(r)["items"]
        return r, g

    def pairs(self, r, g, **options):
        return self.op("patternPairs", pattern=g["stamp"], **self.args(r), **options)

    def test_ambiguity_counts_on_full_filtered_scope_and_subset_pages(self):
        r, g = self.sample()
        data = self.pairs(r, g, person=self.guest)
        self.assertEqual(
            [data[k] for k in ("combinations", "population", "splits", "merges", "missing")], [4, 10, 1, 1, 2]
        )
        self.assertEqual([item["n"] for item in data["items"]], [4, 2, 2, 2])
        top = data["items"][0]
        self.assertEqual((top["left"], top["right"], top["merge"], top["split"]), ("02", "01", 2, 2))
        for rel, count in [("split", 6), ("merge", 6), ("missing", 2)]:
            s = self.pairs(r, g, relation=rel)
            self.assertEqual((s["population"], s["matched"]), (10, count))
        self.assertEqual(self.pairs(r, g, q="03")["matched"], 2)
        part = self.pairs(r, g, page=2, size=1)["items"][0]
        self.assertEqual(part["hint"], "前导零不同")
        self.assertEqual(self.pairs(r, g, direction="lower")["population"], 5)
        empty = self.pairs(r, g, direction="equal")
        self.assertEqual((empty["population"], empty["total"], empty["items"]), (0, 0, []))
        null = self.pairs(r, g, relation="missing")["items"][0]
        self.assertEqual(null["left"], "")
        self.assertEqual(self.rows(r, g, pair=null)["total"], 2)

    def test_current_and_past_owners_cannot_cross_the_value_filter(self):
        r, g = self.sample(324)
        top = self.pairs(r, g)["items"][0]
        selected = self.rows(r, g, direction="higher", pair=top, pick=300, state="todo")
        self.assertEqual((selected["total"], len(selected["keys"])), (324, 300))
        self.assertTrue(all(k.endswith(('0"]', '1"]')) for k in selected["keys"]))
        work = self.work(dict(run=r["id"], view="results", keys=selected["keys"]))
        self.op("save", **work)
        more = self.rows(r, g, direction="higher", pair=top, state="todo", pick=300)
        self.assertEqual(len(more["keys"]), 24)
        self.assertFalse(set(more["keys"]) & set(selected["keys"]))
        self.assertEqual(self.pairs(r, g, state="active")["combinations"], 1)
        self.assertEqual(self.pairs(r, g, state="todo", direction="higher")["population"], 510)
        self.assertEqual(self.rows(r, g, pair=top, state="active", size=50, page=6)["total"], 300)

    def test_wire_spaces_case_control_chars_and_zeroes_are_literal(self):
        raw = ["a, 1", "b,  1", "c,ab", "d,01", "e,10%", "f, １", 'g,"a,b"', "h,α_"]
        base = ["a,1", "b,1", "c,AB", "d,1", "e,10", "f,１", "g,b", "h,α"]
        r = self.execute(self.plan("\n".join(raw), "\n".join(base)))
        (g,) = self.overview(r)["items"]
        data = self.pairs(r, g)
        self.assertEqual(data["combinations"], 8)
        self.assertEqual(self.pairs(r, g, q="%")["matched"], 1)
        self.assertEqual(self.pairs(r, g, q="_")["matched"], 1)
        self.assertEqual(self.pairs(r, g, q="Ab")["matched"], 1)
        pairs = {p["left"]: p for p in data["items"]}
        for token, expected in [(" 1", "a"), ("  1", "b"), ("a,b", "g"), ("01", "d")]:
            page = self.rows(r, g, pair=pairs[token])
            self.assertEqual([x["key"] for x in page["items"]], [[expected]])
        self.assertEqual(pairs["ab"]["hint"], "英文大小写不同")
        self.assertEqual(pairs[" 1"]["hint"], "首尾空白不同")
        self.assertEqual(pairs["01"]["hint"], "前导零不同")

    def test_wire_contract_ordinals_do_not_confuse_day_money_or_currency(self):
        cols = [
            wire.column(k, m)
            for k, m in [
                ("日期", "day"),
                ("amt", "money"),
                ("id", "key"),
                ("x", "omit"),
                ("币种", "currency"),
                ("status", "text"),
            ]
        ]
        cols[3]["note"] = "内部流水号"
        plan = self.plan(
            "20261130,12.00,A,0,USD,01", "20261130,13,A,5,CNY,1", "日期,amt,id,x,币种,status", cols
        )
        r = self.execute(plan)
        (g,) = self.overview(r)["items"]
        self.assertEqual(len(g["fields"]), 3)
        for i, (field, _) in enumerate(g["fields"]):
            data = self.pairs(r, g, focus=i)
            (a,) = data["items"]
            expected = {"amt": "12.00", "币种": "USD", "status": "01"}[field]
            self.assertEqual(a["left"], expected)
            item = self.rows(r, g, pair=a, focus=i)["items"][0]
            self.assertEqual(item["evidence"]["left"], expected)
            with self.assertRaisesRegex(ValueError, "变化"):
                self.rows(r, g, pair=a, focus=(i + 1) % 3)

    def test_raw_value_bound_to_project_run_and_exact_pattern(self):
        first, g = self.sample()
        second, h = self.sample()
        selected = self.pairs(first, g)["items"][0]
        invalid = [
            None,
            False,
            dict(left=2),
            dict(left="01", right=[]),
            selected | dict(left=" 02"),
            selected | dict(stamp="x"),
        ]
        for value in invalid[1:]:
            with self.assertRaises(ValueError):
                self.rows(first, g, pair=value)
        with self.assertRaisesRegex(ValueError, "变化"):
            self.rows(second, h, pair=selected)
        for val in [
            dict(relation="*"),
            dict(relation=[]),
            dict(size=60),
            dict(pick=30, state="todo"),
            dict(pair=selected),
        ]:
            with self.assertRaises(ValueError):
                self.pairs(first, g, **val)
        missing = self.start(self.config("A,1\nB,2", "A,1"))
        with self.assertRaisesRegex(ValueError, "双侧证据"):
            self.pairs(missing, self.overview(missing)["items"][0])

    def test_group_columns_and_independent_rule_violations(self):
        cfg = self.config(
            "a,10,一部,N\nb,11,一部,Y",
            "a,10,二部,N\nb,11,二部,Y",
            "key,amt,org,tag",
            groups=[batches.pair("org")],
            rules=[batches.rule("enum", "N")],
        )
        r = self.start(cfg)
        (a,) = self.overview(r, q="Tenum")["items"]
        (pair,) = self.pairs(r, a)["items"]
        self.assertEqual((pair["right"], pair["left"]), ("二部", "一部"))
        with self.assertRaisesRegex(ValueError, "双侧证据"):
            self.pairs(r, a, focus=1)
        self.assertIn("原值相同", delta_pairs.cue("17", "17"))

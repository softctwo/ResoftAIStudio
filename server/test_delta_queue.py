"""Group observed effects while keeping one investigation and one owner per original key."""

from unittest import TestCase
from unittest.mock import patch

from . import batches, delta_index, test_deltas as demo, test_wire as wire, team
from .test_batches import pair, rule


class Queue(TestCase):
    setUp = demo.Workflow.setUp
    call = demo.Workflow.call
    start = demo.Workflow.start
    done = demo.Workflow.done
    again = demo.Workflow.again
    source = demo.Workflow.source
    config = demo.Workflow.config
    upload = demo.Workflow.upload
    items = demo.Workflow.items
    scope = demo.Workflow.scope
    op = demo.Workflow.op
    work = demo.Workflow.work
    send = demo.Workflow.send
    sign = demo.Workflow.sign
    req = demo.Workflow.req
    execute = wire.WireTest.execute
    plan = wire.WireTest.plan

    def args(self, run):
        return dict(run=run["id"], sha=run["sha"])

    def overview(self, run, **filters):
        return self.op("patterns", **(self.args(run) | filters))

    def rows(self, run, group, **filters):
        return self.op("patternRows", **(self.args(run) | dict(pattern=group["stamp"]) | filters))

    def test_direction_filters_and_lifecycle_exclude_prior_work(self):
        body = self.work()
        run = self.run1
        g = self.overview(run, person=self.guest)
        (a,) = g["items"]
        self.assertEqual([a[k] for k in ("higher", "lower", "blocked", "equal", "todo")], [1, 2, 0, 0, 3])
        keys = self.rows(run, a, state="todo", direction="lower", pick=2)["keys"]
        self.assertEqual(set(keys), {'["k"]', '["m"]'})
        rows = self.rows(run, a, state="todo", direction="higher")
        self.assertEqual(rows["items"][0]["key"], ["l"])
        self.assertFalse(self.rows(run, a, direction="equal")["items"])
        r = self.send(body, self.maker)
        self.assertEqual(self.overview(run)["active"], 3)
        self.assertEqual(self.overview(run, state="todo")["bundles"], 0)
        self.assertFalse(self.rows(run, a, state="todo", pick=300)["keys"])
        self.assertEqual(self.rows(run, a, state="active")["items"][0]["case"]["id"], r["id"])
        approved = self.sign("approve", r, self.reviewer)
        newer = self.again(run, "k,100\nl,105\nm,55")
        self.assertEqual(self.overview(newer)["bundles"], 0)
        self.sign("verify", approved, self.reviewer, retest=newer["id"], sha=newer["sha"])
        self.assertEqual(self.overview(run)["verified"], 3)
        self.assertFalse(self.rows(run, a, state="active")["items"])
        self.assertEqual(self.rows(run, a, state="verified")["total"], 3)

    def test_queue_pages_and_batched_selection_never_close_unselected_keys(self):
        cfg = self.config(
            "\n".join(f"{i:04},99" for i in range(677)), "\n".join(f"{i:04},98" for i in range(677))
        )
        run = self.start(cfg)
        g = self.overview(run)["items"][0]
        self.assertEqual(g["total"], 677)
        chosen = set()
        for count in [300, 300, 77]:
            current = self.rows(run, g, state="todo", pick=300)["keys"]
            self.assertEqual(len(current), count)
            self.assertFalse(chosen.intersection(current))
            chosen.update(current)
            s = dict(run=run["id"], view="results", keys=current)
            self.op("save", **self.work(s))
            self.assertEqual(self.overview(run)["todo"], 677 - len(chosen))
        self.assertEqual(len(chosen), 677)
        self.assertEqual(self.rows(run, g, state="active", page=7, size=100)["items"][-1]["key"], ["0676"])
        self.assertEqual(self.overview(run)["verified"], 0)

    def test_void_and_stale_selections_only_return_available_keys(self):
        self.work()
        run = self.run1
        g = self.overview(run)["items"][0]
        scope = dict(run=run["id"], view="results", keys=self.rows(run, g, state="todo", pick=1)["keys"])
        form = self.work(scope)
        r = self.op("save", **form)
        nxt = self.rows(run, g, state="todo", pick=1)["keys"]
        self.assertNotEqual(nxt, scope["keys"])
        with self.assertRaisesRegex(ValueError, "已有调查"):
            self.op("save", **form)
        self.sign("void", r, receipt="选错记录")
        self.assertEqual(self.rows(run, g, state="todo", pick=1)["keys"], scope["keys"])

    def test_wire_columns_after_fifth_tag_are_not_merged(self):
        header = "i,a,b,c,d,e,f%,g_"
        columns = [wire.column(k, "key" if k == "i" else "text") for k in header.split(",")]
        run = self.execute(
            self.plan(
                "01,x,x,x,x,x,x,0\n02,x,x,x,x,x,0,x", "01,0,0,0,0,0,0,0\n02,0,0,0,0,0,0,0", header, columns
            )
        )
        a, b = self.overview(run)["items"]
        self.assertEqual(a["tags"], b["tags"])
        self.assertEqual(a["blocked"], 1)
        self.assertNotEqual(a["fields"], b["fields"])
        sixth = self.rows(run, a, focus=5)
        self.assertEqual(sixth["focus"]["left"], "f%")
        cell = sixth["items"][0]["evidence"]
        self.assertEqual((cell["left"], cell["right"]), ("x", "0"))
        self.assertEqual(cell["ll"], cell["rl"])
        with self.assertRaisesRegex(ValueError, "差异字段"):
            self.rows(run, b, focus=6)
        self.assertEqual(self.overview(run, q="%")["bundles"], 1)
        self.assertEqual(self.overview(run, q="G_")["items"][0]["fields"][-1][0], "g_")
        self.assertEqual(self.overview(run, q="fields")["total"], 0)
        self.assertEqual(self.overview(run, size=1, page=2)["items"], [b])
        with self.assertRaisesRegex(ValueError, "报文"):
            self.overview(run, view="rollups")

    def test_rules_group_rollups_and_metrics(self):
        detail = self.start(
            self.config(
                "a,8,HQ,Y\nb,13,N,X\nc,8,HQ,Y",
                "a,7,HQ,N\nb,14,HQ,X\nc,8,HQ,Y",
                "key,amt,org,tag",
                groups=[pair("org")],
                fields=[pair("tag")],
                rules=[rule("enum", "Y|N")],
            )
        )
        (a,) = self.overview(detail, q="Tenum")["items"]
        cells = self.rows(detail, a)["items"][0]["evidence"]
        self.assertEqual((cells["left"], cells["right"]), ("N", "HQ"))
        hit = self.rows(detail, a, focus=1)
        self.assertEqual(hit["focus"]["rule"], "Tenum")
        self.assertEqual(hit["items"][0]["evidence"]["left"], "X")
        self.assertEqual(a["fields"], [["org", "维度差异"]])
        (b,) = self.overview(detail, q="tag")["items"]
        self.assertEqual(b["fields"], [["tag", "属性差异"]])
        groups = self.overview(detail, view="rollups")
        self.assertEqual(groups["total"], detail["summary"]["groupDiff"])
        with self.assertRaisesRegex(ValueError, "粒度"):
            self.rows(detail, b, view="rollups")
        metric = self.start(
            self.config("HQ,30\nHQ,20\nX,30", "HQ,50\nX,31", mode="total", keys=[], groups=[pair("key")])
        )
        self.assertEqual(self.overview(metric)["grain"], "指标")
        self.assertEqual(self.overview(metric)["items"][0]["lower"], 1)

    def test_removed_label_is_visible_even_in_clean_retest(self):
        orig = self.start(self.config("a,1\nb,2", "a,1"))
        newer = self.again(orig, "a,1")
        self.assertEqual(newer["diff"], 0)
        result = self.overview(newer)
        self.assertEqual(result["removed"], 1)
        (group,) = result["items"]
        self.assertEqual(group["change"], "已移除")
        (row,) = self.rows(newer, group)["items"]
        self.assertEqual((row["key"], row["direction"]), (["b"], 2))

    def test_legacy_database_remains_byte_identical(self):
        with patch.object(delta_index, "create"):
            self.work()
        run = self.run1
        (group,) = self.overview(run)["items"]
        self.assertEqual(self.rows(run, group)["total"], 3)
        self.assertEqual(batches.digest(batches.result(self.s, self.p, run["id"])), run["sha"])

    def test_column_preview_preserves_other_name_raw_text_and_normalized_value(self):
        col = wire.column
        plan = self.plan(
            "a,007.10\nb,12.50", "a,7.11\nb,13", "id,qty", [col("id", "key"), col("qty", "number", "count")]
        )
        plan["right"] = self.source("a,7.11\nb,13", header="id,count")
        run = self.execute(plan)
        group = self.overview(run)["items"][0]
        data = self.rows(run, group)
        self.assertEqual(data["focus"]["right"], "count")
        first = data["items"][0]["evidence"]
        self.assertEqual((first["left"], first["lv"], first["right"]), ("007.10", "7.1", "7.11"))

    def test_run_scope_permissions_and_invalid_requests(self):
        self.work()
        run = self.run1
        (group,) = self.overview(run)["items"]
        replica = self.start(self.config("x,1", "x,3"))
        with self.assertRaisesRegex(ValueError, "粒度"):
            self.rows(replica, group)
        for options in [
            dict(project=self.q),
            dict(view="bad"),
            dict(sha=""),
            dict(state="hidden"),
            dict(size=200),
            dict(page=None),
        ]:
            with self.assertRaises(ValueError):
                self.overview(run, **options)
        for options in [
            dict(direction="invalid"),
            dict(direction=["h"]),
            dict(pick=1),
            dict(state="todo", pick=301),
            dict(state="todo", pick=True),
        ]:
            with self.assertRaises(ValueError):
                self.rows(run, group, **options)
        with self.assertRaises(team.Denied):
            self.overview(run, person=team.Principal("z", "外部", False, {self.q: "tester"}))
        path = batches.result(self.s, self.p, run["id"])
        with path.open("ab") as fp:
            fp.write(b"corrupt")
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.rows(run, group)

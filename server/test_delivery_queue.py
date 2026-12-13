"""Landing page through the real read permission, saved revisions and in-process ETL."""

from unittest import TestCase
from uuid import uuid4

from . import access, project_board, team, worklist
from . import test_briefings as bf, test_meeting_trials as mt, test_rulebooks as rb


def desk(s, project, member=None, q="", op="desk"):
    params = dict(project=project, op=op, q=q)
    access.guard(s, member, "/api/worklist", params)
    return worklist.handle(s, params, member)


class Rules(TestCase):
    setUp = rb.Workflow.setUp
    base = rb.Workflow.base
    confirmed = rb.Workflow.confirmed
    op = rb.Workflow.op
    resolve = rb.Workflow.resolve

    def test_landing_only_heads_and_never_exposes_text(self):
        x = desk(self.service, self.project, self.reader)
        empty = dict(items=[], more=[])
        self.assertEqual(x, dict(todo=empty, drafts=empty, limit=40))
        spec = self.base()
        draft = self.op("save", self.maker, **spec)
        result = desk(self.service, self.project, self.reader)
        self.assertEqual(result["todo"], empty)
        (row,) = result["drafts"]["items"]
        self.assertEqual(row["id"], draft["id"])
        self.assertTrue(row["demo"])
        self.assertNotIn(spec["note"], str(result))
        self.assertNotIn(spec["plan"]["scope"], str(result))
        self.assertEqual(desk(self.service, self.project, self.reader, "规则甲"), result)
        self.assertEqual(desk(self.service, self.other), x)
        with self.assertRaises(team.Denied):
            desk(self.service, self.other, self.reader)
        with self.service.db() as db:
            a = project_board.board(db, self.project)["activity"]
            self.assertEqual(a["compliance"]["page"], "质量规则")
            self.assertEqual(a["compliance"]["label"], "已登记")
            self.assertIn("含演练", a["compliance"]["text"])
        r = self.op("submit", self.maker, **self.confirmed(spec | dict(revision=1)))
        result = desk(self.service, self.project, self.signer)
        self.assertEqual(result["drafts"], empty)
        (row,) = result["todo"]["items"]
        self.assertEqual((row["id"], row["action"]), (r["id"], "待复核"))
        self.assertEqual(desk(self.service, self.project, self.signer, draft["id"]), x)
        self.assertEqual(desk(self.service, self.project, self.signer, op="inbox")["items"], [row])
        self.resolve("approve", r, self.signer)
        self.assertEqual(desk(self.service, self.project, self.signer), x)

    def test_per_kind_limit_is_not_an_absolute_count_searches_before_limiting(self):
        spec = self.base()
        ids = {self.op("save", self.maker, **spec)["id"]}

        def more():
            ids.add(self.op("save", self.maker, **(spec | dict(series=uuid4().hex)))["id"])

        for _ in range(worklist.MAX_ITEMS - 1):
            more()
        self.assertEqual(desk(self.service, self.project)["drafts"]["more"], [])
        more()
        limit = desk(self.service, self.project)["drafts"]
        self.assertEqual(limit["more"], ["rulebook"])
        self.assertEqual(len(limit["items"]), 40)
        (missing,) = ids - {r["id"] for r in limit["items"]}
        (row,) = desk(self.service, self.project, q=missing.upper())["drafts"]["items"]
        self.assertEqual(row["id"], missing)

    def test_inbox_preserves_issues_while_priority_queue_skips_them(self):
        inbox = desk(self.service, "huadong", op="inbox")["items"]
        self.assertTrue(any(r["kind"] == "case" for r in inbox))
        data = desk(self.service, "huadong")
        self.assertCountEqual(data["todo"]["items"], [r for r in inbox if r["kind"] != "case"])
        self.assertEqual(
            {r["agent"] for r in data["todo"]["items"]}, {"metadata", "compare", "test", "cross"}
        )
        self.assertEqual(data["drafts"]["items"], [])


class Preparation(TestCase):
    setUp = mt.Verification.setUp
    op = mt.Verification.op
    analyze = mt.Verification.analyze
    complete = mt.Verification.complete
    inspect = mt.Verification.inspect
    run_case = mt.Verification.run_case
    build = bf.Kit.build

    def test_draft_with_failed_or_repeated_trial_surfaces_once(self):
        d = self.complete()
        valid = d["plan"]["predicate"]
        d["plan"]["predicate"] = valid.replace("= 'SELF'", "IN ('SELF','AGENT')")
        first = self.run_case(d)
        view = desk(self.s, self.p, self.eng)
        self.assertEqual(view["drafts"]["items"], [])
        (item,) = view["todo"]["items"]
        self.assertEqual((item["action"], item["kind"], item["rank"]), ("验算未通过", "meeting", 0))
        self.assertTrue(item["demo"])
        self.assertNotIn("PRIN_FEN", str(view))
        self.assertNotIn("9007199254740993", str(view))
        d["plan"]["predicate"] = valid
        self.run_case(d, mode="repeat", trialId=first["header"]["id"])
        after = desk(self.s, self.p, self.eng)
        self.assertEqual(after["todo"]["items"], [])
        (latest,) = after["drafts"]["items"]
        self.assertEqual(latest["kind"], "meeting")
        self.assertNotEqual(latest["id"], item["id"])
        self.assertEqual(desk(self.s, self.p, q=item["id"])["drafts"]["items"], [])

    def test_early_demo_brief_becomes_a_draft_without_production_deadline(self):
        x = self.build()
        data = desk(self.s, self.p, self.reviewer)
        (item,) = data["drafts"]["items"]
        self.assertEqual((item["id"], item["demo"], item["kind"]), (x["record"]["id"], True, "brief"))
        self.assertEqual(data["todo"]["items"], [])
        self.assertEqual(desk(self.s, self.p, self.reviewer, q="会前提纲"), data)
        self.assertNotIn("PRIN_FEN", str(item))
        with self.s.db() as db:
            stage = project_board.board(db, self.p)["activity"]["etl"]
            self.assertEqual(stage["page"], "需求访谈")
            self.assertIn("提纲 1（含演练 1）", stage["text"])

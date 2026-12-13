"""An opposite-side plan is derived from the original comparison and can never skip a failed conversion."""

from copy import deepcopy
from io import BytesIO
import json
from unittest import TestCase
from zipfile import ZipFile

from . import (
    team,
    test_quality_twins as fixture,
    test_wire as wire,
    test_quality as qa,
    test_quality_population as scope,
)
from . import test_scope_returns as returns


def pin(draft):
    return {k: draft["mirror"][k] for k in ("id", "token")}


def payload(draft):
    return dict(source=draft["source"], plan=draft["plan"], mirror=pin(draft), confirmed=True)


class Mirror(TestCase):
    setUp = fixture.Twins.setUp
    call = fixture.Twins.call
    source = fixture.Twins.source
    prepare = fixture.Twins.prepare
    start = fixture.Twins.start
    finish = fixture.Twins.finish
    pick = fixture.Twins.pick
    op = fixture.Twins.op
    base = fixture.Twins.base
    confirmed = fixture.Twins.confirmed
    pin = fixture.Twins.pin
    book = fixture.Twins.book
    batch = fixture.Twins.batch

    def submit(self, body):
        info = self.call("check", **body)
        return self.call(
            "submit", **body, digest=info["digest"], populationProof=info.get("populationProof")
        )["id"]

    def columns(self, a, b, left, right):
        p = self.w.plan(
            a=a,
            header=",".join(left),
            columns=[wire.column(k, "key" if i == 0 else "text", right[i]) for i, k in enumerate(left)],
        )
        p["right"] = self.w.source(b, "基准.csv", ",".join(right))
        return self.w.execute(p)

    def test_translate_operands_but_never_column_like_literals_and_replay_both_directions(self):
        a = "1,5,2,4,x,N,\n2,2,1,1,y,N,1"
        batch = self.columns(
            a,
            a,
            ["id", "bal", "x", "y", "flag", "excepted", "extra"],
            ["acct", "amt", "capital", "interest", "state", "special", "additional"],
        )
        plan = qa.config(
            qa.rule("sum", "bal", "x|y", id="合计"),
            qa.rule("required_when", "extra", "flag=x|y!excepted=Y", id="条件"),
            qa.rule("required_if", "extra", "flag=x", id="单项"),
            qa.rule("enum", "flag", "x|y", id="代码"),
            qa.rule("number_le", "bal", "x", id="上限"),
            qa.rule("is", "flag", "x", id="固定"),
            qa.rule("unique_with", "id", "flag", id="唯一"),
            qa.rule("equal", "x", "y", id="相等"),
        )
        original = self.start(self.pick(batch), plan)
        draft = self.call("twinDraft", id=original["id"])
        self.assertFalse(draft["holds"])
        self.assertEqual(draft["source"], self.pick(batch, "right"))
        self.assertEqual(draft["plan"]["keys"], ["acct"])
        self.assertEqual(
            [r["arg"] for r in draft["plan"]["rules"]],
            [
                "capital|interest",
                "state=x|y!special=Y",
                "state=x",
                "x|y",
                "capital",
                "x",
                "state",
                "interest",
            ],
        )
        self.assertEqual(len(draft["mirror"]["fields"]), 7)
        second = self.finish(self.submit(payload(draft)))
        self.assertEqual((second["state"], second["issues"]), ("ready", original["issues"]))
        self.assertEqual(second["config"]["mirror"], draft["mirror"])
        self.assertNotEqual(second["family"], original["family"])
        result = self.call("twinReview", id=original["id"], peer=second["id"])
        self.assertEqual(result["totals"]["same"], original["issues"])
        reverse = self.call("twinDraft", id=second["id"])
        self.assertEqual(reverse["plan"], original["config"]["plan"])
        self.assertEqual(reverse["source"], self.pick(batch))
        with self.call("download", id=second["id"], confirmed=True).stream as handle, ZipFile(handle) as z:
            self.assertEqual(json.loads(z.read("plan.json"))["config"]["mirror"], draft["mirror"])
            with ZipFile(BytesIO(z.read("测试底稿.xlsx"))) as xlsx:
                self.assertIn("对侧字段对应", xlsx.read("xl/workbook.xml").decode())

    def test_roster_date_and_compound_keys_are_rebound_and_preflight_check_is_independent(self):
        a = "1,20261130,001,CNY,1\n2,20261130,002,CNY,-8"
        batch = self.columns(
            a, a, ["id", "daycode", "org", "code", "amt"], ["acct", "statdt", "sub", "fp", "bal"]
        )
        roster = dict(
            basis="合成机构和币种组合",
            fields=["org", "code"],
            entries=[dict(codes=[k, "CNY"], expected=1) for k in ["001", "002"]],
        )
        plan = qa.config(qa.rule("nonnegative", "amt"), keys=["id", "org"]) | dict(
            population=scope.sample(field="daycode", groups=[], roster=roster)
        )
        origin = self.finish(self.submit(dict(source=self.pick(batch), plan=plan, confirmed=True)))
        draft = self.call("twinDraft", id=origin["id"])
        self.assertEqual(draft["plan"]["population"]["roster"]["fields"], ["sub", "fp"])
        self.assertEqual(draft["plan"]["keys"], ["acct", "sub"])
        request = payload(draft)
        check = self.call("check", **request)
        with self.assertRaises(ValueError):
            self.call("submit", **request, digest=check["digest"])
        test = self.finish(self.submit(request))
        self.assertEqual((test["rows"], test["issues"]), (2, 1))
        self.assertEqual(self.call("twinReview", id=test["id"], peer=origin["id"])["totals"]["same"], 1)

    def test_no_partial_generation_when_omitted_columns_or_amount_units_differ(self):
        p = self.w.plan(
            a="1,1,z",
            b="1,100,x",
            header="id,num,private",
            columns=[
                wire.column("id", "key"),
                wire.column("num", "money"),
                wire.column("private", "omit", note="两侧原件行号"),
            ],
        )
        p["units"]["right"] = "分"
        batch = self.w.execute(p)
        origin = self.start(
            self.pick(batch),
            qa.config(
                qa.rule("required", "id", id="A"),
                qa.rule("nonnegative", "num", id="B"),
                qa.rule("required", "private", id="C"),
            ),
        )
        draft = self.call("twinDraft", id=origin["id"])
        self.assertEqual(set(draft), {"holds"})
        self.assertEqual([x["id"] for x in draft["holds"]], ["B", "C"])
        self.assertIn("原单位", draft["holds"][0]["why"])
        self.assertFalse(self.call("twinChoices", id=origin["id"])["choices"])

    def test_cannot_swap_source_token_plan_project_or_authorization(self):
        batch = self.batch()
        original = self.start(self.pick(batch), fixture.money())
        key = original["id"]
        with self.assertRaises(team.Denied):
            self.call("twinDraft", self.reader, id=key)
        with self.assertRaises(ValueError):
            self.call("twinDraft", id=key, project=self.other)
        draft = self.call("twinDraft", id=key)
        request = payload(draft)
        check = self.call("check", **request)
        changed = deepcopy(request["plan"])
        changed["rules"][0]["level"] = "提示"
        for patch in [
            dict(source=self.pick(batch)),
            dict(source=self.pick(self.batch(), "right")),
            dict(mirror=None),
            dict(mirror=pin(draft) | dict(token="wrong")),
            dict(mirror=pin(draft) | dict(side="right")),
            dict(plan=changed),
            dict(plan=changed | dict(keys=[])),
            dict(book=None),
            dict(parent=key),
        ]:
            with self.assertRaises(ValueError):
                self.call("check", **(request | patch))
            with self.assertRaises(ValueError):
                self.call("submit", **(request | patch), digest=check["digest"])
        with self.assertRaises(ValueError):
            self.call("submit", **(request | dict(confirmed=False)), digest=check["digest"])
        with self.assertRaisesRegex(ValueError, "预检"):
            self.call("submit", **{k: v for k, v in request.items() if k != "mirror"}, digest=check["digest"])

    def test_rulebook_is_preserved_and_may_not_be_silently_translated_or_downgraded(self):
        pin = self.pin(self.book())
        for right, hold in ((["ID", "AMT"], False), (["NUM", "MONEY"], True)):
            batch = self.columns("1,-1.24", "1,-1.24", ["ID", "AMT"], right)
            origin = self.finish(self.submit(dict(source=self.pick(batch), book=pin, confirmed=True)))
            draft = self.call("twinDraft", id=origin["id"])
            if hold:
                self.assertIn("已发布", draft["holds"][0]["why"])
                self.assertNotIn("plan", draft)
                continue
            second = self.finish(self.submit(payload(draft)))
            self.assertEqual(second["config"]["book"], origin["config"]["book"])
            self.assertEqual(second["issues"], 1)

    def test_scope_retry_and_followup_editions_keep_first_origin(self):
        batch = self.w.execute(
            self.w.plan(
                a="1,001,-1",
                b="1,001,-1\n2,002,2",
                header="id,org,amt",
                columns=[wire.column("id", "key"), wire.column("org"), wire.column("amt", "money")],
            )
        )
        plan = qa.config(qa.rule("nonnegative", "amt")) | dict(
            population=scope.sample(field="", asOf="", groups=[scope.group("org", "001", "002")])
        )
        origin = self.finish(self.submit(dict(source=self.pick(batch, "right"), plan=plan, confirmed=True)))
        draft = self.call("twinDraft", id=origin["id"])
        ticket = returns.Returns.file(self, **payload(draft))
        detail = returns.Returns.detail(self, ticket)
        followup = self.w.execute(
            parent=batch["id"], left=self.w.source("1,001,-1\n2,002,2", header="id,org,amt")
        )
        request = returns.Returns.args(self, detail) | dict(source=self.pick(followup))
        with self.assertRaisesRegex(ValueError, "锁定"):
            self.call("check", **request)
        request["mirror"] = pin(draft)
        correction = self.finish(self.submit(request))
        self.assertEqual(correction["config"]["mirror"], draft["mirror"])
        self.assertEqual(returns.Returns.detail(self, ticket)["verified"], correction["id"])
        after = self.w.execute(
            parent=followup["id"], left=self.w.source("1,001,1\n2,002,2", header="id,org,amt")
        )
        final = self.finish(
            self.submit(dict(source=self.pick(after), parent=correction["id"], confirmed=True))
        )
        self.assertEqual(final["config"]["mirror"], draft["mirror"])
        self.assertEqual(final["issues"], 0)

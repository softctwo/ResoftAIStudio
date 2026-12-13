"""A clarification goes back to its single original question, even if already answered."""

from unittest import TestCase
from . import test_brief_consistency as board, test_brief_dispatch as delivery, interviews


class Clarification(TestCase):
    setUp = board.Replies.setUp
    start = board.Replies.start
    prepare = board.Replies.prepare
    op = board.Replies.op
    inspect = board.Replies.inspect
    reply = board.Replies.reply
    export = delivery.Dispatch.export
    check = delivery.Dispatch.check
    accept = delivery.Dispatch.accept

    def args(self, n=2):
        _, _, ref = self.inspect()
        return dict(
            title="自营与代理 · 本金补访",
            owner="统筹",
            due=interviews._today(),
            mode="topic",
            ids=[r["id"] for r in self.packets[:n]],
            review=ref | dict(prompt="请注明合成输入、源单位、换算方法和应报结果。"),
        )

    def batch(self, n=2):
        args = self.args(n)
        forecast = self.op("briefDispatchPlan", self.eng, **args)
        return self.op("briefDispatchSave", self.eng, confirmed=True, token=forecast["token"], **args)

    def read(self, batch):
        role = next(iter(batch["roles"]))
        return delivery.opened(self.export(batch, role))

    def tally(self, ticket):
        x = self.op("briefDispatch", self.eng, id=ticket["record"]["id"])
        self.assertEqual(len(x["roles"]), 1)
        return next(iter(x["roles"].values()))

    def test_issue_only_one_question_per_scene_no_other_prompts_or_replies(self):
        self.reply(0, "已有的答复文本甲。")
        self.reply(1, "已有的答复文本乙。")
        x = self.batch()
        self.assertEqual(x["record"]["total"], 2)
        self.assertEqual(x["review"]["prior"], 2)
        self.assertEqual(self.tally(x), dict(total=2, blank=2, scenes=2))
        book = self.read(x)
        self.assertEqual([r[0] for r in book[2]["rows"][1:]], ["S001-Q008", "S002-Q008"])
        self.assertEqual([r[0] for r in book[3]["rows"][1:]], ["S001-Q008", "S002-Q008"])
        for s in ("Q009", "已有的答复", "内部凭证", "不公开兜底值", "内部依据不导出"):
            self.assertNotIn(s, str(book))
        for r in book[2]["rows"][1:]:
            self.assertIn(x["review"]["prompt"], r[3])
            self.assertFalse(any(r[4:9]))
        self.assertEqual([m["question"] for m in x["members"]], ["Q008", "Q008"])

    def test_only_the_last_edit_of_that_question_from_this_batch_counts(self):
        self.reply(0, "账面金额直接取数。")
        ob = self.batch()
        other = self.batch()
        book = self.read(ob)
        delivery.fill(book, "S001-Q008", delivery.kit.reply("合成 123 分转元得到 1.23 元"))
        delivery.fill(book, "S002-Q008", delivery.kit.reply("代理行按元，示例待补", status="需补证"))
        files = [delivery.kit.file(book)]
        review = self.check(files)
        self.assertEqual((review["stats"]["fresh"], review["stats"]["changes"]), (1, 1))
        with self.assertRaisesRegex(ValueError, "更正依据"):
            self.accept(files, review, [dict(id=x["id"]) for x in review["items"]])
        receipt = self.accept(
            files, review, [dict(id=x["id"], reason="本次会签底稿") for x in review["items"]]
        )
        self.assertEqual(self.tally(ob), dict(total=2, resolved=1, need=1, scenes=2))
        self.assertEqual(self.tally(other), dict(total=2, blank=2, scenes=2))
        prior = self.packets[0]["id"]
        change = next(s for s in receipt["detail"]["applied"] if s["prior"] == prior)
        self.packets[0] = change
        self.reply(0, "改了别的问题。", key="Q009")
        self.assertEqual(self.tally(ob), dict(total=2, resolved=1, need=1, scenes=2))
        self.reply(0, "后续直接修正。")
        self.assertEqual(self.tally(ob), dict(total=2, blank=1, need=1, scenes=2))
        self.assertEqual(self.tally(other), dict(total=2, blank=2, scenes=2))

    def test_new_answer_or_change_of_question_invalidates_review(self):
        body = self.args()
        f = self.op("briefDispatchPlan", self.eng, **body)
        with self.assertRaises(ValueError):
            self.op(
                "briefDispatchSave",
                self.eng,
                confirmed=True,
                token=f["token"],
                **(body | dict(review=body["review"] | dict(prompt="更换了补访文字。"))),
            )
        self.reply(0, "金额直取。")
        with self.assertRaisesRegex(ValueError, "已经变化"):
            self.op("briefDispatchPlan", self.eng, **body)

    def test_scope_changes_and_unrelated_or_duplicate_questions_rejected(self):
        body = self.args()
        bad = [
            dict(review=None),
            dict(review=body["review"] | dict(prompt="确认？")),
            dict(mode="open"),
            dict(roles=["测试"]),
            dict(ids=body["ids"] * 2),
            dict(review=body["review"] | dict(topic="x")),
            dict(review=body["review"] | dict(keys=["Q009"])),
        ]
        for edit in bad:
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                self.op("briefDispatchPlan", self.eng, **(body | edit))
        x = self.batch(1)
        block = dict(mode="blank", role="全部岗位", follow=x["record"]["id"])
        with self.assertRaisesRegex(ValueError, "答复核查"):
            self.op(
                "briefDispatchPlan", self.eng, **{k: v for k, v in (body | block).items() if k != "review"}
            )

    def test_tamper_and_reuse_fails(self):
        one = self.batch(1)
        book = self.read(one)
        delivery.fill(book, "S001-Q008", delivery.kit.reply())
        good = delivery.kit.file(book)
        self.assertEqual(self.check([good])["stats"]["fresh"], 1)
        book[2]["rows"][1][3] += "冒用补访"
        self.assertEqual(self.check([delivery.kit.file(book)])["stats"]["failed"], 1)
        self.op(
            "briefDispatchStop",
            self.eng,
            confirmed=True,
            reason="需重新确认",
            id=one["record"]["id"],
            token=one["record"]["digest"],
        )
        self.assertEqual(self.check([good])["stats"]["failed"], 1)

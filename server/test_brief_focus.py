"""Exercise field-limited distribution, workbook receipts and immutable subset follow-ups."""

from unittest import TestCase
from unittest.mock import patch
from . import (
    brief_focus as focus,
    brief_survey,
    test_brief_examples as examples,
    test_brief_dispatch as helper,
    mapping_store,
)


class Focus(TestCase):
    setUp = examples.Compare.setUp
    op = examples.Compare.op
    start = examples.Compare.start
    prepare = examples.Compare.prepare
    export = helper.Dispatch.export
    check = helper.Dispatch.check
    accept = helper.Dispatch.accept

    def batch(self, scenes=("S4", "S5"), **kwargs):
        self.start(examples.fixture())
        self.params["scenes"] = list(scenes)
        items = self.op("briefPlanSave", self.eng, **self.prepare())["items"]
        return helper.Dispatch.args(self, [dict(record=r) for r in items], mode="multiple") | kwargs

    def issue(self, args):
        plan = self.op("briefDispatchPlan", self.eng, **args)
        return self.op("briefDispatchSave", self.eng, confirmed=True, token=plan["token"], **args)

    def test_counts_user_cannot_inject_field_ids(self):
        base = self.batch(selected={"Q001": "业务负责人"})
        for mode, count in [
            ("gap", 4),
            ("example", 3),
            ("multiple", 2),
            ("alone", 1),
            ("keyFields", 1),
            ("ledgerFields", 1),
            ("domainFields", 2),
            ("dateFields", 1),
            ("amountFields", 1),
        ]:
            with self.subTest(mode=mode):
                res = self.op("briefPool", self.eng, subject=mode)
                self.assertEqual(res["gaps"] | res["tags"], focus.MODES)
                for s in res["items"]:
                    self.assertEqual(sum(s["matched"].values()), count)
                draft = self.op("briefDispatchPlan", self.eng, **(base | dict(mode=mode)))
                self.assertEqual(draft["total"], count * 2)
                for m in draft["members"]:
                    self.assertEqual({k for keys in m["entries"].values() for k in keys}, set(m["selected"]))
                    self.assertNotIn("Q001", m["selected"])
                    self.assertTrue(all(k["line"] in range(2, 6) for k in m["selected"].values()))
        with self.assertRaisesRegex(ValueError, "没有问题"):
            self.issue(base | dict(roles=[helper.LEDGER]))
        for bad in ("other", "blank", 0, {}):
            with self.assertRaisesRegex(ValueError, "范围"):
                self.op("briefPool", self.eng, subject=bad)
        self.assertEqual([], self.op("briefDispatches")["items"])

    def test_an_earlier_packet_still_gets_neutral_guidance_and_no_source_or_original_reply(self):
        with patch.object(brief_survey, "prompts", return_value={}):
            args = self.batch()
        out = self.issue(args)
        x = helper.opened(self.export(out))
        self.assertEqual(
            [r[0] for r in x[2]["rows"][1:]], ["S001-Q007", "S001-Q008", "S002-Q007", "S002-Q008"]
        )
        for token in ["Q009", "Q010", "ODS_LOAN", "ODS_AGENT", "不公开兜底值", "内部依据", "R02"]:
            self.assertNotIn(token, str(x))
        self.assertEqual(str(x).count("请指出业务分支"), 4)
        helper.fill(x, "S001-Q007", helper.kit.reply("按机构编号与账户号核对"))
        helper.fill(x, "S002-Q008", helper.kit.reply("单位仍需取证", status="需补证"))
        files = [helper.kit.file(x)]
        receipt = self.accept(files, self.check(files))
        self.assertEqual(receipt["record"]["records"], 2)
        items = self.op("briefPool", self.eng, subject="multiple")["items"]
        self.assertEqual(sum(x["matched"].get(helper.BUS, 0) for x in items), 3)
        self.assertNotIn("单位仍需取证", str(items))
        follow = args | dict(follow=out["record"]["id"], role=helper.BUS)
        for mode in ("all", "multiple", "gap", "ledgerFields"):
            with self.assertRaisesRegex(ValueError, "补访"):
                self.issue(follow | dict(mode=mode))
        retry = self.issue(follow | dict(mode="need"))
        self.assertEqual(retry["record"]["total"], 1)
        self.assertEqual(list(retry["members"][0]["selected"]), ["Q008"])
        self.assertEqual(retry["members"][0]["code"], "S002")
        b = helper.opened(self.export(retry))
        self.assertEqual(str(b).count("请指出业务分支"), 1)
        self.assertNotIn("单位仍需取证", str(b))
        self.assertNotIn("Q007", str(b))
        self.assertNotIn("S001", str(b))
        self.assertEqual(x[3], helper.opened(self.export(out))[3])

    def test_changed_scope_tamper_and_changed_mapping(self):
        args = self.batch()
        token = self.op("briefDispatchPlan", self.eng, **args)["token"]
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.op("briefDispatchSave", self.eng, confirmed=True, token=token, **(args | dict(mode="alone")))
        ticket = self.issue(args)
        b = helper.opened(self.export(ticket))
        helper.fill(b, "S001-Q008", helper.kit.reply("本金余额为分转元"))
        b[3]["rows"][1][-1] = "改写提示"
        self.assertIn("发生变化", self.check([helper.kit.file(b)])["files"][0]["error"])
        mapping_store.save(self.s, self.p, self.raw, 1, "接口重发")
        self.assertTrue(
            all(x["hold"] and not x["matched"] for x in self.op("briefPool", subject="gap")["items"])
        )
        with self.assertRaisesRegex(ValueError, "衔接新版"):
            self.issue(args)
        with self.assertRaisesRegex(ValueError, "衔接新版"):
            self.export(ticket)
        with self.assertRaisesRegex(ValueError, "找不到"):
            self.op("briefDispatch", project=self.q, id=ticket["record"]["id"])

    def test_target_definition_first(self):
        ticket = self.issue(self.batch(["S3"], mode="different"))
        fields = ticket["members"][0]["selected"]
        self.assertEqual([t["field"] for t in fields.values()], ["ACCT_NO"])
        self.assertTrue(all(t["reason"] == "目标定义有别" for t in fields.values()))

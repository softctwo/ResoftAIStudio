"""Cross-scene examples help interviewers ask for independent evidence; no borrowing of data."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from . import brief_examples as examples, brief_survey, mapping_store, test_brief_survey as survey


def fixture():
    book = survey.realistic()
    sheets = {s["name"]: s["rows"] for s in book["sheets"]}
    # A third and fourth channel, no defined processing logic.
    for scene in ("S4", "S5"):
        sheets["取数场景"].append([scene, "T1", "同名字段练习" + scene])
        sheets["字段映射"].extend([[scene, "F" + str(j)] for j in range(1, 5)])
    return book


class Compare(TestCase):
    setUp = survey.Survey.setUp
    op = survey.Survey.op
    start = survey.Survey.start
    prepare = survey.Survey.prepare

    def locate(self, field):
        topic = next(item for item in self.data["topics"] if item["field"] == field)
        return topic, dict(stamp=self.data["stamp"], topic=topic["id"])

    def test_distinct_sources_units_and_incomparable_target(self):
        summary = self.start(fixture())["stats"]["consult"]
        self.assertEqual((summary["topics"], summary["pending"], summary["blank"]), (3, 9, 15))
        self.assertEqual(summary["states"][examples.MULTI], 4)
        self.assertEqual(summary["states"][examples.DIFFERENT], 1)
        self.assertEqual(summary["states"][examples.SINGLE], 4)
        topic, params = self.locate("balance_fen")
        self.assertEqual(topic["consult"]["byScene"], dict(S4=examples.MULTI, S5=examples.MULTI))
        self.assertEqual(topic["consult"]["variants"], 2)
        pending = self.op("briefPeers", self.eng, section="待补", **params)
        self.assertEqual(pending["total"], 2)
        a, b = pending["items"]
        self.assertEqual(a["consult"], b["consult"])
        self.assertEqual(a["consult"]["examples"], ["R01", "R02"])
        self.assertIn("兜底", a["consult"]["question"])
        self.assertNotIn("不公开", str(pending))
        _, acct = self.locate("acct_no")
        first = self.op("briefPeers", self.eng, section="待补", **acct)["items"][0]
        self.assertEqual(first["consult"]["state"], examples.DIFFERENT)
        self.assertEqual(first["consult"]["examples"], [])
        for bad in ("R03", "其他", {"name": "R01"}):
            with self.assertRaisesRegex(ValueError, "范围"):
                self.op("briefPeers", self.eng, section=bad, **params)
        with self.assertRaisesRegex(ValueError, "匹配"):
            self.op("briefPeers", self.eng, section="R02", offset=1, **params)

    def test_stable_ids_when_paged_and_unfilled_answers_remain_blank(self):
        raw = fixture()
        self.start(raw)
        _, params = self.locate("balance_fen")
        with patch.object(brief_survey, "PEERS", 1):
            val = self.op("briefPeers", self.eng, **params, section="参照", offset=1)
            self.assertEqual(val["items"][0]["scene"], "S2")
            self.assertEqual(val["items"][0]["exampleId"], "R02")
            entry = self.op("briefPeers", self.eng, **params, section="R02")
            self.assertEqual(val["items"], entry["items"])
            self.assertNotIn("内部依据", str(entry))
            self.assertNotIn("不公开兜底值", str(entry))
        self.params["scenes"] = ["S4", "S5"]
        prepared = self.prepare()
        out = self.op("briefPlanSave", self.eng, **prepared)
        for row in out["items"]:
            b = self.op("briefDetail", self.reader, id=row["id"])["packet"]
            self.assertEqual({}, b["answers"])
            card = next(c for c in b["cards"] if c.get("fieldId") == "F2")
            self.assertIn("请指出业务分支", card["sample"])
            self.assertIn("兜底", card["sample"])
            for private in ["ODS_AGENT", "ODS_LOAN", "不公开兜底值", "R01", "内部依据"]:
                self.assertNotIn(private, str(card))
        self.assertEqual(mapping_store.load(self.s, self.p)["book"], raw)
        with self.assertRaisesRegex(ValueError, "重新盘点"):
            self.op("briefPeers", self.eng, **params)

    def test_reference_variant_uses_source_and_defaults_not_only_transform(self):
        raw = fixture()
        mapping = raw["sheets"][3]["rows"]
        mapping[5] = ["S2", "F1", *mapping[1][2:]]
        mapping[6] = ["S2", "F2", *deepcopy(mapping[2][2:])]
        mapping[6][6] = "隐去的固定值"
        self.start(raw)
        acct, _ = self.locate("acct_no")
        self.assertEqual(acct["consult"]["variants"], 1)
        balance, _ = self.locate("balance_fen")
        self.assertEqual(balance["consult"]["variants"], 2)
        self.assertNotIn("隐去的固定值", str(self.data))

    def test_missing_definition_and_no_match_are_not_suggestions(self):
        raw = fixture()
        raw["sheets"][1]["rows"][2][4] = ""
        self.start(raw)
        topic, _ = self.locate("balance_fen")
        self.assertEqual(topic["consult"]["states"], {examples.INCOMPLETE: 2})
        ccy, _ = self.locate("CCY")
        self.assertNotIn("consult", ccy)

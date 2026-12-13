"""Portfolio decisions use real revisions, translated scene keys and real Excel."""

import base64
from unittest import TestCase
from unittest.mock import patch

from . import (
    briefings,
    brief_survey,
    mapping_excel,
    mapping_store,
    team,
    test_brief_alignment as fixtures,
    test_meetings,
)


def realistic():
    book = fixtures.fixture(False)
    sheets = {s["name"]: s["rows"] for s in book["sheets"]}
    sheets["目标表目录"][1][2] = "自营及代理贷款"
    sheets["取数场景"][1][2] = "自营贷款"
    sheets["取数场景"][2][2] = "代理贷款"
    sheets["目标字段"][2][3] = "本金余额（元）"
    sheets["目标字段"][4][3] = "补录日期"
    sheets["字段映射"][1] = ["S1", "F1", "信贷", "ODS_LOAN", "ID", "直取"]
    sheets["字段映射"][2] = [
        "S1",
        "F2",
        "信贷",
        "ODS_LOAN",
        "AMT",
        "分转元",
        "",
        "",
        "",
        "",
        "",
        "",
        "内部依据不导出",
    ]
    sheets["字段映射"][5] = ["S2", "F1", "代理", "ODS_AGENT", "ID", "直取"]
    sheets["字段映射"][6] = ["S2", "F2", "代理", "ODS_AGENT", "AMT", "直取", "不公开兜底值"]
    sheets["目标表目录"].append(["T2", "R_OTHER", "其他业务", "非贷款"])
    sheets["目标字段"].extend(
        [
            ["T2", "J1", "ACCT_NO", "账户标识", "VARCHAR(22)", "N", "C"],
            ["T2", "J2", "balance_fen", "本金余额（分）", "NUMBER(18)", "N", "Y"],
            ["T2", "J3", "CURRENCY", "币种", "CHAR(3)", "N", "Y"],
            ["T2", "J4", "BIZ_DATE", "补录日期", "DATE", "N", "N"],
        ]
    )
    sheets["取数场景"].append(["S3", "T2", "其他资产", "", "责任人甲"])
    sheets["字段映射"].extend([["S3", f"J{n}"] for n in range(1, 4)] + [["S3", "J4", "", "", "", "当期日期"]])
    return book


class Survey(TestCase):
    setUp = test_meetings.Meeting.setUp
    op = test_meetings.Meeting.op

    def start(self, raw=None):
        self.raw = raw or realistic()
        mapping_store.save(self.s, self.p, self.raw, 0, "产品端已确认")
        self.reader = team.Principal("z", "阅读乙", False, {self.p: "reader"})
        self.data = self.op("briefSurvey", self.eng)
        self.params = dict(
            stamp=self.data["stamp"], day="2026-01-22", owner="业务确认甲", scenes=["S1", "S2"]
        )
        return self.data

    def prepare(self):
        draft = self.op("briefPlan", self.eng, **self.params)
        return self.params | dict(token=draft["token"], confirmed=True)

    def test_preserve_units_and_each_business_key_even_when_names_are_identical(self):
        x = self.start()
        self.assertEqual((x["stats"]["scenes"], x["stats"]["fields"]), (3, 12))
        self.assertEqual((x["stats"]["shared"], x["stats"]["joint"]), (4, 10))
        self.assertEqual(x["stats"]["manual"], 3)
        self.assertNotIn("内部依据", str(x))
        self.assertNotIn("ODS_LOAN", str(x))
        self.assertNotIn("不公开兜底值", str(x))
        labels = {t["name"]: t for t in x["topics"] if t["name"].startswith("本金")}
        a = labels["本金余额（元）"]
        self.assertEqual(a["count"], 2)
        self.assertEqual(labels["本金余额（分）"]["count"], 1)
        self.assertTrue({"来源不同", "加工配置不同", "物理名相同但含义待核"}.issubset(a["flags"]))
        (key,) = [t for t in x["topics"] if t["field"] == "acct_no"]
        self.assertIn("目标定义不同", key["flags"])
        info = self.op("briefPeers", self.eng, stamp=x["stamp"], topic=a["id"])
        self.assertEqual(
            [(r["scene"], r["mapping"], r["rule"]) for r in info["items"]],
            [("S1", 3, "分转元"), ("S2", 7, "直取")],
        )
        self.assertNotIn("内部依据", str(info))
        self.assertNotIn("不公开兜底值", str(info))
        self.assertEqual([v["config"] for v in info["items"]], [1, 2])
        self.assertNotIn(
            "来源未明确",
            self.op(
                "briefPeers",
                self.eng,
                stamp=x["stamp"],
                topic=next(t["id"] for t in x["topics"] if t["name"] == "补录日期"),
            )["items"][-1]["flags"],
        )

    def test_target_name_defects_stay_individual_and_block_automatic_alignment(self):
        x = self.start(fixtures.fixture(True))
        self.assertEqual(x["stats"]["defects"], 6)
        self.assertEqual(x["stats"]["joint"], 2)
        self.assertEqual(x["stats"]["topics"], 7)
        check = self.op("briefPlan", self.eng, **self.params)
        self.assertEqual((check["defects"], check["total"]), (6, 20))

    def test_atomic_blank_independent_packets_and_prior_handling(self):
        self.start()
        planned = self.prepare()
        for change in (
            dict(confirmed=False),
            dict(owner="换人"),
            dict(day="2026-01-23"),
            dict(scenes=["S1"]),
            dict(token="wrong"),
        ):
            with self.assertRaisesRegex(ValueError, "确认|预检"):
                self.op("briefPlanSave", self.eng, **(planned | change))
        saved = briefings.save

        def injected(*args):
            packet = args[4]
            if packet["source"]["scene"] == "S2":
                raise ValueError("第二场写入失败")
            return saved(*args)

        with (
            patch.object(briefings, "save", side_effect=injected),
            self.assertRaisesRegex(ValueError, "写入失败"),
        ):
            self.op("briefPlanSave", self.eng, **planned)
        self.assertEqual(self.op("briefList")["items"], [])
        out = self.op("briefPlanSave", self.eng, **planned)
        self.assertEqual(out["total"], 20)
        self.assertEqual(len({i["brief"] for i in out["items"]}), 2)
        for x in out["items"]:
            b = self.op("briefDetail", self.reader, id=x["id"])["packet"]
            self.assertFalse(b["answers"])
            self.assertFalse(b["source"]["text"])
            self.assertEqual(b["change"]["survey"], planned["stamp"])
            normal = self.op("briefCompose", self.eng, input=b["source"])["packet"]
            self.assertEqual(normal["stamp"], b["stamp"])
            self.assertEqual([c["question"] for c in normal["cards"]], [c["question"] for c in b["cards"]])
            self.assertIn("换算顺序", b["cards"][7]["sample"])
            with self.op("briefForm", self.eng, id=x["id"], digest=x["digest"], role="全部岗位").stream as f:
                exported = mapping_excel.read_workbook("prep.xlsx", base64.b64encode(f.read()).decode())[
                    "sheets"
                ]
            self.assertIn("分场核对", str(exported[2]))
            self.assertNotIn("ODS_", str(exported))
            self.assertNotIn("不公开兜底值", str(exported))
            self.assertNotIn("内部依据", str(exported))
            self.assertTrue(all(not any(r[4:9]) for r in exported[1]["rows"][1:]))
        self.assertEqual(mapping_store.load(self.s, self.p)["book"], self.raw)
        with self.assertRaisesRegex(ValueError, "重新盘点"):
            self.op("briefPlanSave", self.eng, **planned)
        x = self.op("briefSurvey", self.eng)
        self.assertEqual(x["stats"]["available"], 1)
        with self.assertRaisesRegex(ValueError, "原记录"):
            self.op("briefPlan", self.eng, **(self.params | dict(stamp=x["stamp"])))
        mapping_store.save(self.s, self.p, self.raw, 1, "用户改版")
        y = self.op("briefSurvey", self.eng)
        self.assertEqual(sum(s["state"] == "旧版待核" for s in y["scenes"]), 2)

    def test_concurrent_individual_preparation_or_mapping_edit_invalidates_preview(self):
        self.start()
        plan = self.prepare()
        p = self.op("briefCompose", self.eng, input=self.input | dict(scene="S1", version=1, text=""))[
            "packet"
        ]
        self.op("briefSave", self.eng, input=p["source"], tag=p["tag"])
        with self.assertRaisesRegex(ValueError, "重新盘点"):
            self.op("briefPlanSave", self.eng, **plan)
        self.params.update(stamp=self.op("briefSurvey", self.eng)["stamp"], scenes=["S3"])
        next_plan = self.prepare()
        mapping_store.save(self.s, self.p, self.raw, 1, "用户改版")
        with self.assertRaisesRegex(ValueError, "重新盘点"):
            self.op("briefPlanSave", self.eng, **next_plan)

    def test_authorization_duplicate_ids_and_undefined_scenes(self):
        with self.assertRaisesRegex(ValueError, "保存"):
            self.op("briefSurvey", self.eng)
        self.start()
        for op in ("briefSurvey", "briefPeers", "briefSurveySheet", "briefPlan", "briefPlanSave"):
            with self.assertRaises(team.Denied):
                self.op(op, self.reader)
            with self.assertRaises(team.Denied):
                self.op(op, self.eng, project=self.q)
        for ids in (["S1", "S1"], ["S1", None], [], ["not-in-this-project"], "S1", [{}]):
            with self.assertRaisesRegex(ValueError, "场景"):
                self.op("briefPlan", self.eng, **(self.params | dict(scenes=ids)))
        with self.assertRaisesRegex(ValueError, "分组"), patch.object(brief_survey, "FIELDS", 7):
            self.op("briefPlan", self.eng, **self.params)

    def test_excel_internal_only_full_provenance_and_no_default_or_answers(self):
        self.start()
        for choice, n in [({}, 12), (dict(scenes=["S2"]), 4)]:
            with self.op("briefSurveySheet", self.eng, stamp=self.data["stamp"], **choice).stream as f:
                x = mapping_excel.read_workbook("out.xlsx", base64.b64encode(f.read()).decode())
            self.assertEqual(len(x["sheets"]), 4)
            self.assertNotIn("内部依据", str(x))
            self.assertNotIn("不公开兜底值", str(x))
            self.assertNotIn("内部待办", str(x))
            rows = x["sheets"][-1]["rows"][1:]
            self.assertEqual(len(rows), n)
            self.assertEqual(len({tuple(r[1:3]) for r in rows}), n)
            if choice:
                self.assertTrue(all(r[1] == "S2" for r in rows))
                self.assertTrue(any(row[3:5] == ["1", "3"] for row in x["sheets"][2]["rows"]))

    def test_only_non_identifying_numbers_for_model_and_allowlisted_decisions(self):
        self.start()
        with patch.object(brief_survey.local_model, "_generate", return_value=dict(focus="自动发布")) as spy:
            data = self.op("briefSurvey", self.eng, model=True)
            self.assertIn("模型未选定", data["lead"]["mode"])
            self.assertNotIn("自营", str(spy.call_args))
            self.assertNotIn("S1", str(spy.call_args))
            self.assertNotIn("ODS", str(spy.call_args))
            self.assertNotIn("责任人甲", str(spy.call_args))
        with (
            patch.object(brief_survey.local_model, "_generate", return_value=dict(focus="加工配置不同")),
            patch.object(brief_survey.local_model, "status", return_value={"model": "local"}),
        ):
            out = self.op("briefSurvey", self.eng, model=True)
            self.assertEqual(out["lead"]["flag"], "加工配置不同")
            self.assertEqual(data["stamp"], out["stamp"])
            self.assertEqual(data["topics"], out["topics"])
            self.assertEqual(self.op("briefList")["items"], [])

    def test_invalid_links_stop_only_their_own_scene_and_survive_export(self):
        raw = realistic()
        rows = raw["sheets"][3]["rows"]
        rows.append(["S3", "J1", "另一个来源"])
        x = self.start(raw)
        self.assertEqual(x["stats"]["skipped"], 1)
        self.assertEqual(x["stats"]["fields"], 8)
        (err,) = [r for r in x["scenes"] if r["error"]]
        self.assertEqual(err["id"], "S3")
        with self.assertRaisesRegex(ValueError, "原记录"):
            self.op("briefPlan", self.eng, **(self.params | dict(scenes=["S3"])))
        self.prepare()

    def test_partitioned_exports_account_for_sources_and_repeat_no_field(self):
        from . import brief_inventory_sheet as output
        from zipfile import ZipFile

        x = self.start()
        with patch.object(output, "SHEET_ROWS", 2), patch.object(output, "PACK_ROWS", 8):
            file = self.op("briefSurveySheet", self.eng, stamp=x["stamp"])
        self.assertEqual(file.mime, "application/zip")
        seen = {}
        configs = {}
        with file.stream as f, ZipFile(f) as z:
            self.assertEqual(len(z.namelist()), 2)
            for path in z.namelist():
                sheets = mapping_excel.read_workbook(path, base64.b64encode(z.read(path)).decode())["sheets"]
                for tab in sheets:
                    if not tab["name"].startswith("逐字段核对"):
                        continue
                    self.assertLessEqual(len(tab["rows"]), 3)
                    for r in tab["rows"][1:]:
                        self.assertNotIn((r[1], r[2]), seen)
                        seen[r[1], r[2]] = path
                        configs[r[1], r[2]] = (r[0], r[20])
        self.assertEqual(len(seen), 12)
        for sid in ["S1", "S2", "S3"]:
            self.assertEqual(len({v for k, v in seen.items() if k[0] == sid}), 1)
        self.assertEqual(configs["S1", "F2"][0], configs["S2", "F2"][0])
        self.assertNotEqual(configs["S1", "F2"][1], configs["S2", "F2"][1])

    def test_pinned_date_on_latest_packet_carries_over_real_reply_with_no_scope_propagation(self):
        self.start()
        result = self.op("briefPlanSave", self.eng, **self.prepare())
        a, b = result["items"]
        ans = dict(
            status="已答复",
            answer="原值以分记账，最终报送以元填报",
            author="访谈甲",
            day="2026-01-22",
            basis="口径页 7",
        )
        updated = self.op("briefNote", self.eng, id=a["id"], digest=a["digest"], answer=ans, key="Q008")
        self.assertEqual(updated["record"]["answered"], 1)
        self.assertNotIn(ans["answer"], str(self.op("briefSurvey", self.eng)))
        self.assertFalse(self.op("briefDetail", self.eng, id=b["id"])["packet"]["answers"])
        view = self.op("briefSurvey", self.eng)
        scene = next(s for s in view["scenes"] if s["id"] == "S1")
        self.assertEqual(scene["prior"]["revision"], 2)
        preview = self.op(
            "briefPreview", self.eng, id=updated["record"]["id"], digest=updated["record"]["digest"]
        )
        self.assertEqual(preview["counts"]["statements"], 1)
        self.assertNotIn("分场核对", str(preview))

    def test_arrangement_uses_existing_meeting_including_unfinished_mid_revision(self):
        self.start()
        info = self.input | dict(version=1, scene="S3", title="其他资产访谈", text="取数时点：按报告日。")
        initial = self.op("analyze", self.eng, input=info)
        saved = self.op(
            "draft",
            self.eng,
            input=initial["analysis"]["source"],
            stamp=initial["analysis"]["stamp"],
            series=initial["series"],
            revision=0,
            plan=initial["plan"],
            note="初步核实",
        )
        scene = next(r for r in self.op("briefSurvey", self.eng)["scenes"] if r["id"] == "S3")
        self.assertEqual(scene["prior"]["id"], saved["id"])
        self.assertEqual(scene["state"], "已有访谈")

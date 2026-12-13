"""Reconcile a non-overlapping set of rows and reproduce every result from the single-cell tool."""

from unittest import TestCase
from . import test_grid_breakdown as one, test_brief_dispatch as files


class Axis(TestCase):
    call = one.Breakdowns.call
    upload = one.Breakdowns.upload
    done = one.Breakdowns.done
    fixture = one.Breakdowns.fixture
    run_grid = one.Breakdowns.run_grid
    config = one.Breakdowns.config
    source = one.Breakdowns.source
    ordinary = one.Breakdowns.ordinary
    sample = one.Breakdowns.sample

    def setUp(self):
        one.Breakdowns.setUp(self)
        self.params = self.focus | dict(
            axis="g2", filters=[], detail=self.sample(), note="合成业务定义的贷款分项按分类各自核对"
        )
        self.assign = [dict(value=v, code=c, reason="") for v, c in [("公司", "01"), ("个人", "02")]]

    def review(self, **change):
        return self.call("gridAxis", **(self.params | change))

    def request(self):
        return self.params | dict(stamp=self.review()["stamp"], confirmed=True, assign=self.assign)

    def test_agrees_with_each_independent_cell_preserves_coverage_and_export(self):
        view = self.review()
        self.assertEqual(view["codes"][0]["proposed"], "02")
        self.assertEqual(view["codes"][1]["proposed"], "")
        self.assertTrue(view["targets"][-1]["hold"])
        self.assertEqual([x["included"] for x in view["sides"]], [5, 5])
        req = self.request()
        out = self.call("gridAxisRun", **req)
        self.assertEqual(out["stats"], {"两侧偏离": 2, "未建立对应": 2, "另核": 1})
        for row in out["outcomes"]:
            if not row["values"]:
                self.assertIsNone(row["initialGap"])
                continue
            single = self.call(
                "gridExplain",
                **(self.params | dict(k=row["k"], filters=[dict(id="g2", values=row["values"])])),
            )
            self.assertEqual(row["amounts"], [single["left"], single["right"]])
            for col in ("initialGap", "priorGap", "net"):
                self.assertEqual(row[col], single[col])
        with self.call("gridAxisFile", **req, token=out["token"]).stream as f:
            tabs = files.opened(f.read())
        self.assertEqual([s["name"] for s in tabs], ["核对范围", "逐项复算", "归类底稿"])
        self.assertIn(out["token"], str(tabs[0]))
        self.assertEqual(
            tabs[1]["rows"][2][6:13], ["435000", "434800", "435900", "436000", "200", "-1100", "-100"]
        )
        self.assertEqual(tabs[2]["rows"][1][5], "02")

    def test_incomplete_duplicate_total_wrong_source_and_silent_exclusion_rejected(self):
        req = self.request()
        item, other = self.assign
        for change in (
            dict(confirmed=False),
            dict(stamp="x"),
            dict(assign=self.assign[:1]),
            dict(assign=[item, item]),
            dict(assign=[item | dict(code="05"), other]),
            dict(assign=[item | dict(code=""), other]),
            dict(assign=[item | dict(code="08"), other]),
            dict(assign=[item | dict(value="外来"), other]),
            dict(note="当期调整后的筛选口径"),
            dict(filters=[dict(id="g2", values=["个人"])]),
            dict(axis="f7"),
            dict(axis="g0"),
            dict(project=self.q),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.call("gridAxisRun", **(req | change))
        with self.assertRaises(ValueError):
            self.call("gridAxisFile", **req, token="x")

    def test_exclusion_reason_and_many_to_one_no_implicitly_added_total(self):
        req = self.request()
        req["assign"][0].update(code="", reason="公司贷款另批核对")
        out = self.call("gridAxisRun", **req)
        self.assertEqual(out["excluded"], {"公司": "公司贷款另批核对"})
        self.assertEqual(out["selected"], 1)
        req["assign"][0].update(code="02", reason="")
        both = self.call("gridAxisRun", **req)
        self.assertEqual(both["outcomes"][1]["amounts"], ["440600", "440600"])
        with self.assertRaises(ValueError):
            self.call("gridAxisFile", **req, token=out["token"])

    def test_missing_dimension_duplicate_identifier_bad_amount_or_no_detail(self):
        x = self.ordinary("X,3,0017,CNY,个人\nY,6,0017,CNY,\n", "X,4,0017,CNY,个人\n")
        view = self.review(detail=x)
        self.assertEqual(view["sides"][0]["unknown"], 1)
        with self.assertRaisesRegex(ValueError, "未能确定"):
            self.call("gridAxisRun", **(self.request() | dict(detail=x, stamp=view["stamp"])))
        self.params["detail"] = self.ordinary(
            "X,3,0017,CNY,个人\nX,3,0017,CNY,个人\nY,6,0017,CNY,公司\n", "X,4,0017,CNY,个人\n"
        )
        out = self.call("gridAxisRun", **self.request())
        self.assertEqual([i["status"] for i in out["outcomes"][:2]], ["单侧无明细", "明细待核"])
        self.assertTrue(all(i["net"] is None for i in out["outcomes"]))

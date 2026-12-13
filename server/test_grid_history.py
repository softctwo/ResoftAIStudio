"""A confirmed mapping can be recalled as a suggestion. A renamed line isn't silently accepted."""

from copy import deepcopy
from unittest import TestCase
from . import grid_history, test_grid_axis as previous, standards


class Archive(TestCase):
    call = previous.Axis.call
    upload = previous.Axis.upload
    done = previous.Axis.done
    fixture = previous.Axis.fixture
    run_grid = previous.Axis.run_grid
    config = previous.Axis.config
    source = previous.Axis.source
    ordinary = previous.Axis.ordinary
    sample = previous.Axis.sample
    review = previous.Axis.review
    request = previous.Axis.request
    setUp = previous.Axis.setUp

    def freeze(self, **kw):
        req = self.request() | kw
        out = self.call("gridAxisRun", **req)
        return self.call("gridAxisSave", **req, token=out["token"], title="贷款分类复算")

    def ref(self, x):
        return dict(previous=x["id"], previousDigest=x["digest"])

    def compare(self, x, view):
        with self.s.db() as db:
            return grid_history.compare(db, self.p, self.ref(x), view)

    def test_wire_binding_ignores_new_documents_but_rejects_changed_xml_path_or_rule(self):
        source = dict(id="first", xml=dict(path="A/B"))
        cfg = dict(
            wire=dict(version=1, headers=["A", "B"], columns=[dict(kind="number")], docs=["d1"]),
            left=source,
            right=source,
        )
        key = grid_history.wire_signature(cfg)
        cfg["wire"]["docs"] = ["d2"]
        source.update(id="second")
        self.assertEqual(grid_history.wire_signature(cfg), key)
        changed = deepcopy(cfg)
        changed["left"]["xml"]["path"] = "C/B"
        self.assertNotEqual(grid_history.wire_signature(changed), key)
        cfg["wire"]["columns"][0]["kind"] = "text"
        self.assertNotEqual(grid_history.wire_signature(cfg), key)
        x = self.freeze()["record"]
        view = self.review()
        view["detail"]["wireSignature"] = key
        self.assertIn("报文结构与逐列规则", self.compare(x, view)["changes"])

    def test_export_original_sheet_includes_lineage_and_requires_digest(self):
        x = self.freeze()["record"]
        self.assign[0].update(code="", reason="原值范围调整后另核")
        y = self.freeze(**self.ref(x))["record"]
        export = dict(record=y["id"], token=y["digest"], confirmed=True)
        with self.call("gridAxisArchiveFile", **export).stream as f:
            tabs = previous.files.opened(f.read())
        self.assertEqual(len(tabs), 3)
        self.assertIn(x["digest"], str(tabs[0]))
        self.assertIn(y["digest"], str(tabs[0]))
        self.assertIn("原值范围调整后另核", str(tabs[2]))
        for delta in (dict(token=x["digest"]), dict(confirmed=False), dict(record=x["id"])):
            with self.assertRaises(ValueError):
                self.call("gridAxisArchiveFile", **(export | delta))

    def test_preserve_source_exclusions_never_reinstate_and_idempotence(self):
        self.assign[0].update(code="", reason="对公另按专项核对")
        first = self.freeze()
        x = first["record"]
        self.assertFalse(first["existing"])
        self.assertEqual(self.freeze(), dict(existing=True, record=x))
        self.assertEqual(self.review()["history"]["items"], [x])
        self.assertEqual(self.call("gridAxisList", **self.params, q="另一个")["items"], [])
        self.assertEqual(self.call("gridAxisList", **self.params, q="分类")["items"], [x])
        p = self.call("gridAxisRecall", **self.request(), **self.ref(x))
        self.assertEqual(p["counts"], {"原已排除": 1, "可供核对": 1})
        self.assertFalse(p["items"][1]["usable"])
        self.assertEqual(p["items"][1]["reason"], "对公另按专项核对")
        self.assign[0].update(code="01", reason="")
        y = self.freeze(**self.ref(x))["record"]
        data = self.call("gridAxisRecord", record=y["id"])
        self.assertEqual(data["source"]["same"], 1)
        self.assertEqual(data["source"]["source"]["digest"], x["digest"])
        self.assertEqual(data["outcome"]["mapping"], {"个人": "02", "公司": "01"})
        self.assertEqual(
            self.call("gridAxisRecord", record=x["id"])["outcome"]["excluded"], {"公司": "对公另按专项核对"}
        )

    def test_new_missing_renamed_and_compatible_date_reorder(self):
        x = self.freeze()["record"]
        fresh = self.review()
        later = deepcopy(fresh)
        later["cell"]["date"] = "2026-10-31"
        later["targets"].reverse()
        prior = self.compare(x, later)
        self.assertEqual(prior["counts"], {"可供核对": 2})
        # Reorder the same paired attributes while retaining their physical names.
        fresh["detail"]["columns"].reverse()
        self.assertEqual(self.compare(x, fresh)["counts"], prior["counts"])
        fresh["targets"][1]["captions"][0] = "已核销个人贷款 / 期末"
        fresh["codes"][1]["value"] = "居民"
        diff = self.compare(x, fresh)
        self.assertEqual(diff["counts"], {"本期新增": 1, "行列名称有变": 1})
        self.assertEqual(diff["missing"], ["公司"])
        self.assertFalse(any(c["usable"] for c in diff["items"]))

    def test_incompatible_unit_key_or_filter_blocks_even_when_class_names_match(self):
        x = self.freeze()["record"]
        for delta, label in (("unit", "金额单位"), ("key", "业务键"), ("filter", "公共条件")):
            fresh = self.review()
            if delta == "unit":
                fresh["detail"]["units"]["left"] = "千元"
            if delta == "key":
                fresh["detail"]["columns"][0]["right"] = "新借据号"
            if delta == "filter":
                fresh["plan"]["filters"] = [dict(id="k0", values=["A"])]
            diff = self.compare(x, fresh)
            self.assertIn(label, diff["changes"])
            self.assertEqual(diff["counts"], {"公共口径有变": 2})

    def test_fails_closed_on_mismatched_digests_roles_period_and_project(self):
        x = self.freeze()["record"]
        with self.assertRaises(ValueError):
            self.call("gridAxisRecord", project=self.q, record=x["id"])
        with self.assertRaises(ValueError):
            self.call("gridAxisRecall", **self.request(), previous=x["id"], previousDigest="wrong")
        with self.assertRaises(ValueError):
            self.call("gridAxisSave", **self.request(), token="stale", title="旧底稿")
        for key in ("date", "org", "demo"):
            v = self.review()
            if key == "date":
                v["cell"]["date"] = "2026-08-31"
            if key == "org":
                v["cell"]["key"][0] = "0018"
            if key == "demo":
                v["cell"]["demo"] = False
            with self.assertRaises(ValueError):
                self.compare(x, v)
        with self.s.db() as db:
            db.execute(
                "UPDATE grid_calculations SET payload=? WHERE id=?", (standards.pack({"bad": True}), x["id"])
            )
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.call("gridAxisRecord", record=x["id"])

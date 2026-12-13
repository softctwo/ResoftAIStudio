"""Cross-check a multi-column snapshot against independent single-column receipts."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from . import delta_lookup, delta_scan, materials, team, test_delta_lookup as kit

HEADER = "key,base_fen,ledger_yuan,scope_yuan,before_yuan,日期,币种"
RAW = """k,10000,0,0,100,20261130,CNY
l,10100,2,2,105,20261130,CNY
m,5000,0,0,50,20261130,CNY"""
FIELDS = {
    kind: dict(amount=col, unit=unit)
    for kind, col, unit in [
        ("base", "base_fen", "分"),
        ("ledger", "ledger_yuan", "元"),
        ("scope", "scope_yuan", "元"),
        ("before", "before_yuan", "元"),
    ]
}


class Bundle(TestCase):
    setUp = kit.Lookup.setUp
    call = kit.Lookup.call
    op = kit.Lookup.op
    work = kit.Lookup.work
    scope = kit.Lookup.scope
    upload = kit.Lookup.upload
    source = kit.Lookup.source
    start = kit.Lookup.start
    config = kit.Lookup.config
    items = kit.Lookup.items
    done = kit.Lookup.done
    setup = kit.Lookup.setup
    send = kit.Lookup.send
    sign = kit.Lookup.sign
    req = kit.Lookup.req
    see = kit.Lookup.see
    check_documents = kit.Lookup.check_documents

    def params(self, raw=RAW, **options):
        doc = self.source(raw, "多列核实.csv", HEADER)
        config = (
            dict(
                source=doc,
                keys=["key"],
                day="日期",
                currency="币种",
                fixed="CNY",
                reportDay="2026-11-30",
                basis="按本期人民币底稿逐笔复核",
            )
            | options
        )
        return dict(config=config, amounts=deepcopy(FIELDS))

    def preview(self, b, p):
        return self.op("proofSetScan", self.maker, **b, **p)

    def apply(self, b, p, v, refs=None, **kw):
        args = dict(
            token=v["token"],
            confirmed=True,
            selection=refs if refs is not None else [x["ref"] for x in v["rows"] if x["ready"]],
        )
        return self.op("proofSetApply", self.maker, **b, **p, **(args | kw))

    def test_one_physical_scan_four_roles_independent_stamps_and_archive(self):
        b = self.setup()
        p = self.params()
        with patch.object(
            delta_lookup, "scan_columns_material", wraps=delta_lookup.scan_columns_material
        ) as work:
            v = self.preview(b, p)
            self.assertEqual(work.call_count, 1)
            self.assertEqual(v["statuses"], {"可带入": 3})
            self.assertEqual(v["stats"]["read"], 3)
            rows = {x["key"][0]: x for x in v["rows"]}
            self.assertEqual(rows["l"]["math"]["expected"], "105")
            self.assertEqual(rows["k"]["math"]["current"], "-2")
            self.assertEqual(rows["m"]["math"]["manual"], "-5")
            self.assertIn("核实审批", str(rows["m"]["math"]["signals"]))
            result = self.apply(b, p, v)
            self.assertEqual(result["added"], {k: 3 for k in FIELDS})
            self.assertEqual(work.call_count, 1)
            doc = b | dict(form=result["form"])
            plan = self.op("preview", **doc)
            self.assertEqual(work.call_count, 1)
            self.assertEqual(len(plan["matches"]), 4)
        for k, source in result["form"]["lookups"].items():
            self.assertEqual(
                source["stamp"], self.see(b, p["config"] | dict(kind=k) | p["amounts"][k])["stamp"]
            )
        self.assertEqual(len(result["form"]["references"]), 5)
        with self.assertRaisesRegex(ValueError, "已经关联"):
            self.preview(doc, p)
        with (
            patch.object(delta_scan, "TTL", -1),
            patch.object(
                delta_lookup, "scan_columns_material", wraps=delta_lookup.scan_columns_material
            ) as work,
        ):
            saved = self.op("save", self.maker, **doc)
            self.assertEqual(work.call_count, 1)
            self.assertTrue(saved)
        self.assertEqual(
            next(
                r["uses"]
                for r in materials.list_files(self.s, self.p)
                if r["id"] == p["config"]["source"]["id"]
            ),
            len(FIELDS),
        )

    def test_atomic_row_when_one_amount_is_unsafe_or_manual_amount_conflicts(self):
        b = self.setup()
        p = self.params(RAW.replace("10100,2", "10100,坏值"))
        first = self.preview(b, p)
        keys = {r["key"][0]: r["ref"] for r in first["rows"]}
        b["form"]["answers"][keys["m"]] = dict(before="49")
        v = self.preview(b, p)
        self.assertEqual(v["statuses"], {"可带入": 1, "需核实": 2})
        self.assertIn("金额冲突", str(v))
        self.assertIn("金额无效", str(v))
        with self.assertRaisesRegex(ValueError, "不能带入"):
            self.apply(b, p, v, list(keys.values()))
        result = self.apply(b, p, v)
        self.assertEqual(result["count"], 1)
        self.assertNotIn(keys["l"], result["form"]["answers"])
        self.assertEqual(result["form"]["answers"][keys["m"]]["before"], "49")
        self.assertTrue(all(v["selection"] == [keys["k"]] for v in result["form"]["lookups"].values()))

    def test_different_period_duplicate_and_invalid_currency_are_not_hidden(self):
        b = self.setup()
        p = self.params(
            RAW.replace("105,20261130", "105,20261031").replace("50,20261130,CNY", "50,20261130,USD")
            + "\nk,1,0,0,0,20261130,CNY"
        )
        v = self.preview(b, p)
        self.assertEqual(v["statuses"], {"需核实": 3})
        for error in ("重复键", "日期不符", "币种不符"):
            self.assertIn(error, str(v))
        p["config"]["onlyDay"] = True
        v = self.preview(b, p)
        self.assertEqual(v["stats"]["filtered"], 1)
        self.assertIn("本期缺失", str(v))

    def test_missing_historical_record_skips_only_nonapplicable_column_without_zero(self):
        run = self.start(self.config("k,98\nl,107", "l,105\nm,55"))
        b = self.setup(self.scope(run))
        p = self.params()
        v = self.preview(b, p)
        r = {x["key"][0]: x for x in v["rows"]}
        self.assertIsNone(r["m"]["lv"])
        self.assertIsNone(r["k"]["rv"])
        self.assertTrue(r["k"]["cells"]["before"]["skip"])
        self.assertIsNone(r["k"]["math"]["manual"])
        self.assertFalse(r["k"]["math"]["comparable"])
        new = self.apply(b, p, v)
        self.assertEqual(new["added"]["before"], 2)
        self.assertEqual(new["added"]["base"], 3)
        self.assertNotIn("before", new["form"]["answers"][r["k"]["ref"]])
        new = self.apply(b, p, v, [r["k"]["ref"]])
        self.assertNotIn("before", new["form"]["lookups"])
        self.assertEqual(len(self.op("preview", **(b | dict(form=new["form"])))["matches"]), 3)

    def test_change_of_evidence_or_role_conflicts_invalidates_authorization(self):
        b = self.setup()
        p = self.params()
        v = self.preview(b, p)
        with self.assertRaises(ValueError):
            self.apply(b, p, v, confirmed=False)
        for k in ("unit", "amount"):
            changed = deepcopy(p)
            changed["amounts"]["base"][k] = "元" if k == "unit" else "before_yuan"
            with self.assertRaisesRegex(ValueError, "预检|共用"):
                self.apply(b, changed, v)
        with self.assertRaisesRegex(ValueError, "两至四"):
            self.preview(b, p | dict(amounts={"base": FIELDS["base"]}))
        with self.assertRaisesRegex(ValueError, "流水"):
            self.preview(b, self.params(aggregate={}))
        b["form"]["owner"] = "另一人"
        with self.assertRaisesRegex(ValueError, "预检"):
            self.apply(b, p, v)
        doc = next(d for d in materials.list_files(self.s, self.p) if d["id"] == p["config"]["source"]["id"])
        materials.verify(self.s, self.p, doc).write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.preview(b, p)

    # Validate even when callers bypass the dialog or alter unrelated fields.
    def test_authorization_no_other_projects_and_no_calculation_on_inputs(self):
        b = self.setup()
        p = self.params()
        for op in ("proofSetScan", "proofSetApply"):
            with self.assertRaises(team.Denied):
                self.op(op, self.guest, **b, **p)
        q = self.s.new_project("另一个项目")["id"]
        foreign = self.upload(HEADER + "\n" + RAW, project=q)
        with self.assertRaisesRegex(ValueError, "当前项目"):
            self.preview(b, self.params(source=dict(id=foreign["id"])))
        with self.assertRaisesRegex(ValueError, "副本"):
            self.preview(b, self.params(source=self.source("k,98\nl,107\nm,50")))
        with self.assertRaisesRegex(ValueError, "只需"):
            wrong = deepcopy(p)
            wrong["amounts"]["before"]["source"] = p["config"]["source"]
            self.preview(b, wrong)

    def test_recheck_existing_reference_and_protect_handwritten_previous_value(self):
        b = self.setup()
        p = self.params()
        row = self.preview(b, p)["rows"][0]
        b["form"]["answers"][row["ref"]] = dict(base=row["cells"]["base"]["value"], note="已人工核对")
        v = self.preview(b, p)
        form = self.apply(b, p, v)["form"]
        self.assertEqual(form["lookups"]["base"]["retained"], [row["ref"]])
        self.assertEqual(form["answers"][row["ref"]]["note"], "已人工核对")
        form["answers"][row["ref"]]["ledger"] = "9000"
        with self.assertRaisesRegex(ValueError, "替换|清除"):
            self.op("save", self.maker, **(b | dict(form=form)))

    def test_late_role_cannot_count_an_existing_material_amount_again(self):
        b = self.setup()
        p = self.params()
        used = self.apply(
            b,
            p | dict(amounts={k: p["amounts"][k] for k in ("base", "before")}),
            self.preview(b, p | dict(amounts={k: p["amounts"][k] for k in ("base", "before")})),
        )
        b["form"] = used["form"]
        pending = p | dict(amounts=dict(ledger=FIELDS["base"], scope=FIELDS["scope"]))
        v = self.preview(b, pending)
        self.assertEqual(v["statuses"], {"需核实": 3})
        self.assertIn("重复计算", str(v))

"""Version attribution by physical source, with exact signed contributions and partial contradictions."""

from copy import deepcopy
from unittest import TestCase
from . import compose_replay_lab as lab, mapping_store, test_batches as batch, test_delta_replay as fixture


class Replay(TestCase):
    setUp = fixture.Replay.setUp
    op = fixture.Replay.op
    work = fixture.Replay.work
    scope = fixture.Replay.scope
    sign = fixture.Replay.sign
    send = fixture.Replay.send
    req = fixture.Replay.req
    start = fixture.Replay.start
    config = fixture.Replay.config
    source = fixture.Replay.source
    upload = fixture.Replay.upload
    call = fixture.Replay.call
    items = fixture.Replay.items
    done = fixture.Replay.done
    confirm = fixture.Replay.confirm
    attach = fixture.Replay.attach
    plan = fixture.Replay.plan
    check = fixture.Replay.check

    def scenario(self, dual=True, modify=None, later=False):
        for i in range(1, 2 + int(dual) + int(later)):
            book = lab.edition(i)
            if modify:
                modify(book, i)
            mapping_store.save(self.s, self.p, book, i - 1, f"核实单 {i}")

        def output(b):
            return lab.statements(b).decode("utf-8-sig").split("\n", 1)[1]

        run = self.start(
            self.config(
                output(True),
                output(False),
                lab.statements(True).decode("utf-8-sig").split("\n", 1)[0],
                keys=[batch.pair(k) for k in lab.KEYS],
                groups=[batch.pair("ccy")],
                value=batch.pair("principal"),
            )
        )
        b = self.work(self.scope(run))
        cfg = self.plan(b)
        if later:
            cfg["against"] = 2
        self.mapping = self.attach(b, cfg)["mapTrace"]
        plan = self.op("replayPlan", **b, dual=dual)
        self.menu = plan
        raw = {row[1]: data for row, data in zip(lab.loan.SOURCE, lab.loan.inputs(), strict=True)}
        params = dict(
            mapping=self.mapping["stamp"],
            basis="取数单 A-17，当日全量贷款快照",
            date=lab.loan.DAY,
            dual=dual,
            unit="元",
            currency="ccy" if plan["currency"] else "",
            keys=lab.KEYS,
            bindings=[
                dict(key=v["key"], source=dict(id=self.upload(raw[v["system"]], v["system"] + ".csv")["id"]))
                for v in plan["sources"]
            ],
        )
        return b, params

    def test_real_outputs(self):
        b, cfg = self.scenario()
        self.assertTrue(self.menu["canCompare"], self.menu.get("reason"))
        self.assertEqual(len(self.menu["sources"]), 5)
        self.assertEqual(self.mapping["items"][0]["differences"], ["源字段定义", "字段组成", "来源约束"])
        data = self.check(b, cfg)
        self.assertEqual(data["counts"], {"关联版本吻合基准": 1, "未完全重现": 1})
        by_key = {r["key"][1]: r for r in data["results"]}
        a = by_key["0001"]
        self.assertEqual(a["movement"]["total"], "440")
        self.assertEqual([r["delta"] for r in a["movement"]["sources"]], ["440", "0", "0"])
        self.assertEqual(a["movement"]["sources"][0]["system"], "网贷系统")
        self.assertEqual([p["raw"] for p in a["values"]], ["1562.00", "2002.00"])
        self.assertEqual(by_key["0002"]["movement"]["total"], "1000.01")
        self.assertEqual([p["raw"] for p in by_key["0002"]["values"]], ["705.60", "1705.61"])

    def test_fixed_orientation_conditional_reconciliation_and_immutable_stamp(self):
        b, cfg = self.scenario()
        linked = cfg | dict(linkedSide="基准")
        data = self.op("replayCheck", **b, config=linked)
        a = data["reconciliation"][0]
        self.assertEqual(
            (a["reported"], a["computed"], a["residual"], a["gross"]), ("1415.01", "1440.01", "-25", "25")
        )
        self.assertEqual((a["current"], a["baseline"], a["unresolved"]), (0, 1, 1))
        by_key = {r["key"][1]: r for r in data["results"]}
        c = by_key["0002"]["reconciliation"]
        self.assertEqual(
            (c["baseline"], c["current"], c["residual"], c["unresolved"]), ("25", "0", "-25", ["基准"])
        )
        with self.assertRaises(ValueError):
            self.op(
                "replayApply",
                **b,
                config=linked | dict(linkedSide="本次"),
                token=data["token"],
                confirmed=True,
            )
        proof = self.op("replayApply", **b, config=linked, token=data["token"], confirmed=True)
        self.assertTrue(any("手工台账" in r for r in proof["alerts"]))
        self.assertEqual(data["stamp"], proof["replayTrace"]["stamp"])

    def test_no_implicit_assignment_no_reinterpretation_of_units_or_reused_snapshot(self):
        b, cfg = self.scenario()
        result = self.op("replayCheck", **b, config=cfg)
        self.assertNotIn("reconciliation", result)
        for params in (dict(unit="万元"), dict(linkedSide="猜测"), dict(dual=False, linkedSide="本次")):
            with self.assertRaises(ValueError):
                self.op("replayCheck", **b, config=cfg | params)
        wrong = deepcopy(cfg)
        wrong["bindings"][3]["source"] = wrong["bindings"][2]["source"]
        with self.assertRaisesRegex(ValueError, "分别"):
            self.op("replayCheck", **b, config=wrong)
        self.assertTrue(all("raw" in r for r in result["results"][0]["values"][0]["parts"][0]["examples"]))

    # Download applies to exactly one investigated item, field and version.
    def test_full_origin_exhibit(self):
        import base64
        from . import mapping_excel

        b, cfg = self.scenario()
        cfg["linkedSide"] = "基准"
        data = self.op("replayCheck", **b, config=cfg)
        r = next(r for r in data["results"] if r["key"][1] == "0001")
        args = dict(
            **b, config=cfg, token=data["token"], confirmed=True, ref=r["ref"], index=r["index"], edition=2
        )
        doc = self.op("replayParts", **args)
        with doc.stream as f:
            excel = mapping_excel.read_workbook("核实.xlsx", base64.b64encode(f.read()).decode())["sheets"]
        self.assertEqual([r["name"] for r in excel], ["复算范围", "来源小计", "逐笔贡献"])
        cover = dict(excel[0]["rows"])
        self.assertEqual(
            (cover["回放摘要"], cover["关联版对应"], cover["计算结果"]), (data["stamp"], "基准", "2002.00")
        )
        rows = excel[2]["rows"][1:]
        self.assertEqual(len(rows), 6)
        self.assertEqual(sum(float(r[4]) for r in rows), 2002)
        for bad in (
            dict(index=7),
            dict(edition=3),
            dict(edition=True),
            dict(ref="无效"),
            dict(confirmed=False),
            dict(token="无效"),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.op("replayParts", **(args | bad))

    # Reconciliation and snapshots have the same review boundary as other evidence.
    def test_docs_approval_and_material_recheck(self):
        from . import materials, team
        from zipfile import ZipFile
        from unittest.mock import patch

        b, cfg = self.scenario()
        cfg["linkedSide"] = "基准"
        data = self.op("replayCheck", **b, config=cfg)
        r = data["results"][0]
        args = dict(
            **b, config=cfg, token=data["token"], confirmed=True, ref=r["ref"], index=r["index"], edition=2
        )
        with self.assertRaises(team.Denied):
            self.op("replayParts", self.guest, **args)
        self.check(b, cfg)
        row = self.send(b, self.maker)
        with self.s.db() as db:
            path = materials._path(
                self.s, self.p, materials.get(db, self.p, cfg["bindings"][-1]["source"]["id"])
            )
            self.assertEqual(db.execute("select count(*) from extract_runs").fetchone()[0], 0)
        raw = path.read_bytes()
        path.write_bytes(raw.replace(b"K09", b"K10"))
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.op("replayParts", **args)
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.sign("approve", row, self.reviewer)
        path.write_bytes(raw)
        with patch("server.delta_replay.execute", side_effect=AssertionError("approval reran ETL")):
            self.sign("approve", row, self.reviewer)
            with ZipFile(self.op("excel", id=row["id"]).stream) as z:
                self.assertIsNone(z.testzip())
                for name in ("分路贡献", "分路取法", "版本变化", "报送余差"):
                    self.assertIn(name, z.read("xl/workbook.xml").decode())
            with ZipFile(self.op("word", id=row["id"]).stream) as z:
                self.assertIn("余差 -25 元", z.read("word/document.xml").decode())
        self.assertFalse(list(self.s.root.glob(".replay-*")))

    def test_reversed_orientation_and_both_sides_wrong(self):
        from . import compose_replay as cr

        b, cfg = self.scenario()
        swap = self.op("replayCheck", **b, config=cfg | dict(linkedSide="本次"))
        group = swap["reconciliation"][0]
        self.assertEqual(group["computed"], "-1440.01")
        self.assertEqual((group["unresolved"], group["current"], group["baseline"]), (2, 2, 2))

        def pair(a, b):
            return [dict(value=a), dict(value=b)]

        zero = cr.residual(pair("10", "17"), pair("18", "11"), "基准", "0.01")
        self.assertEqual(
            (zero["reconciliation"]["residual"], zero["reconciliation"]["unresolved"]),
            ("0", ["本次", "基准"]),
        )
        self.assertEqual(
            cr.residual(pair("10", "17"), pair("18", "11"), "基准", "1")["reconciliation"]["unresolved"], []
        )
        self.assertEqual(
            cr.residual([dict(error="未命中"), dict(value="17")], pair("18", "11"), "基准", "2"), {}
        )
        self.assertEqual(
            len(cr.summarize([{"currency": k, **zero} for k in ("CNY", "USD")])["reconciliation"]), 2
        )

    def test_single_and_duplicate_input_blocked(self):
        b, cfg = self.scenario(False)
        data = self.op("replayCheck", **b, config=cfg)
        self.assertNotIn("movement", data["results"][0])
        self.assertTrue(data["results"][0]["values"][0]["parts"])
        cfg["bindings"][-1]["source"]["id"] = self.upload(lab.loan.conflicting(), "流水冲突.csv")["id"]
        bad = self.op("replayCheck", **b, config=cfg)
        self.assertEqual(bad["ready"], 0)
        self.assertTrue(all(r["values"][0]["error"] for r in bad["results"]))

    def test_signed_contribution_and_alias(self):
        def alter(book, i):
            if i == 2:
                for row in book["sheets"][9]["rows"]:
                    if row[1:3] == ["F07", "SMALL"]:
                        row[5] = "减"

        b, cfg = self.scenario(modify=alter)
        data = self.op("replayCheck", **b, config=cfg)
        row = next(r for r in data["results"] if r["key"][1] == "0001")
        self.assertEqual(
            (row["movement"]["total"], row["movement"]["sources"][0]["change"]), ("-2077.94", "取法变化")
        )
        small = row["movement"]["sources"][0]
        self.assertEqual(small["amounts"], ["1258.97", "-1258.97"])
        self.assertEqual(small["delta"], "-2517.94")
        self.assertEqual(small["system"], "小微贷系统")

    # Real investigations may need V1 vs V2 when V3 has already been deployed.
    def test_pair_can_be_older_than_latest_and_frozen(self):
        b, cfg = self.scenario(later=True)
        self.assertEqual([e["version"] for e in self.menu["editions"]], [1, 2])
        self.assertEqual(self.op("mapIndex", **b)["latest"], 3)
        self.check(b, cfg)
        row = self.send(b, self.maker)
        mapping_store.save(self.s, self.p, lab.edition(4), 3, "新增版本")
        self.sign("approve", row, self.reviewer)
        original = self.op("detail", id=row["id"])["proof"]
        self.assertEqual(original["mapTrace"]["config"]["against"], 2)
        self.assertEqual([e["version"] for e in original["replayTrace"]["editions"]], [1, 2])

    def test_cannot_switch_comparison_after_check(self):
        b, _ = self.scenario(later=True)
        del b["form"]["mappingRef"]
        cfg = self.plan(b)
        config = cfg | dict(against=2)
        valid = self.op("mapCheck", **b, config=config)
        self.assertEqual(valid["config"]["against"], 2)
        with self.assertRaises(ValueError):
            self.op(
                "mapApply",
                **b,
                config=cfg | dict(against=3),
                basis="合成取数记录",
                token=valid["token"],
                confirmed=True,
            )
        for bad in (True, -1, 0, "2", 4, None):
            with self.assertRaises(ValueError):
                self.op("mapCheck", **b, config=cfg | dict(against=bad))

"""Check cross-stage evidence, paired field rules and a later replay using synthetic data only."""

import unittest
from zipfile import ZipFile
from . import test_wire as wire, test_deltas as delta, materials, team, mapping_excel

DAY = "2026-11-30"


class FieldTrace(unittest.TestCase):
    setUp = delta.Workflow.setUp
    op = delta.Workflow.op
    scope = delta.Workflow.scope
    work = delta.Workflow.work
    send = delta.Workflow.send
    sign = delta.Workflow.sign
    req = delta.Workflow.req
    call = wire.WireTest.call
    source = wire.WireTest.source
    upload = wire.WireTest.upload
    done = wire.WireTest.done
    items = wire.WireTest.items
    confirm = wire.WireTest.confirm
    plan = wire.WireTest.plan
    execute = wire.WireTest.execute
    start = delta.Workflow.start
    config = delta.Workflow.config

    def arrange(self, a="01,1\n", b="01,01\n"):
        run = self.execute(self.plan(a, b))
        return self.work(self.scope(run))

    def input(self, values="01,20261130,01\n", header="合同,报告日,状态", fields=None, keys=None, ccy=""):
        return dict(
            source=self.source(values, "独立核查.csv", header),
            keys=keys or ["合同"],
            day="报告日",
            currency=ccy,
            columns=fields or ["状态"],
            basis="受控回放编号 C101",
        )

    def make(self, base=None, **stages):
        return dict(asof=DAY, fields=["num"], inputs=dict(base=base or self.input(), **stages))

    def attach(self, body, config):
        packet = self.op("fieldScan", **body, config=config)
        self.assertFalse(packet["issues"])
        result = self.op("fieldApply", **body, config=config, confirmed=True, token=packet["token"])
        self.assertEqual(result["fieldTrace"]["stamp"], packet["stamp"])
        body["form"] = result["form"]
        return result

    def test_one_key_where_etl_changed_code(self):
        body = self.arrange()
        body["form"]["references"] = []
        cols = self.op("fieldMenu", **body)
        self.assertEqual([c["left"] for c in cols["choices"]], ["num"])
        cfg = self.make(source=self.input("01,2026-11-30,01"), built=self.input("01,2026-11-30,1"))
        result = self.attach(body, cfg)
        record = result["fieldTrace"]["records"][0]
        self.assertEqual(record["state"], "本次偏离")
        self.assertEqual(record["steps"], ["源系统 → 加工产出"])
        self.assertIn("加工后偏离", record["signals"])
        self.assertEqual(record["cells"]["base"]["value"], "01")
        self.assertEqual(record["cells"]["base"]["line"], 2)
        self.assertEqual(result["missing"], [])
        saved = self.op("save", **body)
        for s in cfg["inputs"].values():
            with self.assertRaisesRegex(ValueError, "材料已用于"):
                materials.drop(self.s, self.p, s["source"]["id"])
        data = self.op("detail", id=saved["id"])
        self.assertEqual(data["proof"]["fieldTrace"], result["fieldTrace"])

    # Guard against silent normalization, placeholders and false matches.
    def test_evidence_alignment_and_explicit_blanks(self):
        body = self.arrange()
        for raw, marker in [
            ("01,20261130,01\n01,20261130,01\n", "重复"),
            ("01,20261330,04\n", "无效"),
            ("01,20261129,01\n", "本期缺失"),
            ("1,20261130,01\n", "缺少该键"),
            ("01,20261130,\n", "未填"),
        ]:
            cfg = self.make(self.input(raw))
            check = self.op("fieldScan", **body, config=cfg)
            self.assertIn(marker, " ".join(check["issues"]))
            with self.assertRaisesRegex(ValueError, "缺失|冲突"):
                self.op("fieldApply", **body, config=cfg, token=check["token"], confirmed=True)
        cfg = self.make(self.input("01,20261129,1\n01,20261130,【空串】\n"))
        res = self.op("fieldScan", **body, config=cfg)
        self.assertEqual(res["records"][0]["cells"]["base"]["value"], "")
        self.assertEqual(res["records"][0]["state"], "两侧偏离")
        self.assertEqual(res["sources"][0]["stats"]["otherDay"], 1)

    # Two green inputs can agree on a wrong historic code.
    def test_both_deviate_and_replay_requires_expected_fields(self):
        body = self.arrange()
        body["form"].update(
            causes=["系统加工逻辑", "历史报送差错"],
            route="更正基准复测",
            references=[
                dict(kind="历史报送", reference="回执 0610"),
                dict(kind="加工依据", reference="ETL 取数 V2"),
            ],
        )
        plan = self.make(self.input("01,20261130,02"))
        proof = self.attach(body, plan)
        self.assertFalse(proof["missing"])
        self.assertEqual(proof["fieldTrace"]["counts"], {"两侧偏离": 1})
        row = self.sign("approve", self.send(body, self.maker), self.reviewer)

        def rerun(v):
            # Quoting the first field changes file bytes but not the business key.
            return self.execute(self.plan(f"01,{v}\n", f'"01",{v}\n'))

        wrong = rerun("03")
        replay = self.op("corrected", id=row["id"], retest=wrong["id"])
        self.assertFalse(replay["clear"])
        self.assertEqual(replay["counts"], {"仍偏离应报字段": 1})
        self.assertEqual(replay["items"][0]["fieldChecks"][0]["expected"], "02")
        with self.assertRaisesRegex(ValueError, "偏离"):
            self.sign("verify", row, self.reviewer, retest=wrong["id"], sha=wrong["sha"], receipt="演练")
        good = rerun("02")
        clear = self.op("corrected", id=row["id"], retest=good["id"])
        self.assertTrue(clear["clear"])
        resolved = self.sign(
            "verify", row, self.reviewer, retest=good["id"], sha=good["sha"], receipt="更正回执"
        )
        excel = self.op("excel", id=resolved["id"])
        with ZipFile(excel.stream) as z:
            workbook = z.read("xl/workbook.xml").decode()
            for s in ["字段核查", "字段原行", "字段依据", "字段复测"]:
                self.assertIn(s, workbook)
        word = self.op("word", id=resolved["id"])
        with ZipFile(word.stream) as z:
            self.assertIn("字段差异逐环节核查", z.read("word/document.xml").decode())

    def test_locked_regression_must_keep_counterparty_evidence(self):
        b = self.arrange()
        self.attach(b, self.make())
        submitted = self.send(b, self.maker)
        with self.assertRaises(team.Denied):
            self.sign("approve", submitted, self.maker)
        row = self.sign("approve", submitted, self.reviewer)
        nxt = self.execute(parent=b["run"], left=self.source("01,01", header="id,num"))
        d = self.op("detail", id=row["id"])
        self.assertTrue(d["later"]["items"][0]["fieldChecks"][0]["ok"])
        final = self.sign("verify", row, self.reviewer, retest=nxt["id"], sha=nxt["sha"])
        self.assertTrue(self.op("detail", id=final["id"])["verification"]["later"]["clear"])

    def test_ledger_and_transform_evidence(self):
        b = self.arrange("01,\n")
        cfg = self.make(ledger=self.input("01,2026/11/30,01"), source=self.input("01,20261130,【空串】"))
        b["form"].update(causes=["手工台账缺口"])
        trace = self.attach(b, cfg)
        self.assertIn("台账有值而本次为空", trace["fieldTrace"]["signals"])
        self.assertIn("手工台账缺口", [x["name"] for x in trace["suggestions"]])
        self.assertTrue(any("专用台账" in x for x in trace["missing"]))
        b["form"].update(control="按合同号建立补录台账，由信贷专员逐笔复核，不再缺失后退出。")
        self.assertEqual(self.op("preview", **b)["missing"], [])

    def test_adjustment_requires_review_not_motive(self):
        b = self.arrange("01,01\n", "01,1\n")
        cfg = self.make(before=self.input("01,2026-11-30,01"))
        proof = self.attach(b, cfg)
        self.assertEqual(proof["fieldTrace"]["signals"], {"调前与报送不一致": 1})
        self.assertFalse(proof["high"])
        self.assertTrue(any("人工调整核查" in x for x in proof["missing"]))
        b["form"].update(
            route="历史更正回执",
            causes=["历史报送差错", "人工调整"],
            adjustment="经办岗位需核实历史是否有临时替换",
            risk="审批待核实",
            riskNote="等待复核岗位查询调整流水",
            references=[dict(kind="历史报送", reference="监管回执")],
        )
        proof = self.op("preview", **b)
        self.assertTrue(proof["high"])
        self.assertFalse(proof["missing"])
        self.assertEqual(self.send(b)["state"], "待专项核查")

    # Only values of anomalous columns from the returned workbook may be attached.
    def test_spreadsheet_recognizes_stages_without_copying_history(self):
        from base64 import b64encode

        body = self.arrange()
        scope = dict(fields=["num"])
        payload = self.op("fieldSheet", **body, **scope).stream.read()
        with self.assertRaises(team.Denied):
            self.op("fieldSheet", self.guest, **body, **scope)
        book = mapping_excel.read_workbook("核查表.xlsx", b64encode(payload).decode())["sheets"]
        tabs = {s["name"]: s["rows"] for s in book}
        self.assertEqual(tabs["独立应报"][1][2], "")
        self.assertEqual(tabs["独立应报"][1][0], "01")

        def read():
            data = mapping_excel.write_workbook(book)
            doc = self.upload(data, "回收.xlsx")
            return self.op("fieldBundle", **body, **scope, material=doc["id"])

        with self.assertRaisesRegex(ValueError, "未识别"):
            read()
        tabs["独立应报"][1][2] = "01"
        tabs["加工产出"][1][2] = "1"
        cfg = read()
        self.assertEqual(set(cfg["inputs"]), {"base", "built"})
        with self.assertRaisesRegex(ValueError, "来源"):
            self.op("fieldScan", **body, config=cfg)
        for inp in cfg["inputs"].values():
            inp["basis"] = "合成复核流水 12"
        result = self.attach(body, cfg)
        self.assertTrue(result["fieldTrace"]["shared"])
        self.assertIn("加工产出偏离", result["fieldTrace"]["signals"])
        tabs["独立应报"][1][1] = "20261129"
        with self.assertRaisesRegex(ValueError, "报告日已改变"):
            read()
        tabs["独立应报"][1][1] = DAY
        tabs["加工产出"][1][0] = "1"
        with self.assertRaisesRegex(ValueError, "原项校验码"):
            read()

    def test_ordinary_detail_comparison_uses_full_values_and_storage_rules(self):
        pair = wire.common.pair
        long = "x" * 240
        run = self.start(self.config(f"01,3,{long}a", f"01,3,{long}b", "key,amt,code", fields=[pair("code")]))
        b = self.work(self.scope(run))
        self.assertEqual(self.op("fieldMenu", **b)["choices"][0]["kind"], "trim")
        cfg = self.make(self.input(f"01,20261130, {long}b "))
        cfg["fields"] = ["code"]
        proof = self.attach(b, cfg)
        self.assertEqual(proof["fieldTrace"]["records"][0]["state"], "本次偏离")
        self.assertEqual(proof["fieldTrace"]["records"][0]["left"]["raw"], long + "a")

    def test_multiple_fields_currency_reporting_date_and_numeric_normalization(self):
        columns = [
            wire.column("org", "key"),
            wire.column("id", "key"),
            wire.column("day", "day"),
            wire.column("ccy", "currency"),
            wire.column("status", "text"),
            wire.column("rt", "number"),
            wire.column("start", "calendar", required=True),
        ]
        plan = self.plan(
            "01,A,20261130,CNY,1,3.3,20261131\n",
            "01,A,2026-11-30,CNY,01,3.200,2026/10/02\n",
            "org,id,day,ccy,status,rt,start",
            columns=columns,
        )
        body = self.work(self.scope(self.execute(plan)))
        fields = ["start", "status", "rt"]

        def proposal(ccy="CNY", start="20261002"):
            base = self.input(
                f"A,01,20261130,01,3.20,{start},{ccy}\n",
                "合同,机构,报告日,状态,利率,起息日,币种",
                ["起息日", "状态", "利率"],
                ["机构", "合同"],
                "币种",
            )
            return dict(asof=DAY, fields=fields, inputs=dict(base=base))

        for p in [proposal("USD"), proposal(start="20260229"), proposal(start="【空串】")]:
            self.assertTrue(self.op("fieldScan", **body, config=p)["blocked"])
        result = self.attach(body, proposal())
        facts = result["fieldTrace"]
        self.assertEqual(facts["counts"], {"本次偏离": 3})
        self.assertEqual(facts["records"][0]["cells"]["base"]["value"], "2026-10-02")
        self.assertEqual(facts["records"][2]["cells"]["base"]["value"], "3.2")

    # Incomplete evidence or the same file in disguise must not replace an independent sign-off.
    def test_partial_columns_must_not_replace_whole_case_evidence(self):
        columns = [wire.column("id", "key"), wire.column("num"), wire.column("kind")]
        body = self.work(self.scope(self.execute(self.plan("01,1,B", "01,01,A", "id,num,kind", columns))))
        body["form"]["references"] = []
        proof = self.attach(body, self.make(built=self.input("01,20261130,1")))
        self.assertEqual(
            proof["fieldTrace"]["coverage"], dict(changes=2, uncoveredKeys=0, full=False, other=False)
        )
        self.assertIn("请补充依据 · 独立复算", proof["missing"])
        self.assertIn("请补充依据 · 加工依据", proof["missing"])
        self.assertTrue(any("覆盖部分" in x for x in proof["alerts"]))
        with self.assertRaises(ValueError):
            self.send(body)

    def test_isolate_sources_and_disallow_duplicate_interpretations(self):
        body = self.arrange()
        base = self.input()
        with self.assertRaisesRegex(ValueError, "同一列"):
            self.op("fieldScan", **body, config=self.make(base, source=self.input()))
        with self.assertRaisesRegex(ValueError, "表头和分隔符"):
            self.op(
                "fieldScan",
                **body,
                config=self.make(base, source=base | dict(source=base["source"] | dict(header=2))),
            )
        with self.assertRaisesRegex(ValueError, "原比对文件"):
            self.op(
                "fieldScan",
                **body,
                config=self.make(base | dict(source=self.source("01,1\n", "改名.csv", "id,num"))),
            )
        foreign = self.upload("合同,报告日,状态\n01,20261130,01", "跨项目.csv", self.q)
        with self.assertRaisesRegex(ValueError, "当前项目"):
            self.op("fieldScan", **body, config=self.make(base | dict(source=dict(id=foreign["id"]))))
        with self.assertRaises(team.Denied):
            self.op("fieldScan", self.guest, **body, config=self.make(base))

    def test_evidence_must_match_reviewed_scope_and_files_even_on_cache_hit(self):
        body = self.arrange()
        cfg = self.make()
        result = self.op("fieldScan", **body, config=cfg)
        with self.assertRaisesRegex(ValueError, "确认"):
            changed = cfg | dict(inputs=dict(base=cfg["inputs"]["base"] | dict(basis="替换后的另一笔")))
            self.op("fieldApply", **body, config=changed, confirmed=True, token=result["token"])
        self.attach(body, cfg)
        with self.s.db() as db:
            doc = materials.get(db, self.p, cfg["inputs"]["base"]["source"]["id"])
        path = materials._path(self.s, self.p, doc)
        path.write_bytes(path.read_bytes().replace(b",01\n", b",02\n"))
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.op("preview", **body)
        with self.assertRaisesRegex(ValueError, "先确认"):
            self.op("fieldDetach", **body)
        draft = self.op("fieldDetach", **body, confirmed=True)
        self.assertNotIn("fieldProof", draft["form"])

    def test_field_limit_is_enforced_by_server(self):
        fields = [f"f{i}" for i in range(13)]
        cols = [wire.column("id", "key")] + [wire.column(k) for k in fields]
        body = self.work(
            self.scope(
                self.execute(self.plan("01" + ",1" * 13, "01" + ",2" * 13, ",".join(["id", *fields]), cols))
            )
        )
        for selected in [fields, fields[:1] * 2, [], ["id"], ["no-such-field"]]:
            with self.assertRaisesRegex(ValueError, "成对差异"):
                self.op("fieldSheet", **body, fields=selected)
        self.assertEqual(len(self.op("fieldMenu", **body)["choices"]), 13)

    # Distinct amount and non-amount evidence must both survive the authoring process.
    def test_mixed_amount_and_field_changes_keep_separate_requirements(self):
        columns = [wire.column("id", "key"), wire.column("amt", "money"), wire.column("num")]
        body = self.work(self.scope(self.execute(self.plan("01,1,1", "01,2,01", "id,amt,num", columns))))
        body["form"]["references"] = []
        self.assertEqual([v["left"] for v in self.op("fieldMenu", **body)["choices"]], ["num"])
        result = self.attach(body, self.make(built=self.input("01,20261130,1")))
        self.assertTrue(result["fieldTrace"]["coverage"]["other"])
        self.assertIn("请补充依据 · 独立复算", result["missing"])
        self.assertIn("请补充依据 · 加工依据", result["missing"])

    def test_one_stage_may_be_sparse_without_guessing_its_missing_values(self):
        body = self.arrange("01,1\n02,2", "01,01\n02,02")
        body["form"]["references"] = []
        result = self.attach(
            body,
            self.make(base=self.input("01,20261130,01\n02,20261130,02"), built=self.input("01,20261130,1")),
        )
        self.assertEqual(result["fieldTrace"]["sources"][1]["filled"], 1)
        self.assertEqual(result["missing"], ["请补充依据 · 加工依据"])
        self.assertTrue(any("个别记录" in s for s in result["alerts"]))
        self.assertEqual(result["fieldTrace"]["signals"], {"加工产出偏离": 1})

    # Empty amount selectors never identify the same non-monetary field.
    def test_verified_precedent_on_attribute_only_file(self):
        b = self.arrange()
        self.attach(b, self.make())
        row = self.sign("approve", self.send(b))
        fixed = self.execute(parent=b["run"], left=self.source("01,01", header="id,num"))
        self.sign("verify", row, retest=fixed["id"], sha=fixed["sha"])
        other = self.arrange()
        reply = self.op("advise", **other)
        item = reply["prior"][0]
        self.assertFalse(item["field"])
        self.assertEqual(item["commonFields"], 1)

"""Independent expected amounts, provenance, blocking and revision tests for composite source contracts."""

from pathlib import Path
from contextlib import contextmanager
import tempfile
from unittest import TestCase

from . import compose_practice as p, etl_runtime, etl_design


class CompositionTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.proof = Path(self.temp.name) / "evidence.db"
        self.output = Path(self.temp.name) / "out.csv"
        self.book = p.workbook()
        self.sheets = {item["name"]: item["rows"] for item in self.book["sheets"]}
        self.samples = p.samples()
        self.columns = [r[:] for r in p.COLUMNS]
        self.bindings = [
            dict(index=i, sha=str(i), name=item[0], columns={k: k for k in p.COLUMNS[i]})
            for i, item in enumerate(p.SOURCE)
        ]

    def design(self):
        return etl_design.Workbook(self.book, 1, p.DAY).scene(p.ID)

    def execute(self, good=True):
        d = self.design()
        self.assertTrue(d.info["ready"], d.issues)
        for s, b in zip(d.sources, self.bindings, strict=True):
            b["columns"] = {f: f for f in s["fields"]}

        @contextmanager
        def reader(b):
            i = b["index"]
            yield self.columns[i], enumerate(self.samples[i], 2)

        summary = etl_runtime.run(reader, d, self.bindings, self.proof, self.output, lambda *_: None)
        self.assertEqual(summary["issues"] == 0, good, summary["groups"])
        self.summary = summary
        return summary

    def test_separate_currencies_three_units_two_loans_each(self):
        import csv

        s = self.execute()
        with self.output.open(encoding="utf-8-sig") as f:
            data = list(csv.reader(f))
        self.assertEqual(data[0][6:], ["principal", "loan_count"])
        self.assertEqual(
            data[1:],
            [
                ["001", "0001", p.DAY, "CNY", "小企业", "企业", "2002.00", "6"],
                ["001", "0002", p.DAY, "CNY", "零售", "个人", "1705.61", "2"],
                ["001", "0001", p.DAY, "USD", "小企业", "企业", "60.15", "1"],
                ["001", "0003", p.DAY, "CNY", "零售", "个人", "0.00", "0"],
            ],
        )
        self.assertEqual(s["sources"][1]["extraRows"], 1)
        self.assertEqual(s["sources"][3]["selected"], 2)
        self.assertEqual(s["sources"][3]["groups"], 1)
        self.assertEqual(s["sources"][3]["noMatch"], 3)

    def test_cross_source_duplicate_blocks_both(self):
        self.samples[4][0][4] = "K01"
        s = self.execute(False)
        self.assertEqual(s["issues"], 2)
        self.assertEqual(s["groups"][0]["reason"], "跨源流水重复")
        self.assertFalse(self.output.exists())

    def records(self):
        import csv

        with self.output.open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def test_split_across_dimensions_and_signed_amounts(self):
        import sqlite3
        from contextlib import closing
        from . import compose_proof

        for i in range(2):
            self.columns[i].append("deduct")
            _, system, physical, _ = p.SOURCE[i]
            self.sheets["源字段目录"].append([system, physical, "deduct", "扣减本金", "DECIMAL(15,2)"])
            self.sheets["字段组成"].append(
                [p.ID, "F07", p.SOURCE[i][0], "deduct", "单值", "减", "元", "元", "复核扣减"]
            )
            for r in self.samples[i]:
                r.append("1.01" if i == 0 else "100.13")
        self.execute()
        self.assertEqual(self.records()[0]["principal"], "1900.86")
        design = self.design()
        with closing(sqlite3.connect(self.proof)) as conn:
            conn.row_factory = sqlite3.Row
            for bind in self.bindings:
                bind["source"] = {}
            row = conn.execute("SELECT * FROM records WHERE n=1").fetchone()
            c = compose_proof.breakdown(conn, design, {"bindings": self.bindings}, row)[0]
            self.assertEqual([t["subtotal"] for t in c["parts"][-2:]], ["-1.01", "-100.13"])
            self.assertEqual(compose_proof.lines(conn, c["parts"][-1], 25, 0)[0]["keys"], ["001", "0001"])
            self.assertEqual(compose_proof.lines(conn, c["parts"][-2], 25, 0)[0]["line"], 2)
            self.assertGreater(
                compose_proof.workbook(
                    conn,
                    dict(
                        version=1,
                        date=p.DAY,
                        table="T",
                        scene=p.ID,
                        run="job",
                        demo=False,
                        line=2,
                        digest="ok",
                        sha="ok",
                        keyNames=[],
                        key=[],
                        record=1,
                    ),
                    c,
                ).size,
                0,
            )

    def test_missing_group_can_leave_whole_cell_empty_but_only_when_optional(self):
        self.sheets["取数来源"][4][9] = "留空"
        for f in self.sheets["目标字段"][-2:]:
            f[6] = "N"
        self.execute()
        self.assertEqual(
            [(r["principal"], r["loan_count"]) for r in self.records()],
            [("2002.00", "6"), ("", ""), ("", ""), ("", "")],
        )

    def test_missing_group_cannot_leave_required_blank(self):
        self.sheets["取数来源"][4][9] = "留空"
        s = self.execute(False)
        self.assertEqual(s["issues"], 6)
        self.assertEqual(set(g["reason"] for g in s["groups"]), {"必填字段为空"})

    def test_zero_is_a_real_row(self):
        self.samples[3][0][-1] = self.samples[3][1][-1] = "0"
        self.execute()
        self.assertEqual(self.records()[0]["principal"], "743.03")
        self.assertEqual(self.records()[0]["loan_count"], "6")

    def test_precision_is_not_rounded(self):
        self.sheets["源字段目录"][-1][4] = "DECIMAL(30,10)"
        self.samples[4][0][-1] = "0.0250010001"
        self.assertIn("超出目标精度", str(self.execute(False)["groups"]))

    def test_json_evidence_for_older_sqlite_calls(self):
        import sqlite3
        import json
        from . import compose_stage
        from contextlib import closing

        with closing(sqlite3.connect(":memory:")) as db:
            for n in [0, 1, 59, 60, 61, 127, 128, 255, 256]:
                raw = ["00,'a", None, "]", '"', "\n", "😀"] * (n // 6 + 1)
                parts = ["NULL" if v is None else "'" + v.replace("'", "''") + "'" for v in raw[:n]]
                encoded = db.execute("SELECT " + compose_stage.array(parts)).fetchone()[0]
                self.assertEqual(json.loads(encoded), raw[:n])

    def test_preview_sql_matches_projection_for_verified_rows(self):
        import sqlite3
        from . import compose_sql as sql
        from contextlib import closing

        d = self.design().require()
        with closing(sqlite3.connect(":memory:")) as db:
            sql.register(db)
            for i, source in enumerate(d.sources):
                fields = source["fields"]
                columns = ",".join(f'"{f}" TEXT' for f in fields)
                db.execute(f'CREATE TABLE "{source["table"]}" ("__rp_line" INTEGER PRIMARY KEY, {columns})')
                indices = [self.columns[i].index(k) for k in fields]
                params = ",".join(["?"] * (len(indices) + 1))
                db.executemany(
                    f'INSERT INTO "{source["table"]}" VALUES ({params})',
                    ([j, *[row[k] for k in indices]] for j, row in enumerate(self.samples[i], 2)),
                )
            db.executescript(d.sql)
            actual = db.execute(
                'SELECT principal,loan_count FROM "RPT_CUSTOMER_LOAN" ORDER BY rowid'
            ).fetchall()
        self.execute()
        self.assertEqual(actual, [(r["principal"], r["loan_count"]) for r in self.records()])

    def test_many_decimal_places_do_not_lose_integer_precision(self):
        self.sheets["目标字段"][7][4] = "DECIMAL(38,2)"
        self.samples[2][0][-1] = "199999999999999999999999999999999999"
        self.execute()
        self.assertEqual(self.records()[0]["principal"], "2000000000000000000000000000001900.98")

    def test_input_preflight_before_any_joins(self):
        from copy import deepcopy

        base = deepcopy((self.samples, self.book, self.bindings))
        for reason, change in [
            ("流水唯一键重复", lambda a, lanes, b: a[2].append(a[2][0])),
            ("流水唯一键缺失", lambda a, lanes, b: a[2][0].__setitem__(4, "　")),
            ("关联键重复", lambda a, lanes, b: a[1].append(a[1][0])),
            ("来源未命中", lambda a, lanes, b: a[1].pop(0)),
            ("来源记录未关联", lambda a, lanes, b: a[2][0].__setitem__(1, "0005")),
            ("主表汇总粒度重复", lambda a, lanes, b: a[0].append(a[0][0])),
            ("主表关联键缺失", lambda a, lanes, b: a[0][0].__setitem__(0, "")),
            ("关联键缺失", lambda a, lanes, b: a[3][0].__setitem__(3, " ")),
            ("超过源字段精度", lambda a, lanes, b: a[3][0].__setitem__(-1, "1.234")),
            ("整型组成金额含小数", lambda a, lanes, b: a[2][0].__setitem__(-1, "1.3")),
            ("组成金额缺失", lambda a, lanes, b: a[3][0].__setitem__(-1, "")),
            ("组成金额缺失", lambda a, lanes, b: a[4][0].__setitem__(-1, "1e99")),
            ("同一快照", lambda a, lanes, b: b[2].update(sha=b[3]["sha"])),
            ("来源未命中", lambda a, lanes, b: lanes[4].__setitem__(9, "拒绝")),
        ]:
            with self.subTest(reason=reason):
                self.samples, self.book, self.bindings = deepcopy(base)
                self.proof.unlink(missing_ok=True)
                change(self.samples, self.book["sheets"][8]["rows"], self.bindings)
                s = self.execute(False)
                self.assertIn(reason, str(s["groups"]))
                self.assertEqual(s["rows"], 0)
                self.assertFalse(self.output.exists())

    def test_bad_declarations_may_not_fall_back_to_ordinary_projection(self):
        from copy import deepcopy
        from .etl_design import interview_question

        original = deepcopy(self.book)
        for slug, row, col, value in [
            (8, 3, 1, "BASE"),
            (8, 4, 2, "信贷系统"),
            (8, 3, 7, ""),
            (8, 2, 4, "主表"),
            (8, 2, 9, "按零"),
            (8, 5, 11, "未成组"),
            (8, 3, 8, "x = 42; COMMIT"),
            (8, 3, 12, ""),
            (8, 3, 1, "sqlite_source"),
            (8, 3, 7, "loan_no,as_of"),
            (8, 3, 6, "unit,unit,as_of,currency"),
            (9, 1, 7, "笔"),
            (9, 1, 4, "单值"),
            (9, 2, 3, "loan_no"),
            (9, 1, 8, ""),
            (9, 1, 3, "not_registered"),
            (9, 1, 5, "平均"),
            (9, 1, 1, "F03"),
            (9, 1, 2, "unknown"),
            (9, 1, 3, "loan_no"),
            (3, 7, 5, "直取"),
            (3, 7, 4, "principal"),
            (3, 7, 7, "codes"),
            (3, 1, 8, "CLIENT"),
            (3, 1, 5, "去空格"),
            (3, 2, 2, ""),
            (3, 2, 4, "__rp_line"),
            (3, 6, 2, "网贷系统"),
            (4, 1, 4, ""),
        ]:
            with self.subTest(change=(slug, row, col, value)):
                self.book = deepcopy(original)
                self.book["sheets"][slug]["rows"][row][col] = value
                d = self.design()
                self.assertFalse(d.info["ready"], d.info)
                self.assertEqual(d.sql, "")
        self.book = deepcopy(original)
        self.book["sheets"][6]["rows"].append(
            [interview_question(p.ID, "F07"), "RPT", "本金", "核对单位", "贷款岗", "待访谈", ""]
        )
        self.assertIn("业务口径尚未确认", str(self.design().issues))
        self.book = deepcopy(original)
        self.book["sheets"][8]["rows"][3][0] = "unknown"
        with self.assertRaisesRegex(ValueError, "场景ID"):
            self.design()
        self.book = deepcopy(original)
        self.book["sheets"][8]["rows"][3][5:7] = ["org_id,client_id,ccy", "unit,customer_id,currency"]
        self.assertIn("覆盖全部目标主键", str(self.design().issues))

    def test_repeated_component_and_conflicting_declared_units(self):
        terms = self.sheets["字段组成"]
        terms.append(terms[1][:])
        self.assertIn("重复计入", str(self.design().issues))
        terms[-1][6] = "万元"
        self.assertIn("单位发生冲突", str(self.design().issues))
        terms.pop()
        terms[1][7] = "千元"
        self.assertIn("一种目标单位", str(self.design().issues))

    def test_design_sheet_matrix_and_type_round_trip(self):
        import base64
        from . import mapping_excel, mapping_matrix, blueprint

        x = mapping_excel.write_workbook(self.book["sheets"])
        raw = blueprint.convert(mapping_excel.read_workbook("合成.xlsx", base64.b64encode(x).decode()))
        self.book = dict(name=self.book["name"], sheets=raw["sheets"])
        body = dict(book=self.book, table="C01", date=p.DAY)
        matrix = mapping_matrix.handle("matrix", body)
        data = matrix["fields"][6]["cells"][0]
        self.assertEqual(data["flags"], [])
        self.assertEqual([p["unit"] for p in data["parts"]], ["分", "元", "万元"])
        self.assertEqual(len(matrix["branches"][0]["sources"]), 5)
        self.assertEqual(len(matrix["systems"]), 5)
        sheet = mapping_matrix.handle("matrixSheet", body)
        out = mapping_excel.read_workbook("矩阵.xlsx", sheet["encoded"])
        self.assertIn("unpaid_wan", str(out["sheets"]))
        self.execute()

    # Offline deployment is validated from the actual exported archive.
    def test_independent_etl_archive(self):
        import json
        import subprocess
        import sys
        import zipfile
        from . import etl_download

        base = Path(self.temp.name)
        doc = etl_download.package(etl_design.Workbook(self.book, 1, p.DAY))
        with doc.stream, zipfile.ZipFile(doc.stream) as z:
            self.assertIn("张彦龙", z.read("NOTICE").decode())
            self.assertIn(b"GNU AFFERO GENERAL PUBLIC LICENSE", z.read("LICENSE"))
            self.assertEqual(len(json.loads(z.read("scenes/001/contract.json"))["terms"]), 6)
            for n in z.namelist():
                if n.endswith(".json"):
                    self.assertNotIn("A03 未偿本金", z.read(n).decode())
                    self.assertNotIn("访谈稿 A01", z.read(n).decode())
            z.extractall(base)
        for i, b in enumerate(p.inputs(), 1):
            (base / f"source_{i}.csv").write_bytes(b)
        for issue in (False, True):
            if issue:
                (base / "source_5.csv").write_bytes(p.conflicting())
            dest = base / str(issue)
            r = subprocess.run(
                [sys.executable, "run.py", "--scene", "001", "--source-dir", str(base), "--out", str(dest)],
                cwd=base,
                capture_output=True,
                timeout=15,
            )
            self.assertEqual(r.returncode, 2 if issue else 0, r.stderr.decode())
            receipt = json.loads((dest / "receipt.json").read_text())
            self.assertEqual(receipt["summary"]["issues"], 2 if issue else 0)
            self.assertEqual((dest / "output.csv").is_file(), not issue)
            if not issue:
                self.execute()
                self.assertEqual((dest / "output.csv").read_bytes(), self.output.read_bytes())


# Records through the real sandbox, including evidence material permissions and SHA recheck.
class CompositeEvidenceTests(TestCase):
    def setUp(self):
        import io
        from . import mapping_store, materials, workbench, extracts

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.s = workbench.Workbench(Path(self.tmp.name))
        self.addCleanup(self.s.workers.shutdown)
        self.project = self.s.new_project("验算")["id"]
        self.q = self.s.new_project("另一个独立项目")["id"]
        mapping_store.save(self.s, self.project, p.workbook(), 0, "组合演练")
        data = dict(actor="实施", project=self.project, scene=p.ID, version=1, date=p.DAY, confirmed=True)
        scope = extracts.handle(self.s, data | dict(op="review"))
        self.assertEqual(scope["ready"], 1, scope)
        binds = []
        self.docs = []
        for src, b in zip(p.SOURCE, p.inputs(), strict=True):
            doc = materials.store(self.s, self.project, src[0] + ".csv", len(b), io.BytesIO(b))
            binds.append(dict(key=src[0].casefold(), source=dict(id=doc["id"])))
            self.docs.append(doc)
        self.id = extracts.submit(
            self.s,
            self.project,
            data | dict(bindings=binds, digest=scope["digest"]),
            inline=lambda db, k: None,
        )["id"]
        self.detail = self.op("detail")
        self.assertEqual(self.detail["state"], "ready", self.detail["step"])

    def op(self, op, **rest):
        from . import extracts

        return extracts.handle(self.s, dict(op=op, id=self.id, project=self.project, record=1) | rest)

    def test_direct_evidence_bill_numbers_and_source_lines(self):
        data = self.op("composeProof")
        self.assertEqual(data["cell"]["value"], "2002.00")
        self.assertEqual([a["subtotal"] for a in data["cell"]["parts"]], ["303.03", "1258.97", "440"])
        self.assertEqual(
            data["rows"][1], dict(line=3, keys=["001", "K02", p.DAY, "CNY"], raw="20202", amount="202.02")
        )
        self.assertTrue(data["demo"])
        self.assertEqual(
            self.op("composeProof", record=2, part=1)["cell"]["parts"][1]["status"], "无明细按零"
        )
        self.assertEqual(self.op("composeProof", target="loan_count", part=2)["rows"][1]["amount"], "1")
        doc = self.detail["output"]
        trace = self.op("outputTrace", material=doc["id"], line=2)
        self.assertEqual(trace["combined"], ["principal", "loan_count"])
        self.assertTrue(trace["sources"][2]["grouped"])
        self.assertEqual(trace["sources"][2]["columns"], [])

    def test_excel_and_empty_groups(self):
        import zipfile
        from xml.etree.ElementTree import fromstring

        download = self.op("composeFile", target="principal")
        with download.stream, zipfile.ZipFile(download.stream) as z:
            self.assertEqual(z.testzip(), None)
            xml = fromstring(z.read("xl/worksheets/sheet3.xml"))
            self.assertEqual(len(xml.findall(".//{*}row")), 7)
            self.assertIn("K06", list(xml.itertext()))
            self.assertNotIn("OLD", list(xml.itertext()))
        data = self.op("composeProof", record=4)
        self.assertEqual(data["cell"]["value"], "0.00")
        self.assertEqual(len(data["rows"]), 0)
        self.assertEqual(data["cell"]["parts"][0]["anchor"], None)

    def test_project_boundary_input_and_tamper(self):
        from . import materials

        for args in [
            dict(project=self.q),
            dict(record=0),
            dict(record=5),
            dict(record=True),
            dict(target="org_id"),
            dict(part=8),
            dict(page=5),
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.op("composeProof", **args)
        with self.s.db() as db:
            doc = materials.get(db, self.project, self.docs[3]["id"])
        path = materials.verify(self.s, self.project, doc)
        raw = path.read_bytes()
        path.write_bytes(raw.replace(b"K03", b"X03"))
        with self.assertRaisesRegex(ValueError, "材料缺失或校验"):
            self.op("composeProof")
        path.write_bytes(raw)
        evidence = self.s.root / self.project / "extracts" / (self.id + ".sqlite3")
        evidence.write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.op("composeFile")

    # Work within the actual saved orders and group dispatcher.
    def test_multiscene_subset_independent_currency_merge_and_proof(self):
        from . import mapping_store, extracts
        from .test_job_wait import await_job

        book = p.workbook()
        sheets = {s["name"]: s["rows"] for s in book["sheets"]}
        for name in ("取数场景", "取数来源", "字段组成", "字段映射"):
            original = sheets[name][1:]
            sheets[name].extend([["USD", *v[1:]] for v in original])
        for line, scene in enumerate(sheets["取数场景"][1:]):
            currency = "USD" if line else "CNY"
            scene[2] = currency + " 汇总"
            scene[3] += f" AND ccy = '{currency}'"
            for source in sheets["取数来源"][1:]:
                if source[0] == scene[0] and source[4] == "明细":
                    source[8] += f" AND currency = '{currency}'"
        mapping_store.save(self.s, self.project, book, 1, "按币种确认范围")

        def op(operation, **kw):
            return extracts.handle(
                self.s,
                dict(op=operation, project=self.project, date=p.DAY, version=2, actor="实施", confirmed=True)
                | kw,
            )

        args = dict(digest=op("review")["digest"], scenes=[p.ID, "USD"])
        plan = op("groupPlan", **args)
        self.assertEqual(len(plan["sources"]), 5)
        self.assertEqual(len(set(s["key"] for s in plan["sources"] if s["table"] == "LOAN")), 3)
        docs = {s[1]: d for s, d in zip(p.SOURCE, self.docs, strict=True)}
        args.update(
            scope=plan["scope"],
            bindings=[
                dict(
                    key=s["key"], source={"id": docs[s["system"]]["id"]}, columns={f: f for f in s["fields"]}
                )
                for s in plan["sources"]
            ],
        )
        check = op("groupCheck", **args)
        g = op("groupStart", **args, token=check["token"], note="合成借据分别按人民币和美元取数")
        results = [await_job(lambda: op("detail", id=key), extracts.ACTIVE) for key in g["keys"]]
        for r in results:
            self.assertEqual(r["state"], "ready", r["step"])
        self.assertEqual([r["rows"] for r in results], [3, 1])
        self.assertEqual([v["stage"] for v in results[1]["summary"]["sources"]], ["reuse"] * 5)
        amount = self.op("composeProof", id=g["keys"][1])
        self.assertEqual(amount["cell"]["value"], "60.15")
        self.assertEqual(amount["rows"][0]["line"], 5)
        merge = dict(group=g["id"], target=results[0]["target"])
        trial = op("mergePlan", **merge)
        m = op("mergeBuild", **merge, token=trial["token"])
        result = await_job(lambda: op("mergeRecord", id=m["id"]), extracts.ACTIVE)
        self.assertEqual(result["state"], "ready", result["step"])
        self.assertEqual(result["summary"]["missing"], 1)
        params = dict(id=m["id"], token=result["sha"], note="仅核对报送日，本次排除其他日期")
        with self.assertRaisesRegex(ValueError, "未取"):
            op("mergeUse", **params)
        out = op("mergeUse", **params, acceptExceptions=True)
        proof = op("outputTrace", material=out["output"]["id"], line=5)
        self.assertEqual(proof["scene"], "USD")
        self.assertEqual(proof["seq"], 1)
        self.assertEqual(proof["fields"][5]["sourceTable"], "PROFILE")
        self.assertEqual(proof["combined"], ["principal", "loan_count"])
        self.assertEqual(self.op("composeProof", id=proof["id"], record=proof["seq"]), amount)

    def test_field_dictionary_drift_alert_and_recheck(self):
        import io
        from . import customer, extracts, materials, test_customer, meta_lineage

        def op(operation, **kw):
            return customer.handle(
                self.s, dict(op=operation, project=self.project, confirmed=True, actor="取数人") | kw
            )

        def upload(typ):
            raw = p.csv_bytes(
                [["table", "field", "type", "name", "nullable", "pk"]]
                + [
                    ["LOAN", f, typ if j == 5 else p.TYPES[4][j], p.LABELS[4][j], "N", "Y" if j == 4 else "N"]
                    for j, f in enumerate(p.COLUMNS[4])
                ]
            )
            s = materials.store(self.s, self.project, "演练字典.csv", len(raw), io.BytesIO(raw))
            cfg = dict(
                system="网贷系统", source=dict(id=s["id"]), columns=test_customer.BIND, acceptRemoved=True
            )
            check = op("preview", **cfg)
            return op("save", **cfg, token=check["token"], parent=check["parent"])["id"]

        args = dict(actor="复算", project=self.project, version=1, date=p.DAY, scene=p.ID, confirmed=True)
        a = upload(p.TYPES[4][-1])
        impact = op("impact", book=1, id=a)
        self.assertTrue(
            {"组合计数", "流水唯一键", "来源关联键", "过滤条件", "组合取值"}
            <= {r["role"] for r in impact["items"]}
        )
        self.assertTrue(all(r["system"] == "网贷系统" for r in impact["items"]))
        design = etl_design.Workbook(p.workbook(), 1, p.DAY)
        self.assertEqual(
            {r["sheet"] for r in meta_lineage.references(design, "统一授信")},
            {"字段映射", "取数场景", "取数来源"},
        )
        old = extracts.handle(self.s, args | dict(op="plan"))
        self.assertEqual(old["metadata"][0]["id"], a)
        b = upload("DECIMAL(8,2)")
        current = extracts.handle(self.s, args | dict(op="plan"))
        self.assertEqual(current["metadata"][0]["id"], b)
        self.assertNotEqual(current["metaTag"], old["metaTag"])
        self.assertTrue(
            any(
                v["sheet"] == "字段组成" and v["rowNo"] == 6 and "字典" in v["message"]
                for v in current["issues"]
            )
        )
        with self.assertRaisesRegex(ValueError, "字典已更新"):
            extracts.handle(
                self.s,
                args
                | dict(
                    op="submit",
                    digest=self.detail["config"]["digest"],
                    metaTag=old["metaTag"],
                    bindings=self.detail["config"]["bindings"],
                ),
            )
        self.assertEqual(self.op("composeProof")["cell"]["value"], "2002.00")

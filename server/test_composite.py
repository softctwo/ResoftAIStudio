"""Multi-column left joins are whole tuples, from interview cells through source replay."""

import csv
import tempfile
import unittest
from pathlib import Path

from . import (
    etl_design,
    etl_offline,
    etl_runtime,
    interview_form,
    mapping_engine,
    meta_lineage,
    test_extracts,
)
from .test_mapping_engine import field


def composite():
    raw = test_extracts.example()
    main = raw["sheets"][1]["rows"]
    next(row for row in main if row[1] == "T01-F05")[5] = "Y"
    items = raw["sheets"][3]["rows"]
    contact = next(row for row in items if row[5] == "优先级")
    contact[10:12] = ["ORG_ID， CUST_ID", "SITE、 PERSON"]
    # Put the direct reference before the join declaration to exercise order independence.
    addr = next(row for row in items if row[0] == "S01" and row[4] == "ADDRESS")
    addr[2:5] = ["关系", "T_ADDR", "REG_ADDR"]
    items.insert(1, items.pop(items.index(addr)))
    sources = raw["sheets"][4]["rows"]
    for row in sources:
        if row[1] == "T_ADDR":
            row[0] = "关系"
    for c in ("REG_ADDR", "SITE", "PERSON"):
        sources.append(["关系", "T_ADDR", c, c, "VARCHAR(64)"])
    return raw


class CompositeTests(unittest.TestCase):
    def test_join_and_independent_projection(self):
        rows = [
            field("other", "addr", sourceTable="ods.dim", rowNo=4),
            field(key="Y", relatedTable="ods.dim", joinKey="机构, cust_ID", relatedKey="BRANCH、ID"),
            field("phone", "mobile", "优先级", rowNo=6, relatedTable="ods.dim", relatedField="backup"),
        ]
        check = mapping_engine.inspect_rows(rows)
        self.assertFalse(check["summary"]["errorCount"], check)
        self.assertIn('s."机构" = j1."branch" AND s."cust_id" = j1."id"', check["sql"])
        self.assertEqual(mapping_engine.run(rows, 30)["issues"], 0)
        self.assertEqual(mapping_engine.join_label(["a,b", "c,d"]), "a = c AND b = d")

    def test_invalid_keys_never_produce_executable_sql(self):
        for left, right in [
            ("a,,b", "x,y,z"),
            ("a,A", "x,y"),
            ("a，b", "x,X"),
            ("a,b", "x"),
            ("a.b", "x"),
            ("id", "r.id"),
            ("id", "id'"),
            ("id;--", "a"),
            ("t", ""),
            ("a,b,c,d,e,f,g,h,i", "a,b,c,d,e,f,g,h,i"),
        ]:
            with self.subTest(left=left, right=right):
                result = mapping_engine.inspect_rows(
                    [field(relatedTable="T2", joinKey=left, relatedKey=right)]
                )
                self.assertTrue(result["summary"]["errorCount"])
                self.assertFalse(result["sql"])
        for x in ["a,A", "a.b", "a,,b", "a+(b)"]:
            with self.assertRaises(ValueError):
                interview_form.validate_value("关联表键", x)
        interview_form.validate_value("主表关联键", "机构号，合同号")

    def test_hidden_inputs_and_conflicting_relations_are_errors(self):
        first = field(relatedTable="D", joinKey="a,b", relatedKey="x,y")
        for extra in [dict(relatedField="ignored"), dict(rule="置空"), dict(rule="常量", defaultValue="a")]:
            self.assertFalse(mapping_engine.inspect_rows([first | extra])["sql"])
        second = field("other", relatedTable="d", joinKey="a,b", relatedKey="y,x", rowNo=9)
        self.assertFalse(mapping_engine.inspect_rows([first, second])["sql"])

    def test_lineage_expands_each_key_and_resolves_other_system(self):
        book = etl_design.Workbook(composite(), 1, "2026-11-30")

        def fields(system):
            return {
                (v["table"], v["field"], v["role"])
                for v in meta_lineage.references(book, system)
                if v["scene"] == "S01"
            }

        core, other = fields("核心"), fields("关系")
        self.assertIn(("T_CUST", "CUST_ID", "主表关联键"), core)
        self.assertIn(("T_CUST", "ORG_ID", "主表关联键"), core)
        self.assertNotIn("T_ADDR", {x[0] for x in core})
        self.assertEqual(
            other,
            {
                ("T_ADDR", "REG_ADDR", "取值"),
                ("T_ADDR", "MOBILE", "关联取值"),
                ("T_ADDR", "SITE", "关联表键"),
                ("T_ADDR", "PERSON", "关联表键"),
            },
        )

    def replay(self, main, lookup):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            design = etl_design.Workbook(composite(), 1, "2026-11-30").scene("S01")
            self.assertTrue(design.info["ready"], design.issues)
            self.assertEqual(design.sources[1]["join"], ["org_id,cust_id", "site,person"])
            bindings = []
            for i, s in enumerate(design.sources):
                columns = s["fields"]
                file = root / f"s{i}.csv"
                with file.open("w", encoding="utf-8", newline="") as out:
                    writer = csv.DictWriter(out, fieldnames=columns)
                    writer.writeheader()
                    if i:
                        for branch, code, phone in lookup:
                            writer.writerow(
                                dict(site=branch, person=code, MOBILE=phone, REG_ADDR=" " + phone + " ")
                            )
                    else:
                        for branch, code, phone in main:
                            writer.writerow(
                                {c: "01" for c in columns}
                                | dict(
                                    ORG_ID=branch,
                                    CUST_ID=code,
                                    PHONE=phone,
                                    ID_TYPE="A",
                                    OPEN_DATE="20251130",
                                    CAP_FEN="123",
                                    CCY="cny",
                                )
                            )
                bindings.append(dict(name=file.name, path=file, columns={c: c for c in columns}))
            output = root / "out.csv"
            value = etl_runtime.run(
                etl_offline.read, design, bindings, root / "proof", output, lambda *_: None
            )
            if not output.exists():
                return value, []
            with output.open(encoding="utf-8-sig", newline="") as stream:
                return value, list(csv.DictReader(stream))

    def test_exact_groups_no_concatenation_no_numeric_coercion(self):
        keys = [("01", "1"), ("1", "1"), ("a|b", "c"), ("a", "b|c"), ("a ", "c")]
        main = [(*key, "first" if n == 2 else "") for n, key in enumerate(keys)] + [("A", "missing", "")]
        result, rows = self.replay(main, [(*key, f"0{n}") for n, key in reversed(list(enumerate(keys)))])
        self.assertEqual(result["issues"], 0, result)
        self.assertEqual([r["phone"] for r in rows], ["00", "01", "first", "03", "04", ""])
        self.assertEqual([r["reg_address"] for r in rows], ["00", "01", "02", "03", "04", ""])
        info = result["sources"][1]
        self.assertEqual((info["matched"], info["missingKey"], info["noMatch"]), (5, 0, 1))
        self.assertEqual(info["examples"], [dict(line=7, record=6, missing=False)])

    def test_key_gaps_separate_from_unmatched(self):
        result, rows = self.replay([("", "01", ""), ("A", "02", ""), ("A", "03", "")], [("A", "03", "ok")])
        self.assertEqual(len(rows), 3)
        info = result["sources"][1]
        self.assertEqual((info["matched"], info["missingKey"], info["noMatch"]), (1, 1, 1))
        self.assertTrue(info["examples"][0]["missing"])
        self.assertFalse(info["examples"][1]["missing"])
        self.assertGreater(result["issues"], 0)

    def test_duplicate_tuple_or_incomplete_reference_blocks_all(self):
        result, rows = self.replay(
            [("A", "1", "")],
            [("A", "1", "x"), ("A", "1", "y"), ("B", "1", "y"), ("B", "　", "x"), ("", "2", "z")],
        )
        self.assertEqual(rows, [])
        self.assertEqual(
            {(g["reason"], g["count"], g["field"]) for g in result["groups"]},
            {("关联键缺失", 2, "site,person"), ("关联键重复", 2, "site,person")},
        )


# Replay via the public project-scoped verbs as well as the standalone engine.
class GapTests(unittest.TestCase):
    setUp = test_extracts.ExtractTests.setUp
    op = test_extracts.ExtractTests.op
    upload = test_extracts.ExtractTests.upload
    start = test_extracts.ExtractTests.start
    done = test_extracts.ExtractTests.done

    def test_drill_down_and_filter_scope(self):
        from . import mapping_store

        mapping_store.save(self.s, self.p, composite(), 1, "补充组合关联")
        plan = self.op("plan", scene="S01", version=2)
        cols = plan["sources"][0]["fields"]

        def row(org, code):
            slots = dict(
                CUST_ID=code,
                ORG_ID=org,
                ID_TYPE="A",
                PHONE="",
                OPEN_DATE="20261129",
                CAP_FEN="1234",
                CCY="cny",
            )
            return ",".join(slots.get(k, "01") for k in cols)

        main = self.upload(
            ",".join(cols) + "\n" + row("", "01") + "\n" + row("B", "02") + "\n" + row("A", "03")
        )
        other = self.upload("SITE,PERSON,REG_ADDR,MOBILE\nA,03,ok,321\nA,02,wrong,987")
        job = self.start(
            "blocked",
            scene="S01",
            version=2,
            digest=self.op("review", version=2)["digest"],
            bindings=[
                dict(key=key, source=dict(id=material["id"]))
                for key, material in [("t_cust", main), ("t_addr", other)]
            ],
        )

        def query(**args):
            return self.op("records", id=job["id"], **(dict(gapSource=1, gapType="missingKey") | args))

        self.assertEqual(query()["items"][0]["line"], 2)
        self.assertEqual(query(gapType="noMatch")["items"][0]["line"], 3)
        self.assertEqual(query(gapType="noMatch", q="03")["total"], 0)
        self.assertEqual(query(gapType="noMatch", q="02")["total"], 1)
        for bad in [
            dict(issues=True),
            dict(gapSource=True),
            dict(gapSource=0),
            dict(gapSource=2),
            dict(gapType="other"),
        ]:
            with self.assertRaisesRegex(ValueError, "未命中"):
                query(**bad)

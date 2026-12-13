"""Reviewed defaults fill only agreed cases and remain visible at source-line level."""

import unittest
from . import mapping_engine, mapping_store, test_extracts, test_composite
from .test_mapping_engine import field


def with_defaults():
    obj = test_extracts.example()
    fallback = {"branch_no": "UNK", "ccy": "USD", "balance_fen": "4.50", "biz_date": "2026-11-29"}
    for r in obj["sheets"][3]["rows"]:
        if r[0] == "S03" and r[4] in fallback:
            r[6] = fallback[r[4]]
    for r in obj["sheets"][1]["rows"]:
        if r[0] == "T02" and r[2] == "as_of":
            r[5] = "N"
    return obj


class DefaultTests(unittest.TestCase):
    setUp = test_extracts.ExtractTests.setUp
    op = test_extracts.ExtractTests.op
    upload = test_extracts.ExtractTests.upload
    start = test_extracts.ExtractTests.start
    done = test_extracts.ExtractTests.done

    def test_validation_and_synthetic_boundary(self):
        for rule, value, extra in [
            ("直取", "=E1", {}),
            ("置空", "1", {}),
            ("直取", "N/A", dict(key="Y")),
            ("优先级", "0", dict(relatedTable="T2", relatedField="C", joinKey="ID", relatedKey="N")),
            ("分转元", "1.234", dict(sourceType="INTEGER", targetType="NUMBER(18,2)")),
            ("日期转换", "2026-02-29", dict(targetType="DATE")),
            ("字典转换", "AB", dict(codes={"A": "1"}, targetType="CHAR(1)")),
        ]:
            with self.subTest(rule=rule):
                self.assertFalse(
                    mapping_engine.inspect_rows([field(rule=rule, defaultValue=value, **extra)])["sql"]
                )
        for rule in ["直取", "去空格", "转大写", "转小写", "日期转换", "分转元"]:
            date = rule == "日期转换"
            cents = rule == "分转元"
            f = field(
                "amount",
                "v",
                rule,
                "NUMBER(18,2)" if cents else "DATE" if date else "VARCHAR(32)",
                sourceType="INTEGER" if cents else "VARCHAR(10)" if date else "VARCHAR(32)",
                defaultValue="4.50" if cents else "2026-12-12" if date else "Exact",
            )
            job = mapping_engine.run([f], 6)
            self.assertEqual(job["issues"], 0)
            self.assertEqual(job["tables"][-1]["rows"][2][0], f["defaultValue"])

    def test_original_null_vs_malformed_and_real_zero(self):
        mapping_store.save(self.s, self.p, with_defaults(), 1, "同意源值为空使用目标值")
        source = self.upload(
            "acct_no,branch_no,gl_item,ccy,balance_fen,biz_date\n001,,ab,,,\n002,02,cd,cny,000,20261130\n003, ,yz,xxx,xyz,20260230"
        )
        job = self.start(
            "blocked",
            version=2,
            digest=self.op("review", version=2)["digest"],
            bindings=[dict(key="t_ledger", source=dict(id=source["id"]))],
        )

        def query(**options):
            return self.op("records", id=job["id"], **options)

        first, second, third = query()["items"]
        self.assertEqual(first["values"], ["001", "UNK", "AB", "USD", "4.50", "2026-11-29"])
        self.assertEqual(second["values"][-2:], ["0.00", "2026-11-30"])
        self.assertEqual(third["values"][-2:], ["", ""])
        self.assertEqual(third["values"][1], " ")
        self.assertEqual(
            {i["reason"] for i in query(issues=True)["items"]},
            {"分值不是有效的 18 位以内整数", "源日期无效", "必填字段为空"},
        )
        items = job["summary"]["substitutions"]
        self.assertEqual([item["empty"] for item in items], [1] * 4)
        for i in items:
            self.assertEqual(query(appliedIndex=i["index"], appliedKind="empty")["items"], [first])
            self.assertEqual(query(appliedIndex=i["index"], appliedKind="unknown")["total"], 0)
        for value in [-1, True, 0, None]:
            with self.assertRaisesRegex(ValueError, "默认值"):
                query(appliedIndex=value, appliedKind="empty")

    def test_join_gap_is_distinguished_from_null_and_unknown(self):
        obj = test_composite.composite()
        for row in obj["sheets"][3]["rows"]:
            if row[0] == "S01":
                if row[4] == "ID_TYPE":
                    row[6] = "00"
                if row[4] == "REG_ADDR":
                    row[6] = "未登记"
        mapping_store.save(self.s, self.p, obj, 1, "关联缺失和字典默认值")
        cols = self.op("plan", scene="S01", version=2)["sources"][0]["fields"]

        def line(code, typ):
            row = dict(
                ORG_ID="01",
                CUST_ID=code,
                ID_TYPE=typ,
                PHONE="",
                OPEN_DATE="20261130",
                CAP_FEN="10",
                CCY="CNY",
            )
            return ",".join(row.get(c, "01") for c in cols)

        main = self.upload(
            ",".join(cols) + "\n" + line("001", "A") + "\n" + line("002", "U") + "\n" + line("003", "")
        )
        right = self.upload("REG_ADDR,MOBILE,SITE,PERSON\n,555,01,001\nN,123,01,002")
        job = self.start(
            scene="S01",
            version=2,
            digest=self.op("review", version=2)["digest"],
            bindings=[
                dict(key=key, source=dict(id=v["id"])) for key, v in [("t_cust", main), ("t_addr", right)]
            ],
        )
        vals = {
            s["target"]: (s["empty"], s["unknown"], s["unmatched"]) for s in job["summary"]["substitutions"]
        }
        self.assertEqual(vals, dict(reg_address=(1, 0, 1), phone=(2, 0, 0), id_type=(1, 1, 0)))
        rows = self.op("records", id=job["id"], appliedIndex=0, appliedKind="unmatched")
        self.assertEqual([v["line"] for v in rows["items"]], [4])

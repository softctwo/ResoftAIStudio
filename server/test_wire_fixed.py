"""Byte-exact report layouts, control records, raw evidence, damaged files and locked retests."""

from __future__ import annotations
from copy import deepcopy
import unittest
from . import test_wire as wire

BIZ = ("机构号", "借据号", "客户名", "本金分", "币种", "报告日")
WIDTHS = (3, 8, 10, 6, 3, 8)
CHARS = (3, 8, 6, 6, 3, 8)
PADS = ("keep", "right", "right", "left", "keep", "keep")
DAY = "20261130"
LEFT = ["001", "A001", "林风", "10500", "CNY", DAY]
SECOND = ["002", "B002", "叶溪", "400", "CNY", DAY]


def fixed(unit="bytes", encoding="auto", head=True, tail=True):
    widths = WIDTHS if unit == "bytes" else CHARS
    f = dict(
        encoding=encoding,
        unit=unit,
        fields=[dict(name=k, width=w, pad=p) for k, w, p in zip(BIZ, widths, PADS, strict=True)],
    )
    if head:
        f["head"] = dict(prefix="H", start=10, width=6, day=2)
    if tail:
        f["tail"] = dict(prefix="T", start=10, width=6, day=2)
    return f


def pack(values, enc, unit):
    if unit == "chars":
        result = [
            v.rjust(w) if pad == "left" else v.ljust(w) for v, w, pad in zip(values, CHARS, PADS, strict=True)
        ]
        return "".join(result)
    parts = [v.encode(enc) for v in values]
    return b"".join(
        v.rjust(w) if pad == "left" else v.ljust(w) for v, w, pad in zip(parts, WIDTHS, PADS, strict=True)
    )


def sample(enc="gb18030", unit="bytes", rows=None, number=None, end=True, head=True):
    rows = rows or [LEFT, SECOND]
    total = number if number is not None else len(rows)
    first, last = [k + DAY + f"{total:06d}" for k in "HT"]
    records = [pack(row, enc, unit) for row in rows]
    if unit == "chars":
        return "\r\n".join(([first] if head else []) + records + ([last] if end else [])).encode(enc)
    return b"\r\n".join(([first.encode()] if head else []) + records + ([last.encode()] if end else []))


class Fixed(unittest.TestCase):
    setUp = wire.WireTest.setUp
    call = wire.WireTest.call
    upload = wire.WireTest.upload
    source = wire.WireTest.source
    items = wire.WireTest.items
    archive = wire.WireTest.archive
    done = wire.WireTest.done
    confirm = wire.WireTest.confirm
    execute = wire.WireTest.execute
    facts = wire.WireTest.facts

    def input(self, raw=None, settings=None, first=2):
        return dict(
            id=self.upload(raw or sample(), "源快照.dat")["id"],
            method="fixed",
            fixed=settings or fixed(),
            header=first,
        )

    def plan(self):
        rules = [
            wire.column(name, kind)
            for name, kind in zip(BIZ, ["key", "key", "text", "money", "currency", "day"], strict=True)
        ]
        right = "001,A001,林峰,10000,CNY,20261130\n" + ",".join(SECOND)
        return dict(
            left=self.input(),
            right=self.source(right, "历史.csv", ",".join(BIZ)),
            columns=rules,
            name="定长流转",
            date="2026-11-30",
            units=dict(left="分", right="分"),
            scheme="历史报送",
        )

    def test_detail_with_padding_currency_and_evidence(self):
        cfg = self.plan()
        peek = self.call("wireInspect", source=cfg["left"])
        self.assertEqual(peek["headers"], list(BIZ))
        self.assertEqual(peek["sample"][0], dict(line=2, values=LEFT))
        run = self.execute(cfg)
        key = run["id"]
        self.assertEqual((run["total"], run["diff"]), (2, 1))
        self.assertEqual((self.items(run, filter="diff")[0]["delta"]), "5")
        profile = self.call("wireStats", id=key)["fixed"]["left"]
        self.assertEqual([c["line"] for c in profile["controls"]], [1, 4])
        self.assertEqual(profile["padded"], [0, 2, 2, 2, 0, 0])
        self.assertEqual(profile["rows"], 2)
        snap = self.call("wireSlice", id=key, side="left", line=2)
        self.assertEqual(snap["encoding"], "gb18030")
        cell = snap["fields"][2]
        self.assertEqual(
            (cell["start"], cell["end"], cell["value"], cell["raw"]), (12, 21, "林风", "林风      ")
        )
        self.assertEqual(snap["fields"][3]["raw"], " 10500")
        for side, num in (("left", 1), ("left", 4), ("right", 2), ("left", True), ("unknown", 2)):
            with self.assertRaises(ValueError):
                self.call("wireSlice", id=key, side=side, line=num)
        facts = self.facts(run)
        row = facts["items"][0]
        self.assertEqual(row["key"], LEFT[:2])
        self.assertEqual([v["field"] for v in row["changes"]], ["客户名", "本金分"])
        files = self.archive(run, "internal", confirmed=True)
        self.assertIn("去右侧空格", files["底稿/定长布局.csv"].decode())
        self.assertIn("文件尾", files["底稿/定长笔数核实.csv"].decode())
        self.assertIn("林风      ", files["底稿/定长原文定位.csv"].decode())
        self.assertNotIn("叶溪", files["底稿/定长原文定位.csv"].decode())
        self.assertNotIn("底稿/定长原文定位.csv", self.archive(run, "client"))
        correct = self.input(sample(rows=[["001", "A001", "林峰", "10000", "CNY", DAY], SECOND]))
        with self.assertRaisesRegex(ValueError, "复测"):
            self.call("wireCheck", parent=key, left=correct)
        after = self.execute(parent=key, left={"id": correct["id"]})
        self.assertEqual(after["diff"], 0)
        self.assertEqual(run["config"]["left"]["fixed"], after["config"]["left"]["fixed"])

    def test_encoding_offsets_bom_and_characters(self):
        for enc, mode in [
            ("utf-8", "bytes"),
            ("gb18030", "bytes"),
            ("utf-16", "chars"),
            ("gb18030", "chars"),
            ("utf-8", "chars"),
        ]:
            with self.subTest(enc=enc, mode=mode):
                record = LEFT[:2] + ["张𠀀"] + LEFT[3:]
                text = sample(enc, mode, rows=[record])
                if enc == "utf-8":
                    text = b"\xef\xbb\xbf" + text
                spec = self.input(text, fixed(mode))
                peek = self.call("wireInspect", source=spec)
                self.assertEqual(peek["sample"][0]["values"], record)
        doc = self.input(sample("utf-16", "chars"), fixed())
        with self.assertRaisesRegex(ValueError, "UTF-16"):
            self.call("wireInspect", source=doc)
        no_control = self.input(
            sample("utf-8", head=False, end=False), fixed(head=False, tail=False), first=1
        )
        self.assertEqual(self.call("wireInspect", source=no_control)["sample"][0]["values"], LEFT)

    # Validate the complete file even if the first four preview records are clean.
    def test_boundaries_on_bad_headers_footers_and_trailing_data(self):
        cases = [
            (sample(number=3), "声明 3 笔"),
            (sample(end=False), "文件尾"),
            (sample().replace(b"T20261130", b"T20261129"), "报告日"),
            (sample().replace(b"000002", b"-00002", 1), "笔数必须"),
            (sample().replace(b"\r\n", b"\r\n\r\n", 1), "第 2 行"),
            (sample().replace(b" 10500", b"10500"), "实际 37 字节"),
            (sample() + b"\n\n", "定长报文第 4 行"),
        ]
        for raw, msg in cases:
            with self.subTest(msg=msg), self.assertRaisesRegex(ValueError, msg):
                self.call("wireInspect", source=self.input(raw))
        plan = self.plan()
        for raw, msg in [
            (sample(rows=[LEFT] * 9, number=8), "声明 8 笔"),
            (sample(rows=[LEFT] * 6).replace(b"T20261130", b"T20261129"), "报告日"),
            (sample(rows=[LEFT] * 7).replace(b"\r\nT", b" \r\nT"), "第 8 行"),
        ]:
            plan["left"] = self.input(raw)
            self.call("wireCheck", plan=plan)
            failed = self.execute(plan, expected="failed")
            self.assertIn(msg, failed["step"])
            with self.assertRaises(ValueError):
                self.call("wireStats", id=failed["id"])

    def test_width_and_unit_do_not_shift_multibyte_characters(self):
        raw = sample()
        f = fixed()
        f["fields"][1]["width"] += 1
        f["fields"][2]["width"] -= 1
        with self.assertRaisesRegex(ValueError, "第 2 行 借据号.*多字节字符边界"):
            self.call("wireInspect", source=self.input(raw, f))
        for change in [
            dict(unit=0),
            dict(encoding="gb2312"),
            dict(tail="true"),
            dict(fields=[]),
            dict(fields=[{}, {}]),
            dict(head=dict(prefix="H", start=1, width=5)),
            dict(head=dict(prefix="H", start=3, width=9, day=2)),
            dict(tail=dict(prefix="", start=2, width=2)),
            dict(encoding="utf-16"),
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.call("wireInspect", source=self.input(raw, fixed() | change))
        for col in [
            dict(pad="zero"),
            dict(width=8193),
            dict(width=True),
            dict(name="借据号"),
            dict(name=None),
        ]:
            req = fixed()
            req["fields"][0].update(col)
            with self.subTest(col=col), self.assertRaises(ValueError):
                self.call("wireInspect", source=self.input(raw, req))
        with self.assertRaisesRegex(ValueError, "文件头占"):
            self.call("wireInspect", source=self.input(raw, first=1))

    def test_precheck_binds_contract_and_source_digest(self):
        from . import materials

        plan = self.plan()
        check = self.call("wireCheck", plan=plan)
        changed = deepcopy(plan)
        changed["left"]["fixed"]["fields"][1]["pad"] = "keep"
        with self.assertRaisesRegex(ValueError, "预检依据"):
            self.call("wireSubmit", plan=changed, stamp=check["stamp"], confirmed=True)
        res = self.execute(plan)
        with self.s.db() as db:
            path = materials._path(self.s, self.p, materials.get(db, self.p, plan["left"]["id"]))
        path.write_bytes(sample().replace(b"10500", b"10400"))
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.call("wireSlice", id=res["id"], side="left", line=2)

    # Do not mix shipped examples into a field project, even after renaming them.
    def test_exercise_and_repaired_retest(self):
        demo = self.call("wireDemo", fixed=True)
        plan = demo["plan"]
        check = self.call("wireCheck", plan=plan)
        self.assertTrue(check["demo"])
        run = self.execute(plan)
        self.assertEqual((run["total"], run["diff"], run["summary"]["wire"]["diff"]), (6, 2, 3))
        self.assertEqual(sum(i["delta"] == "10" for i in self.items(run)), 1)
        response = self.call("wireDemo", fixed=True, repair=True)
        fixed_run = self.execute(parent=run["id"], left={"id": response["id"]})
        self.assertEqual(fixed_run["diff"], 0)
        from .wire_sample import fixed_sample

        real = self.plan()
        real["left"]["id"] = self.upload(fixed_sample(1), "已改名.dat")["id"]
        with self.assertRaisesRegex(ValueError, "分开处理"):
            self.call("wireCheck", plan=real)

    # The two parties may have different layouts, encoding, row order and widths.
    def test_align_right_offsets_by_business_key(self):
        import csv
        import io
        import json

        plan = self.plan()
        right = [SECOND, ["001", "A001", "林峰", "10000", "CNY", DAY]]
        plan["right"] = self.input(sample("utf-8", "chars", rows=right), fixed("chars"))
        run = self.execute(plan)
        self.assertEqual(run["diff"], 1)
        first = self.call("wireCells", id=run["id"])["items"][0]
        self.assertEqual((first["ll"], first["rl"]), (2, 3))
        doc = self.archive(run, "internal", confirmed=True)["底稿/定长原文定位.csv"]
        rows = list(csv.reader(io.StringIO(doc.decode("utf-8-sig"))))
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[1][:6], ["本次", "2", "客户名", "字节", "12", "21"])
        self.assertEqual(rows[3][:6], ["基准", "3", "客户名", "字符", "12", "17"])
        self.assertEqual(json.loads(rows[3][-2]), "林峰    ")
        self.assertEqual(json.loads(rows[4][-1]), "10000")

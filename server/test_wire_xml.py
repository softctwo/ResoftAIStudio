"""Synthetic project fixtures. Main cases traverse upload, comparison, issue analysis and delivery exports."""

from __future__ import annotations
from copy import deepcopy
import csv
import io
from unittest import TestCase

from . import access, materials, team, test_wire as base, wire_sample


def csv_rows(files, name):
    return list(csv.reader(io.StringIO(files["底稿/" + name + ".csv"].decode("utf-8-sig"))))


def repeated(n=2, header='day="20261130"', count="", item='<r id="K{i}"><num>{i}</num></r>'):
    rows = "".join(item.format(i=i) for i in range(1, n + 1))
    return f"<F {header}>{rows}<N>{count or n}</N></F>"


class Xml(TestCase):
    setUp = base.WireTest.setUp
    call = base.WireTest.call
    upload = base.WireTest.upload
    source = base.WireTest.source
    execute = base.WireTest.execute
    done = base.WireTest.done
    items = base.WireTest.items
    archive = base.WireTest.archive
    facts = base.WireTest.facts
    plan = base.WireTest.plan

    def doc(self, raw, codec="utf-8", **opts):
        data = raw.encode(codec) if isinstance(raw, str) else raw
        return self.upload(data, "逐笔报文.XML", **opts)

    def spec(self, content, codec="utf-8", **opts):
        xml = dict(record="/F/r", count="/F/N", day="/F/@day") | opts
        return dict(id=self.doc(content, codec)["id"], method="xml", xml=xml)

    def compare(self, xml, flat="K1,1\nK2,2", **opts):
        p = self.plan(b=flat)
        p["left"] = self.spec(xml, **opts)
        return p

    def test_compact_file_and_embedded_whitespace_preserve_ordinal_and_actual_position(self):
        value = repeated(item='<r id="K{i}"><num> {i}&amp;<![CDATA[<元>]]> </num></r>')
        plan = self.compare(value)
        info = self.call("wireSchema", id=plan["left"]["id"])
        self.assertEqual(info["groups"], [dict(path="/F/r", columns=2, absent=0, rows=2)])
        run = self.execute(plan)
        batch = run["id"]
        self.assertEqual((run["total"], run["diff"]), (2, 2))
        for seq in (1, 2):
            position = self.call("wireRecord", id=batch, side="left", line=seq)
            self.assertEqual((position["start"], position["end"]), (1, 1))
            name, amount = position["fields"]
            self.assertEqual(amount["value"], f" {seq}&<元> ")
            self.assertEqual(name["value"], f"K{seq}")
            self.assertEqual(position["col"], value.index(f'<r id="K{seq}"') + 1)
            self.assertEqual(amount["col"], value.index(f"<num> {seq}") + 1)
        for side, n in [("right", 1), ("left", True), ("left", 0), ("left", 3), ("else", 1)]:
            with self.assertRaises(ValueError):
                self.call("wireRecord", id=batch, side=side, line=n)
        with self.assertRaisesRegex(ValueError, "定长"):
            self.call("wireSlice", id=batch, side="left", line=1)
        with self.assertRaisesRegex(ValueError, "报文比对"):
            self.call("preview", source=plan["left"])

    def test_nested_labels_exact_direction_ledger_and_customer_export_isolation(self):
        plan = self.call("wireDemo", xml=True)["plan"]
        initial = self.call("wireCheck", plan=plan)
        self.assertTrue(initial["demo"])
        run = self.execute(plan)
        key = run["id"]
        self.assertEqual((run["diff"], run["total"]), (2, 4))
        self.assertEqual(run["summary"]["wire"]["diff"], 4)
        t = self.call("wireStats", id=key)["xml"]["left"]
        self.assertEqual((t["rows"], t["columns"]), (4, 6))
        self.assertEqual(t["controls"]["day"]["value"], "20261130")
        self.assertEqual(t["controls"]["count"]["value"], "4")
        facts = self.facts(run)
        self.assertEqual(sorted(v["key"] for v in facts["items"]), [["101", "J0001"], ["102", "J0001"]])
        changes = [r for item in facts["items"] for r in item["changes"]]
        self.assertIn("n1:借贷/n1:等级", [c["field"] for c in changes])
        self.assertNotIn("n1:客户/n1:等级", [c["field"] for c in changes])
        inside = self.archive(run, "internal", confirmed=True)
        self.assertEqual(len(csv_rows(inside, "XML控制核对")), 3)
        self.assertIn("urn:sample:loan:v1", inside["底稿/XML字段路径.csv"].decode())
        records = csv_rows(inside, "XML原件定位")
        self.assertEqual(len(records), 5)
        changed = next(v for v in records if v[5] == "n1:借贷/n1:等级")
        self.assertEqual(changed[1:5], ["1", "4", "5", "7"])
        self.assertEqual(changed[7:9], ["5", "30"])
        self.assertIn("本次记录序号", csv_rows(inside, "报文字段差异与格式")[0])
        outside = self.archive(run, "client")
        self.assertFalse(any(name.startswith("底稿/") for name in outside))
        self.assertFalse(any("urn:sample:loan:v1".encode() in data for data in outside.values()))
        new = self.call("wireDemo", xml=True, repair=True)
        rerun = self.execute(parent=key, left={"id": new["id"]})
        self.assertEqual(rerun["diff"], 0)
        self.assertEqual(rerun["config"]["left"]["xml"], run["config"]["left"]["xml"])

    def test_alternate_prefix_and_order_resolve_by_namespace_and_element(self):
        row = '<x:r id="K1"><x:num>3</x:num></x:r>'
        old = f'<x:F xmlns:x="urn:credit">{row}</x:F>'
        p = self.compare(old, flat="K1,2", record="/n1:F/n1:r", day="", count="")
        run = self.execute(p)
        self.assertEqual(run["diff"], 1)
        changed = old.replace("x:", "a:").replace("xmlns:x", "xmlns:a").replace(">3<", ">2<")
        for raw in [
            changed.replace("credit", "other"),
            changed.replace("</a:r>", "<added/></a:r>"),
            changed.replace("a:num", "a:balance"),
        ]:
            with self.assertRaisesRegex(ValueError, "XML"):
                self.call("wireCheck", parent=run["id"], left=dict(id=self.doc(raw)["id"]))
        with self.assertRaisesRegex(ValueError, "复测仅可"):
            new = {"id": self.doc(changed, "utf-16")["id"]}
            self.call("wireCheck", parent=run["id"], left=new)
        result = self.execute(parent=run["id"], left=dict(id=self.doc(changed)["id"]))
        self.assertEqual(result["diff"], 0)

    def test_declared_codecs_attributes_and_same_local_names_are_kept_distinct(self):
        raw = '<F xmlns:u="urn:one" xmlns:v="urn:two"><r 编号="012"><u:金额>1</u:金额><v:金额>2</v:金额><空值/></r></F>'
        for codec in ("utf-8", "utf-8-sig", "utf-16", "gbk", "gb18030", "gb2312"):
            doc = self.spec(
                '<?xml version="1.0" encoding="' + codec.replace("-sig", "") + '"?>' + raw,
                codec,
                count="",
                day="",
            )
            peek = self.call("wireInspect", source=doc)
            self.assertEqual(peek["headers"], ["编号", "n1:金额", "n2:金额", "空值"])
            self.assertEqual(peek["sample"][0]["values"], ["012", "1", "2", ""])

    def test_repeated_child_or_missing_path_is_never_selected_as_one_arbitrary_value(self):
        for raw in [
            '<F><r id="K1"><num>1</num><num>2</num></r></F>',
            '<F><r id="K1"><num>1</num></r><r id="K2"/></F>',
            '<F><r id="K1"><num>1</num></r><r><num/></r></F>',
        ]:
            with self.assertRaisesRegex(ValueError, "路径|重复|层级|缺|结构|单值"):
                self.call("wireInspect", source=self.spec(raw, count="", day=""))
        empty = '<F><r id="K1"><num>1</num></r><r id="K2"><num/></r></F>'
        self.assertEqual(
            self.call("wireInspect", source=self.spec(empty, count="", day=""))["sample"][1]["values"],
            ["K2", ""],
        )

    def test_late_count_error_fails_complete_audit_and_does_not_start_retest(self):
        for raw in [repeated(8, count="07"), repeated(8, header='day="20261129"'), repeated(8, count="-2")]:
            p = self.compare(raw)
            r = self.execute(p, expected="failed")
            self.assertIn("本次", r["step"])
            self.assertTrue("声明" in r["step"] or "报告日" in r["step"])
            self.assertFalse(r["links"])
        for config in [dict(count="/F/r/@id"), dict(count="/F/@day"), dict(day="/Elsewhere")]:
            with self.assertRaisesRegex(ValueError, "控制值|同一位置"):
                self.call("wireInspect", source=self.spec(repeated(), **config))

    def test_cross_project_scope_no_structure_in_lists_and_no_read_without_batch_access(self):
        d = self.doc(repeated())
        self.assertNotIn("xmlTree", d)
        self.assertNotIn(d["id"], [r["id"] for r in self.call("materials")["items"]])
        listed = self.call("materials", includeXml=True)["items"]
        self.assertIn(d["id"], [r["id"] for r in listed])
        self.assertNotIn("xmlTree", str(listed))
        item = self.doc(repeated(), project=self.q)
        with self.assertRaisesRegex(ValueError, "当前项目"):
            self.call("wireSchema", id=item["id"])
        reader = team.Principal("reader", "只读", False, {self.p: "reader"})
        for op in ("wireRecord", "wireSchema"):
            with self.assertRaises(team.Denied):
                access.guard(self.s, reader, "/api/batches", dict(op=op, project=self.p))

    def test_undeclared_encoding_ambiguity_is_visible(self):
        doc = self.doc("<f>一</f>".encode("gb18030"))
        self.assertEqual(doc["encoding"], "utf-8")
        self.assertIn("未声明编码", doc["warnings"][0])
        declared = self.doc('<?xml version="1.0" encoding="UTF-8"?><f>一</f>')
        self.assertFalse(declared["warnings"])

    def test_guard_structures_encodings_and_bounds(self):
        for raw in [
            "<root>字<child/></root>",
            "<root><child/>字</root>",
            "<a><b></a>",
            "<!DOCTYPE root><root/>",
            "<?tool data?><root/>",
            "<a>" * 25 + "</a>" * 25,
            "<a>" + "X" * 65537 + "</a>",
            "<" + "a" * 129 + "/>",
            '<?xml version="1.0" encoding="UTF-32"?><a/>',
            '<?xml version="1.0" encoding="ISO-8859-1"?><a/>',
            "<f>中文</f>".encode("gb18030"),
        ]:
            with self.subTest(value=repr(raw)[:64]), self.assertRaises(ValueError):
                self.doc(raw)
        huge = self.spec(repeated(2, item='<r id="K{i}"><num>' + "9" * 2049 + "</num></r>"))
        with self.assertRaisesRegex(ValueError, "2,048"):
            self.call("wireInspect", source=huge)

    def test_unmatched_invalid_two_sides_internal_locations_and_fingerprint(self):
        left = self.spec(repeated())
        right = self.spec(repeated().replace("K1", "K3").replace(">2</num>", ">BAD</num>"))
        plan = self.plan(columns=[base.column("id", "key"), base.column("num", "number")])
        plan.update(left=left, right=right)
        check = self.call("wireCheck", plan=plan)
        alter = deepcopy(plan)
        alter["right"]["xml"]["count"] = ""
        with self.assertRaisesRegex(ValueError, "预检"):
            self.call("wireSubmit", plan=alter, stamp=check["stamp"], confirmed=True)
        run = self.execute(plan)
        inside = self.archive(run, "internal", confirmed=True)
        data = csv_rows(inside, "XML原件定位")
        self.assertEqual(len([r for r in data if r[5] == "未配对"]), 2)
        self.assertIn('"BAD"', [r[-1] for r in data])
        path = materials._path(self.s, self.p, run["docs"]["left"])
        path.write_bytes(wire_sample.xml_sample(1))
        with self.assertRaises(ValueError):
            self.call("wireRecord", id=run["id"], side="left", line=1)

    def test_late_multibyte_locations_with_multiple_index_windows(self):
        raw = repeated(540, item='<r id="K{i}"><num>客户📘{i}</num></r>')
        plan = self.compare(raw)
        run = self.execute(plan)
        for n in [540, 1, 257, 256, 512, 513, 11]:
            data = self.call("wireRecord", id=run["id"], side="left", line=n)
            value = next(v for v in data["fields"] if v["name"] == "num")
            self.assertEqual(value["value"], f"客户📘{n}")
            self.assertEqual(value["col"], raw.index(f"<num>客户📘{n}") + 1)
            self.assertEqual(value["line"], 1)

    def test_file_level_dates_cover_both_directions_without_faking_daily_columns(self):
        plan = self.compare(repeated())
        plan["right"] = self.spec(repeated().replace(">1<", ">0<"))
        result = self.call("wireCheck", plan=plan)
        self.assertTrue(result["hasDay"])
        run = self.execute(plan)
        evidence = next(c for c in run["checks"] if c["label"] == "字段范围")
        self.assertEqual(evidence["status"], "ok")
        self.assertIn("文件级", evidence["note"])
        self.assertEqual(run["config"]["dates"], {"left": "", "right": ""})

    def test_reordered_namespaces_remain_stable_aliases(self):
        one = '<F xmlns:a="urn:z" xmlns:b="urn:a"><r id="01"><a:code>A</a:code><b:code>B</b:code></r></F>'
        two = '<F xmlns:y="urn:a" xmlns:z="urn:z"><r id="01"><y:code>B</y:code><z:code>A</z:code></r></F>'
        a, b = [self.call("wireInspect", source=self.spec(v, count="", day="")) for v in [one, two]]
        self.assertEqual(a["source"]["xml"], b["source"]["xml"])
        self.assertEqual(a["sample"], b["sample"])
        self.assertEqual(a["headers"], ["id", "n1:code", "n2:code"])
        self.assertEqual(a["sample"][0]["values"], ["01", "B", "A"])

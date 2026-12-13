"""Parent fields are opt-in, constrained to their enclosing groups, stable over retests."""

from unittest import TestCase
from unittest.mock import patch
from . import test_wire as base, test_wire_xml as xml, wire_context

CONTEXT = ["/F/Office/@unit", "/F/Office/Name", "/F/Office/Agreement/@contract"]
RECORD = "/F/Office/Agreement/R"
SRC = """<F day="20261130">
  <Office unit="001">
    <Name>一部</Name>
    <Agreement contract="HT001">
      <R id="A"><amt>101</amt></R>
      <R id="B"><amt>50</amt></R>
    </Agreement>
    <Agreement contract="HT002">
      <R id="A"><amt>80</amt></R>
    </Agreement>
  </Office>
  <Office unit="002">
    <Name>二部</Name>
    <Agreement contract="HT001">
      <R id="A"><amt>39</amt></R>
    </Agreement>
  </Office>
  <N>4</N>
</F>"""
BASE = "001,HT001,A,100,一部\n001,HT001,B,50,一部\n001,HT002,A,80,一部\n002,HT001,A,40,二部"
HEADER = "unit,contract,id,amt,Name"


class Context(TestCase):
    setUp = xml.Xml.setUp
    call = xml.Xml.call
    upload = xml.Xml.upload
    doc = xml.Xml.doc
    source = xml.Xml.source
    spec = xml.Xml.spec
    done = xml.Xml.done
    execute = xml.Xml.execute
    archive = xml.Xml.archive
    facts = xml.Xml.facts
    items = xml.Xml.items

    def plan(self, data=SRC):
        flat = base.WireTest.plan(
            self,
            b=BASE,
            header=HEADER,
            columns=[
                base.column(k, kind)
                for k, kind in zip(HEADER.split(","), ["key", "key", "key", "money", "text"], strict=True)
            ],
        )
        flat["left"] = self.spec(data, record=RECORD, inherit=CONTEXT)
        return flat

    def inspect(self, data=SRC, fields=CONTEXT):
        return self.call("wireInspect", source=self.spec(data, record=RECORD, inherit=fields))

    def test_nested_borrowers_repeat_but_composite_business_keys_and_traces_survive(self):
        plan = self.plan()
        schema = self.call("wireSchema", id=plan["left"]["id"], record=RECORD)
        self.assertEqual(schema["options"][CONTEXT[0]]["groups"], 2)
        self.assertEqual(schema["options"][CONTEXT[2]]["groups"], 3)
        self.assertNotIn("/F/Office/Agreement/R/amt", schema["options"])
        sample = self.inspect()
        self.assertEqual(sample["headers"], ["id", "amt", "unit", "Name", "contract"])
        self.assertEqual(
            [row["values"][2:] for row in sample["sample"]],
            [
                ["001", "一部", "HT001"],
                ["001", "一部", "HT001"],
                ["001", "一部", "HT002"],
                ["002", "二部", "HT001"],
            ],
        )
        run = self.execute(plan)
        self.assertEqual((run["total"], run["diff"]), (4, 2))
        self.assertEqual(run["summary"]["wire"]["xml"]["left"]["inherited"], 3)
        proof = self.call("wireRecord", id=run["id"], side="left", line=4)
        origin = {c["name"]: c for c in proof["fields"]}
        self.assertEqual(proof["start"], 15)
        self.assertEqual(origin["unit"]["line"], 12)
        self.assertEqual(origin["Name"]["line"], 13)
        self.assertEqual(origin["contract"]["line"], 14)
        self.assertEqual(origin["unit"]["value"], "002")
        keys = [x["key"] for x in self.facts(run)["items"]]
        self.assertEqual(sorted(keys), [["001", "HT001", "A"], ["002", "HT001", "A"]])
        doc = self.archive(run, "internal", confirmed=True)
        paths = xml.csv_rows(doc, "XML字段路径")
        self.assertEqual(sum("上级" in row[2] for row in paths), 3)
        fixed = self.doc(SRC.replace(">101<", ">100<").replace(">39<", ">40<"))
        result = self.execute(parent=run["id"], left=dict(id=fixed["id"]))
        self.assertEqual(result["diff"], 0)
        self.assertEqual(result["config"]["left"]["xml"]["inherit"], CONTEXT)

    def test_absent_or_late_parent_never_copies_the_previous_office(self):
        later = SRC.replace("    <Name>二部</Name>", "").replace(
            "  </Office>\n  <N>", "    <Name>二部</Name>\n  </Office>\n  <N>"
        )
        for text in [
            SRC.replace(' unit="002"', ""),
            SRC.replace("    <Name>二部</Name>", ""),
            SRC.replace(' contract="HT002"', ""),
            later,
        ]:
            with self.subTest(group=text[-84:]):
                with self.assertRaisesRegex(ValueError, "上级字段"):
                    self.inspect(text)
        first = SRC.replace("<Name>二部</Name>", "<Name/>")
        self.assertEqual(self.inspect(first)["sample"][-1]["values"][3], "")

    def test_missing_after_sample_stops_full_run_and_has_no_issues_to_release(self):
        raw = (
            SRC.replace(
                '<R id="B"><amt>50</amt></R>', '<R id="B"><amt>50</amt></R><R id="C"><amt>7</amt></R>'
            )
            .replace(' unit="002"', "")
            .replace("<N>4</N>", "<N>5</N>")
        )
        raw = raw.replace("  <Office>", "<!--" + "X" * 50000 + "-->\n  <Office>")
        p = self.plan(raw)
        self.assertEqual(len(self.call("wireInspect", source=p["left"])["sample"]), 4)
        result = self.execute(p, expected="failed")
        self.assertIn("上级字段", result["step"])
        self.assertFalse(result["links"])

    def test_user_can_never_treat_repeated_siblings_or_control_fields_as_parents(self):
        dup = SRC.replace("<Name>二部</Name>", "<Name>二部</Name><Name>二分部</Name>")
        with self.assertRaisesRegex(ValueError, "重复"):
            self.inspect(dup)
        for paths in [
            ["/F/N"],
            ["/F/@day"],
            ["/F/Missing"],
            [RECORD + "/@id"],
            [RECORD],
            CONTEXT + CONTEXT,
            17 * [CONTEXT[0]],
            "../Any",
            [False],
            None,
        ]:
            with self.assertRaisesRegex(ValueError, "上级"):
                self.inspect(fields=paths)
        with self.assertRaisesRegex(ValueError, "明细路径"):
            self.call("wireSchema", id=self.doc(SRC)["id"], record="/F/Office/Unknown")

    def test_ancestor_shadowing_and_resource_limit(self):
        text = SRC.replace("unit=", "id=")
        out = self.inspect(text, ["/F/Office/@id"])
        self.assertEqual(out["headers"], ["@id", "amt", "F/Office/@id"])
        with patch.object(wire_context, "MAX_INHERITED_BYTES", 6):
            with self.assertRaisesRegex(ValueError, "展开"):
                self.inspect()
        raw = SRC.replace("一部", "甲" * 2049)
        with self.assertRaisesRegex(ValueError, "2,048"):
            self.inspect(raw)

"""End-to-end proof for bilateral quality reviews across real, immutable comparison and test results."""

from copy import deepcopy
import csv
import hashlib
import io
import json
from unittest import TestCase
from zipfile import ZipFile

from . import (
    team,
    test_quality_wire as fixture,
    test_wire as wire,
    test_quality as qa,
    test_quality_population as scope,
)


def money():
    return qa.config(qa.rule("nonnegative", "num", skipBlank=True))


class Twins(TestCase):
    setUp = fixture.QualityWire.setUp
    call = fixture.QualityWire.call
    source = fixture.QualityWire.source
    prepare = fixture.QualityWire.prepare
    start = fixture.QualityWire.start
    finish = fixture.QualityWire.finish
    pick = fixture.QualityWire.pick
    op = fixture.QualityWire.op
    base = fixture.QualityWire.base
    confirmed = fixture.QualityWire.confirmed
    pin = fixture.QualityWire.pin
    book = fixture.QualityWire.book

    def batch(self, a="01,-1.24", b="01,-1.24"):
        return self.w.execute(
            self.w.plan(a, b, columns=[wire.column("id", "key"), wire.column("num", "money")])
        )

    def pair(self, run, a=None, b=None):
        return dict(
            id=self.start(self.pick(run), a or money())["id"],
            peer=self.start(self.pick(run, "right"), b or a or money())["id"],
        )

    def test_exact_pairing_and_no_cartesian_products(self):
        batch = self.batch(
            "01,-1.24\n02,-2.31\n03,8.22\n04,4.57\n00,\n05,-1.00\n06,-1\n06,0\n,-1",
            "03,-7\n02,-4\n04,3.2\n00,-1\n06,-2\n01,-1.24",
        )
        args = self.pair(batch)
        view = self.call("twinReview", id=args["peer"], peer=args["id"])
        t = view["totals"]
        self.assertEqual(
            (t["leftHits"], t["rightHits"], t["items"], t["matched"], t["consistent"]), (5, 5, 8, 2, 1)
        )
        self.assertEqual(
            (t["same"], t["different"], t["right"], t["blank"], t["absent"], t["ambiguous"]),
            (1, 1, 1, 1, 1, 3),
        )
        self.assertEqual(view["left"]["id"], args["id"])
        self.assertEqual(view["right"]["id"], args["peer"])
        self.assertEqual(self.call("twinReview", **args), view)
        items = view["rows"]["items"]
        for row in items:
            if row["kind"] == "ambiguous":
                self.assertNotEqual(row["ll"] is None, row["rl"] is None)
        filtered = self.call("twinReview", **args, result="same", token=view["token"])
        row = filtered["rows"]["items"][0]
        self.assertEqual((row["ll"], row["rl"], row["values"]), (2, 7, [dict(left="-1.24", right="-1.24")]))
        self.assertEqual(
            self.call("twinReview", **args, q="06", result="changed", part="ambiguous")["rows"]["total"], 2
        )

    def test_xml_same_value_failure_from_one_published_clause_and_original_positions(self):
        text = '<F day="20261130"><r ID="A"><AMT>-1.24</AMT></r><r ID="B"><AMT>9.21</AMT></r><N>2</N></F>'
        p = self.w.plan(
            b="B,9.21\nA,-1.24",
            header="ID,AMT",
            columns=[wire.column("ID", "key"), wire.column("AMT", "money")],
        )
        p["left"] = self.w.spec(text)
        batch = self.w.execute(p)
        self.assertFalse(batch["diff"])
        pin = self.pin(self.book())
        pair = []
        for side in ("left", "right"):
            src = self.pick(batch, side)
            pre = self.call("check", source=src, book=pin)
            pair.append(
                self.finish(
                    self.call("submit", source=src, book=pin, digest=pre["digest"], confirmed=True)["id"]
                )["id"]
            )
        v = self.call("twinReview", id=pair[0], peer=pair[1])
        row = v["rows"]["items"][0]
        self.assertEqual((row["ll"], row["rl"], row["kind"], row["reason"]), (1, 3, "same", "一致"))
        self.assertEqual(v["book"]["clauses"][1]["id"], row["rule"])
        self.assertEqual(v["left"]["wire"]["record"], "/F/r")
        self.assertEqual(v["totals"]["consistent"], 1)
        manual = self.start(self.pick(batch, "right"), self.call("detail", id=pair[0])["config"]["plan"])
        with self.assertRaisesRegex(ValueError, "发文规则版本"):
            self.call("twinReview", id=pair[0], peer=manual["id"])

    def test_compound_trigger_aliases_and_exception_do_not_count_as_pass(self):
        p = self.w.plan(
            a="1,Y,N,\n2,Y,N,\n3,Y,N,\n4,Y,N,\n5,Y,N,\n6,Y,N,",
            header="id,status,waiver,num",
            columns=[
                wire.column(x, "key" if x == "id" else "text", y)
                for x, y in zip(["id", "status", "waiver", "num"], ["key", "state", "flag", "amount"])
            ],
        )
        p["right"] = self.w.source(
            "6,Y,N,abc\n5,Y,N,\n4,Y,,\n3,,N,\n2,Y,Y,\n1,N,N,", "基准.csv", "key,state,flag,amount"
        )
        batch = self.w.execute(p)
        args = self.pair(
            batch,
            qa.config(qa.rule("required_when", "num", "status=Y!waiver=Y")),
            qa.config(qa.rule("required_when", "amount", "state=Y!flag=Y"), keys=["key"]),
        )
        v = self.call("twinReview", **args)
        self.assertEqual([p["right"] for p in v["rules"][0]["inputs"]], ["amount", "state", "flag"])
        self.assertEqual(
            {json.loads(r["k"])[0]: r["kind"] for r in v["rows"]["items"]},
            dict(zip("123456", ["inactive", "exempt", "unknown", "unknown", "same", "left"])),
        )
        self.assertEqual(v["stats"]["right"]["A01"]["skipped"], 4)
        self.assertEqual(v["totals"]["left"], 1)

    def test_perimeters_exclude_other_side_and_reject_differing_scopes(self):
        p = self.w.plan(
            a="1,20261130,-1\n2,20261130,-2",
            b="1,20261130,-1\n2,20261129,-2",
            header="id,closing,num",
            columns=[wire.column("id", "key"), wire.column("closing"), wire.column("num", "money")],
        )
        batch = self.w.execute(p)
        plan = money() | dict(population=scope.sample(field="closing", groups=[]))
        pair = []
        for side in ("left", "right"):
            src = self.pick(batch, side)
            check = self.call("check", source=src, plan=plan)
            pair.append(
                self.finish(
                    self.call(
                        "submit",
                        source=src,
                        plan=plan,
                        digest=check["digest"],
                        confirmed=True,
                        populationProof=check["populationProof"],
                    )["id"]
                )["id"]
            )
        v = self.call("twinReview", id=pair[0], peer=pair[1])
        self.assertEqual((v["totals"]["outside"], v["totals"]["same"]), (1, 1))
        other = self.start(self.pick(batch, "right"), money())
        with self.assertRaisesRegex(ValueError, "范围设置"):
            self.call("twinReview", id=pair[0], peer=other["id"])

    def test_unit_level_and_parameter_changes_keep_only_identical_rules(self):
        p = self.w.plan("1,-4", "1,-400", columns=[wire.column("id", "key"), wire.column("num", "money")])
        p["units"]["right"] = "分"
        batch = self.w.execute(p)
        a = qa.config(
            qa.rule("nonnegative", "num"),
            qa.rule("required", "id", id="B"),
            qa.rule("is", "id", "1", id="C"),
            qa.rule("enum", "id", "3", id="D"),
        )
        b = deepcopy(a)
        b["rules"][2]["arg"] = "2"
        b["rules"][3]["level"] = "提示"
        args = self.pair(batch, a, b)
        self.assertEqual(self.call("twinChoices", id=args["id"])["choices"][0]["matched"], 1)
        v = self.call("twinReview", **args)
        self.assertEqual([r["id"] for r in v["rules"]], ["B"])
        self.assertIn("原单位", v["excluded"][0]["why"])
        self.assertEqual(len(v["excluded"]), 3)
        self.assertEqual(v["rows"]["total"], 0)
        blocked = self.start(self.pick(batch, "right"), money())
        with self.assertRaisesRegex(ValueError, "没有可同口径"):
            self.call("twinReview", id=args["id"], peer=blocked["id"])

    def test_pagination_export_detail_hash_confirm_and_project_access(self):
        src = "\n".join(f"{i:04},-1" for i in range(31))
        args = self.pair(self.batch(src, src))
        v = self.call("twinReview", **args, page=2)
        self.assertEqual(len(v["rows"]["items"]), 6)
        for patch in (
            dict(page=False),
            dict(page=-1),
            dict(rule="other"),
            dict(part="bogus"),
            dict(result="ok"),
            dict(project=self.other),
            dict(token="0"),
            dict(peer=args["id"]),
        ):
            with self.assertRaises(ValueError):
                self.call("twinReview", **(args | patch))
        for params in (dict(token=v["token"]), dict(confirmed=True), dict(confirmed=True, token="stale")):
            with self.assertRaises(ValueError):
                self.call("twinFile", **args, **params)
        params = args | dict(token=v["token"], confirmed=True, q="000")
        with self.assertRaises(team.Denied):
            self.call("twinFile", self.reader, **params)
        with self.call("twinFile", **params).stream as out, ZipFile(out) as z:
            for entry in json.loads(z.read("manifest.json"))["files"]:
                self.assertEqual(entry["sha256"], hashlib.sha256(z.read(entry["name"])).hexdigest())
            metadata = json.loads(z.read("核对依据.json"))
            self.assertEqual((metadata["selected"], metadata["totals"]["items"]), (10, 31))
            rows = list(csv.reader(io.StringIO(z.read("核查明细.csv").decode("utf-8-sig"))))
            self.assertEqual(len(rows), 11)
            self.assertEqual(json.loads(rows[-1][-1])[0]["values"], dict(left="-1", right="-1"))
            with ZipFile(io.BytesIO(z.read("双侧命中核对.xlsx"))) as book:
                self.assertIn("规则覆盖", book.read("xl/workbook.xml").decode())
        with (self.service.root / self.project / "quality" / (args["peer"] + ".sqlite3")).open("ab") as file:
            file.write(b"tamper")
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.call("twinReview", **args)

    def test_currency_mismatch_cannot_be_hidden_by_an_invalid_amount(self):
        p = self.w.plan(
            a="1,?,CNY",
            b="1,?,USD",
            header="id,num,cur",
            columns=[wire.column("id", "key"), wire.column("num", "money"), wire.column("cur", "currency")],
        )
        batch = self.w.execute(p)
        args = self.pair(batch)
        report = self.call("twinReview", **args)
        self.assertEqual(report["totals"]["currency"], 1)
        self.assertEqual(report["rows"]["items"][0]["reason"], "金额无效")
        self.assertFalse(report["totals"].get("same"))

    def test_no_unrelated_or_retested_batch_mix_and_ignore_prior_only_hits(self):
        batch = self.batch()
        other = self.batch()
        args = self.pair(batch)
        another = self.start(self.pick(other, "right"), money())
        flat = self.start(self.source("id,num\n1,-8"), money())
        self.assertEqual(
            [d["id"] for d in self.call("twinChoices", id=args["id"])["choices"]], [args["peer"]]
        )
        for peer in (another["id"], flat["id"]):
            with self.assertRaises(ValueError):
                self.call("twinReview", id=args["id"], peer=peer)
        repaired = self.w.execute(parent=batch["id"], left=self.w.source("01,1.24", header="id,num"))
        retest = self.start(self.pick(repaired), parent=args["id"])
        self.assertEqual(retest["summary"]["changes"], {"本轮未检出": 1})
        old = self.start(self.pick(repaired, "right"), money())
        v = self.call("twinReview", id=retest["id"], peer=old["id"])
        self.assertEqual(v["totals"]["right"], 1)
        self.assertFalse(v["totals"]["leftHits"])
        self.assertFalse(v["rows"]["items"][0]["lh"])

"""Exercise spreadsheet ingestion as actual project issues, with no customer fixtures."""

import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import datetime as dt
import io
import json
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from uuid import UUID

from . import issues, materials, operations, knowledge, mapping_excel, workbench, worklist, issue_source

HEADER = "缺陷ID,摘要,类型,负责人,严重程度,进展,描述,解决情况,创建时间,到期日,模块,根因,版本,阶段\n"
ROW = "001,发放余额不含尾差,产品,赵甲,P1,处理中,总计存在尾差,已定位,2026/1/2 14:20,2026-02-03,汇总,取整过早,1.1,SIT\n"
OTHER = 'D-02,币种取值超长,数据,何乙,P2,新建,"明细表有多行\n脏值",,20260102,,,,,\n'
CLOSED = "D-03,非营业日取值错误,口径,高丙,P3,已关闭,单笔样本,复测正确,,,,,,\n"


class TestLedger(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.s = workbench.Workbench(temp.name)
        self.addCleanup(self.s.workers.shutdown)
        self.p = self.s.new_project("台账甲")["id"]
        self.other = self.s.new_project("台账乙")["id"]

    def op(self, op, **data):
        return issues.handle(self.s, dict(project=self.p, op=op, confirmed=True, actor="测试员") | data)

    def prepare(self, raw=HEADER + ROW, tracker="SIT", **kwargs):
        name = "测试.csv" if isinstance(raw, str) else "问题.xlsx"
        data = raw.encode() if isinstance(raw, str) else raw
        doc = materials.store(self.s, self.p, name, len(data), io.BytesIO(data))
        source = dict(id=doc["id"], sheet="填写示例" if name.endswith(".xlsx") else "")
        auto = self.op("match", source=source)["fields"]
        return (
            dict(tracker=tracker, source=source, bind={f["key"]: f["header"] for f in auto if f["header"]})
            | kwargs
        )

    def add(self, args=None, **extra):
        args = args or self.prepare()
        plan = self.op("preview", **args)
        return self.op("submit", **(args | dict(digest=plan["digest"]) | extra))

    def items(self, **kw):
        return operations.case_list(self.s, dict(project=self.p) | kw)["items"]

    def edit(self, item, **kw):
        return operations.record(self.s, item | dict(project=self.p, actor="同事") | kw)

    def download(self, **kw):
        stream = self.op("export", **kw).stream
        with stream:
            return stream.read()

    def test_sheet_template_and_verified_closure(self):
        with self.op("template").stream as f:
            data = f.read()
        with zipfile.ZipFile(io.BytesIO(data)) as arc:
            self.assertIn(b"dataValidations", arc.read("xl/worksheets/sheet1.xml"))
        args = self.prepare(data)
        self.assertEqual(self.add(args)["added"], 2)
        self.assertEqual(self.items(status="待复核")[0]["owner"], "数据乙")
        with self.assertRaisesRegex(ValueError, "不会重复"):
            self.add(args)

    def test_external_reference_opened_lookup_and_trace(self):
        args = self.prepare(HEADER + OTHER + ROW)
        self.add(args)
        self.assertEqual(
            len(self.items(q="001", overdue=True)),
            int(dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date() > dt.date(2026, 2, 3)),
        )
        ticket = self.items(q="001", owner="赵甲", priority="高", channel="external")[0]
        self.assertEqual(
            ticket["externalRef"],
            dict(tracker="SIT", external="001", area="汇总", line=4, round="SIT", opened="2026-01-02"),
        )
        self.assertEqual(self.items(channel="local"), [])
        self.assertEqual(ticket["id"], self.items(q="取整过早")[0]["id"])
        self.assertEqual(self.items(q="取整过早", project=self.other), [])
        result = worklist.handle(self.s, dict(project=self.p, op="search", q="sit 001"))
        self.assertIn(ticket["id"], [x["id"] for x in result["items"]])
        with self.assertRaisesRegex(ValueError, "原始证据"):
            materials.drop(self.s, self.p, args["source"]["id"])
        with self.assertRaisesRegex(ValueError, "未找到"):
            self.op("history", project=self.other, id=ticket["id"])
        with self.assertRaisesRegex(ValueError, "材料"):
            self.op("preview", project=self.other, **args)

    def test_one_bad_row_blocks_entire_file_and_reports_source_lines(self):
        args = self.prepare(
            HEADER + ROW + ROW + OTHER.replace("20260102", "20260230") + CLOSED.replace("复测正确", "")
        )
        plan = self.op("preview", **args)
        self.assertEqual(plan["stats"], {"新增": 1, "错误": 3})
        self.assertEqual([r["line"] for r in plan["rows"]], [2, 3, 4, 6])
        self.assertIn("重复", plan["rows"][1]["errors"][0])
        with self.assertRaisesRegex(ValueError, "错误行"):
            self.add(args)
        self.assertEqual(self.items(), [])
        self.assertFalse(self.op("index")["imports"])

    def test_alias_override_explicit_and_bound_to_digest(self):
        args = self.prepare(HEADER + ROW.replace("处理中", "Q1挂起"))
        plan = self.op("preview", **args)
        self.assertEqual(plan["stats"], {"错误": 1})
        self.assertTrue(any(c["key"] == "status" and not c["value"] for c in plan["codes"]))
        args["rules"] = [dict(key="status", raw="Q1挂起", value="待处理")]
        planned = self.op("preview", **args)
        args["rules"][0]["value"] = "待复测"
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.op("submit", **args, digest=planned["digest"])
        self.add(args)
        self.assertEqual(self.items()[0]["status"], "待复测")
        self.assertTrue(any(c["custom"] for c in self.op("index")["imports"][0]["spec"]["codes"]))
        with self.assertRaisesRegex(ValueError, "标准选项"):
            issue_source.mappings([dict(key="status", raw="待复测", value="已关闭")])

    def test_three_way_merge_partial_and_source_snapshots(self):
        self.add(self.prepare(HEADER + ROW + OTHER))
        ticket = self.items(q="001")[0]
        self.edit(ticket, owner="周甲")
        v2 = self.prepare(HEADER + ROW.replace("处理中", "已修复").replace("已定位", ""))
        self.assertEqual(self.add(v2)["updated"], 1)
        merged = self.items(q="001")[0]
        self.assertEqual(
            [merged[k] for k in ("owner", "note", "status", "version")], ["周甲", "已定位", "待复测", 3]
        )
        self.assertEqual(len(self.items()), 2)
        snap = self.op("history", id=ticket["id"])["snapshots"]
        self.assertEqual([r["version"] for r in snap], [3, 1])
        self.assertEqual(snap[0]["values"]["note"], "已定位")
        self.assertNotIn("note", snap[0]["supplied"])
        self.assertEqual(len(snap[0]["sha"]), 64)
        self.assertIn("历史版本", self.op("preview", **self.prepare())["rows"][0]["risks"][0])

    def test_external_reference_ignores_uuid_and_history_time_fragments(self):
        request = self.prepare(HEADER + ROW + OTHER)
        fixed = [UUID(x * 32) for x in "ab"] + [UUID("001" + "c" * 29)]
        with (
            patch("server.issues.uuid4", side_effect=fixed),
            patch("server.issues.time.time", return_value=1797001023),
        ):
            self.add(request)
        self.assertEqual([x["externalRef"]["external"] for x in self.items(q="001")], ["001"])
        self.assertEqual(self.items(q="001ccccc")[0]["owner"], "何乙")
        self.assertEqual(self.items(q=fixed[-1].hex)[0]["owner"], "何乙")
        self.assertEqual(self.items(q="owner"), [])
        found = worklist.handle(self.s, dict(op="search", project=self.p, q="001"))
        self.assertEqual([x["id"] for x in found["items"] if x["kind"] == "case"], [fixed[1].hex])
        raw = self.download(filters=dict(q="001"), expected=1)
        book = mapping_excel.read_workbook("ledger.xlsx", base64.b64encode(raw).decode())
        rows = next(s["rows"] for s in book["sheets"] if s["name"] == "问题台账")
        self.assertEqual([r[14] for r in rows[1:]], ["001"])

    def test_skip_and_explicit_confirmation_keep_original_evidence(self):
        self.add()
        self.edit(self.items()[0], owner="周甲")
        changed = ROW.replace("赵甲", "张甲").replace("总计存在尾差", "更正证据").replace("处理中", "已关闭")
        v2 = self.prepare(HEADER + changed + OTHER, tracker="sit")
        self.assertEqual(len(self.op("preview", **v2)["rows"][0]["risks"]), 4)
        self.assertEqual(self.add(v2)["skipped"], 1)
        self.assertEqual(self.items(q="001")[0]["owner"], "周甲")
        self.assertEqual(self.add(v2, accept=[2])["accepted"], 1)
        item = self.items(q="001")[0]
        self.assertEqual(
            (item["owner"], item["evidence"], item["status"]), ("张甲", "总计存在尾差", "待复核")
        )
        self.assertEqual(self.op("history", id=item["id"])["snapshots"][0]["values"]["evidence"], "更正证据")
        self.assertEqual(self.add(self.prepare(tracker="UAT"))["added"], 1)

    def test_concurrent_edit_after_preview_rejects_in_full(self):
        self.add()
        args = self.prepare(HEADER + ROW + OTHER)
        digest = self.op("preview", **args)["digest"]
        self.edit(self.items()[0], owner="新处理人")
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.op("submit", **args, digest=digest)
        self.assertEqual(len(self.items()), 1)

    def test_racing_uploads_cannot_duplicate(self):
        args = self.prepare()
        digest = self.op("preview", **args)["digest"]

        def attempt(_):
            try:
                self.op("submit", **args, digest=digest)
                return True
            except ValueError:
                return False

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(attempt, [1, 2])), 1)
        self.assertEqual(len(self.items()), 1)

    def test_bulk_rejects_stale_or_closed_and_never_sets_status(self):
        self.add(self.prepare(HEADER + ROW + OTHER + CLOSED))
        pending = self.items(status="待复核")[0]
        stored = {k: v for k, v in pending.items() if k not in {"id", "version", "created", "updated"}}
        with self.s.db() as db:
            db.execute("BEGIN IMMEDIATE")
            operations.write_ticket(
                db,
                pending["id"],
                stored
                | dict(
                    status="已关闭",
                    note="合成关闭",
                    history=pending["history"],
                    closure=dict(kind="人工核实", reason="", approver="测试员"),
                ),
                pending["updated"],
            )
        ids = [dict(id=r["id"], version=r["version"]) for r in self.items() if r["status"] != "已关闭"]
        closed = self.items(status="已关闭")[0]
        self.assertEqual(closed["version"], pending["version"] + 1)
        with self.assertRaises(ValueError):
            self.op("bulk", items=ids, change=dict(status="已关闭"))
        with self.assertRaisesRegex(ValueError, "已关闭问题需单独处理"):
            self.op("bulk", items=ids + [closed], change=dict(owner="共同"))
        with self.assertRaises(ValueError):
            self.op("bulk", items=ids + [ids[0]], change=dict(due="2030-12-31"))
        self.assertTrue(all(x["version"] == 1 for x in self.items() if x["status"] != "已关闭"))
        self.assertEqual(self.items(status="已关闭")[0]["version"], closed["version"])
        self.assertEqual(self.op("bulk", items=ids, change=dict(owner="分派", note="复查"))["count"], 2)
        self.assertEqual(len(self.items(owner="分派")), 2)
        self.assertEqual(self.items(owner="分派")[0]["history"][0]["actor"], "测试员")
        with self.assertRaisesRegex(ValueError, "整批"):
            self.op("bulk", items=ids, change=dict(owner="共同"))

    def test_filtered_exports_include_links_keep_strings_and_neutralize_csv(self):
        self.add(self.prepare(HEADER + ROW.replace("已定位", "=2+3") + OTHER))
        ticket = self.items(q="001")[0]
        knowledge.handle(
            self.s,
            dict(
                project=self.p,
                op="publish",
                confirmed=True,
                kind="产品需求",
                title="小额尾差精度",
                status="待评估",
                ticket=ticket["id"],
                area="汇总",
                context="汇总字段误差",
                solution="统一最终取整",
                acceptance="按分精确对账",
            ),
        )
        args = dict(filters=dict(channel="product"), expected=1)
        book = mapping_excel.read_workbook("ledger.xlsx", base64.b64encode(self.download(**args)).decode())
        sheets = {r["name"]: r["rows"] for r in book["sheets"]}
        self.assertEqual(len(sheets), 6)
        self.assertEqual(sheets["问题台账"][1][14], "001")
        self.assertEqual(sheets["知识与研发"][1][4], "小额尾差精度")
        self.assertEqual(sheets["问题台账"][1][8], "=2+3")
        self.assertNotIn("币种取值超长", str(sheets))
        with zipfile.ZipFile(io.BytesIO(self.download(**args, format="zip"))) as z:
            m = json.loads(z.read("manifest.json"))
            self.assertIn("'=2+3", z.read("02_问题台账.csv").decode())
            for entry in m["files"]:
                self.assertEqual(hashlib.sha256(z.read(entry["name"])).hexdigest(), entry["sha256"])
        for bad in (dict(expected=8), dict(confirmed=False), dict(project=self.other)):
            with self.assertRaises(ValueError):
                self.download(**bad)

    def test_binding_errors_and_scientific_id(self):
        args = self.prepare()
        for bad in ({}, {"external": "摘要", "title": "摘要", "category": "类型"}):
            with self.assertRaises(ValueError):
                self.op("preview", **(args | dict(bind=bad)))
        with self.assertRaisesRegex(ValueError, "科学计数法"):
            issue_source.normalize("external", "9.77E+09")
        self.assertFalse(
            next(x for x in issue_source.fields(["ID", "key"]) if x["key"] == "external")["header"]
        )

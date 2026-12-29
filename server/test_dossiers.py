"""Review real synthetic test results through the project handover workflow."""

import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from . import report, worklist, progress_report
from .etl_runtime import dump
import zipfile
import zlib

from . import (
    access,
    dossier_sources,
    dossiers,
    materials,
    operations,
    team,
    test_batches,
    test_cross,
    test_customer,
    test_extracts,
    test_quality,
)


class DossierTest(unittest.TestCase):
    def fixture(self, case):
        a = case()
        a.setUp()
        self.addCleanup(a.doCleanups)
        return a

    def setUp(self):
        self.q = self.fixture(test_quality.Quality)
        self.s = self.q.service
        self.p = self.q.project
        self.owner = team.Principal("a", "提交甲", False, {self.p: "owner"})
        self.reviewer = team.Principal("b", "复查乙", False, {self.p: "reviewer"})
        self.reader = team.Principal("r", "访客丙", False, {self.p: "reader"})

    def op(self, op, person=None, **params):
        b = dict(actor="项目组", op=op, project=self.p, confirmed=True) | params
        access.guard(self.s, person, "/api/dossiers", b)
        return dossiers.handle(self.s, b, person)

    def form(self, **params):
        return (
            dict(
                title="内部编号乙档",
                stage="测试交付",
                scope="client",
                outward="按确认范围移交",
                selected=[i["key"] for i in self.op("index")["items"]],
                publicConfirmed=True,
                projectConfirmed=True,
            )
            | params
        )

    def submit(self, **params):
        b = self.form(**params)
        plan = self.op("prepare", self.owner, **b)
        self.assertEqual(plan["errors"], [])
        return self.op("submit", self.owner, **b, token=plan["token"])["id"]

    def ref(self, key):
        detail = self.op("detail", id=key)
        return dict(id=key, digest=detail["digest"], count=detail["count"])

    def signed(self, **params):
        key = self.submit(**params)
        self.op("sign", self.reviewer, **self.ref(key), comment="签名乙方内部意见")
        return key

    def packet(self, key, mode="client"):
        stream = self.op(mode, self.reviewer, **self.ref(key))
        with stream.stream:
            raw = stream.stream.read()
        path = Path(self.q.root) / "交接.zip"
        path.write_bytes(raw)
        subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve().parents[1] / "scripts" / "verify-delivery.py"),
                str(path),
            ],
            capture_output=True,
            check=True,
        )
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            return {k: z.read(k) for k in z.namelist()}

    def ticket(self, priority="高"):
        return operations.record(
            self.s,
            dict(
                project=self.p,
                title="不公开产品缺陷",
                category="产品问题",
                actor="技术乙",
                owner="产品组",
                priority=priority,
                status="待处理",
                note="保留内部",
                evidence="内部底稿",
            ),
        )

    def test_end_to_end_and_no_internal_data_in_the_public_projection(self):
        run = self.q.start("id,amt\nXABC,102\nB,21\n")
        data = self.op("index")
        self.assertEqual(data["items"][0]["blocks"], [])
        self.assertIn("2 次检查", data["items"][0]["summary"])
        self.ticket("中")
        form = self.form()
        self.assertTrue(self.op("prepare", **form)["errors"])
        with self.assertRaisesRegex(ValueError, "脱敏"):
            self.op("prepare", **(form | dict(outward="甲方实施组及测试")))
        key = self.signed(note="内部遗留问题明细", outward="上线前由实施组跟进剩余记录")
        client = self.packet(key)
        self.assertEqual(len(client), 3)
        content = client["manifest.json"].decode()
        for name, data in client.items():
            if not name.endswith(".json"):
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    content += "".join(z.read(k).decode() for k in z.namelist())
        for s in [
            "不公开产品缺陷",
            "内部遗留问题明细",
            "甲方实施组",
            "内部编号乙档",
            "签名乙方内部意见",
            "信贷日终",
            "XABC",
            "提交甲",
            "复查乙",
            run["id"],
            self.p,
        ]:
            self.assertNotIn(s, content)
        self.assertIn("上线前由实施组跟进剩余记录", content)
        internal = self.packet(key, "internal")
        snap = json.loads(internal["底稿/清单快照.json"])
        self.assertEqual(snap["open"][0]["title"], "不公开产品缺陷")
        self.assertEqual(snap["items"][0]["id"], run["id"])
        self.assertEqual(self.op("detail", id=key)["state"], "已复核")

    def test_changes_while_reviewing_and_after_signing(self):
        run = self.q.start("id,amt\nA,0\n")
        b = self.form()
        token = self.op("prepare", **b)["token"]
        key = self.submit()
        self.q.start("id,amt\nA,1\n", parent=run["id"])
        with self.assertRaisesRegex(ValueError, "变化"):
            self.op("submit", **b, token=token)
        self.assertTrue(self.op("detail", id=key)["differences"])
        with self.assertRaisesRegex(ValueError, "更新"):
            self.op("sign", self.reviewer, **self.ref(key), comment="已核实")
        self.op("return", **self.ref(key), comment="补复测")
        signed = self.signed(parent=key)
        self.ticket()
        with self.assertRaisesRegex(ValueError, "更新"):
            self.op("client", **self.ref(signed))
        self.assertTrue(self.op("prepare", **self.form())["info"]["blocks"])

    def test_standalone_client_cannot_be_signed(self):
        self.q.start("id,amt\nX,10\n")
        form = self.form()
        plan = self.op("prepare", **form)
        self.assertEqual(plan["errors"], [])
        key = self.op("submit", **form, token=plan["token"])["id"]
        with self.assertRaisesRegex(ValueError, "团队模式"):
            self.op("sign", **self.ref(key), comment="单机自签")
        self.assertEqual(self.op("detail", id=key)["state"], "待复核")
        self.op("return", **self.ref(key), comment="单机可退回")
        internal = self.form(scope="internal", note="实施组跟进")
        ready = self.op("prepare", **internal)
        self.assertEqual(ready["errors"], [])
        other = self.op("submit", **internal, token=ready["token"])["id"]
        self.op("sign", **self.ref(other), comment="内部移交可单机复核")
        self.assertEqual(self.op("detail", id=other)["state"], "已复核")

    def test_independent_review_and_authorization(self):
        self.q.start("id,amt\nX,10\n")
        key = self.submit()
        ref = self.ref(key)
        with self.assertRaisesRegex(ValueError, "独立复核"):
            self.op("sign", self.owner, **ref, comment="自签")
        with self.assertRaises(team.Denied):
            self.op("sign", self.reader, **ref, comment="读者")
        with self.assertRaisesRegex(ValueError, "项目"):
            self.op("detail", id=key, project=self.q.other)
        with self.assertRaisesRegex(ValueError, "提交人"):
            self.op("withdraw", self.reviewer, **ref, comment="伪造")
        self.op("sign", self.reviewer, **ref, comment="已核实")
        with self.assertRaisesRegex(ValueError, "变化"):
            self.op("return", self.reviewer, **ref, comment="重复")
        with self.assertRaises(team.Denied):
            self.op("client", self.reader, **self.ref(key))
        self.op("revoke", self.owner, **self.ref(key), comment="作废重编")
        with self.assertRaisesRegex(ValueError, "复核"):
            self.op("client", self.owner, **self.ref(key))

    def test_out_of_scope_and_tamper(self):
        self.q.start("id,amt\nA,77\n")
        with self.assertRaisesRegex(ValueError, "当前项目"):
            self.op("prepare", **self.form(selected=["test:0"]))
        with self.assertRaisesRegex(ValueError, "重复"):
            self.op("prepare", **self.form(selected=["test:0"] * 2))
        b = self.form()
        with self.assertRaisesRegex(ValueError, "所属项目"):
            self.op("prepare", **(b | dict(projectConfirmed=False)))
        plan = self.op("prepare", **b)
        with self.assertRaisesRegex(ValueError, "所属项目"):
            self.op("submit", **(b | dict(token=plan["token"], projectConfirmed=False)))
        with self.assertRaisesRegex(ValueError, "可见"):
            self.op("submit", **(b | dict(token=plan["token"], publicConfirmed=False)))
        key = self.signed()
        with self.s.db() as db:
            doc = materials.get(
                db, self.p, db.execute("SELECT id FROM materials WHERE project=?", (self.p,)).fetchone()[0]
            )
        materials._path(self.s, self.p, doc).write_bytes(b"CHANGED")
        with self.assertRaises(ValueError):
            self.op("client", **self.ref(key))

    def test_report_changes_as_of_last_day_and_inbox(self):
        self.q.start("id,amt\nS,10\n")
        with patch("server.dossiers.time.time", return_value=1796572800):
            key = self.submit()
        self.assertIn(
            key, [x["id"] for x in worklist.handle(self.s, dict(project=self.p, op="inbox"))["items"]]
        )
        with patch("server.dossiers.time.time", return_value=1797177600):
            self.op("sign", self.reviewer, **self.ref(key), comment="现场信息")
        self.assertNotIn(
            key, [x["id"] for x in worklist.handle(self.s, dict(project=self.p, op="inbox"))["items"]]
        )
        activity = progress_report.events(self.s, self.p)
        activity["interviews"] = [
            dict(
                id="r",
                title="口径核实",
                owner="技术组",
                base=1,
                due="2026-12-10",
                created=1796572800,
                ended=0,
            ),
            dict(
                id="r",
                title="口径核实",
                owner="技术组",
                base=1,
                due="2026-12-10",
                created=1797177600,
                ended=1,
            ),
        ]
        activity["accepted"] = [dict(form="r", version=2, created=1796572800, edits=7, scenes=2)]
        earlier = report.run(
            "weekly",
            dict(start="2026-12-07", end="2026-12-13"),
            dict(project="演练", tasks=[], activity=activity),
        )
        later = report.run(
            "weekly",
            dict(start="2026-12-14", end="2026-12-20"),
            dict(project="演练", tasks=[], activity=activity),
        )
        self.assertEqual(earlier["reportStats"]["handoversPending"], 1)
        self.assertEqual(earlier["reportStats"]["adoptedRows"], 7)
        self.assertEqual(earlier["reportStats"]["interviewsOpen"], 1)
        self.assertEqual(later["reportStats"]["handoversReviewed"], 1)
        self.assertEqual(later["reportStats"]["interviewsOpen"], 0)
        self.assertNotIn("现场信息", later["content"])

    def test_customer_receipt_immutable_with_one_ticket(self):
        import datetime as dt

        self.q.start("id,amt\nX,45\n")
        key = self.signed()
        info = dict(
            owner="交付组",
            decision="退回整改",
            reference="回执001",
            unit="数据部",
            note="新增校验",
            category="产品问题",
            due="2099-12-15",
            received=dt.datetime.now(report.CST).date().isoformat(),
            file_sha="a" * 64,
        )
        with self.assertRaisesRegex(ValueError, "尚未生成"):
            self.op("receipt", **self.ref(key), **info)
        self.packet(key)
        with self.assertRaisesRegex(ValueError, "指纹"):
            self.op("receipt", **self.ref(key), **(info | dict(file_sha="short")))
        with self.assertRaises(team.Denied):
            self.op("receipt", self.reader, **self.ref(key), **info)
        result = self.op("receipt", self.reviewer, **self.ref(key), **info)
        d = self.op("detail", id=key)
        self.assertEqual(d["receipt"]["ticket"], result["ticket"])
        self.assertTrue(d["differences"])
        self.assertEqual(self.op("index")["counts"]["high"], 1)
        self.assertEqual(self.op("index")["records"][0]["receipt"], "退回整改")
        with self.assertRaisesRegex(ValueError, "已登记"):
            self.op("receipt", **self.ref(key), **info)
        self.assertEqual(len(progress_report.events(self.s, self.p)["receipts"]), 1)
        self.assertEqual(self.op("index")["counts"]["total"], 1)

    def test_generated_reports_and_only_standard_mapping_tabs_in_private_archive(self):
        from . import mapping_store, test_interviews
        import time

        mapping_store.save(self.s, self.p, test_interviews.fixture(), 0, "V1")
        self.s.submit(
            dict(project=self.p, title="项目周报", jobs=[dict(kind="weekly", payload={})]),
            seed_time=int(time.time()),
        )
        listing = self.op("index")
        self.assertEqual({r["kind"] for r in listing["items"]}, {"report", "mapping"})
        mapping = next(x for x in listing["items"] if x["kind"] == "mapping")
        self.assertTrue(any("访谈问题" in x and "保存工作簿" in x for x in mapping["warnings"]))
        self.assertFalse(any("结束访谈" in x for x in mapping["warnings"]))
        key = self.signed(stage="专项交接", scope="internal", note="原表不得外发，先补齐取数")
        files = self.packet(key, "internal")
        book = next(v for k, v in files.items() if k.endswith("取数设计.xlsx"))
        doc = next(v for k, v in files.items() if k.endswith("项目文档.docx"))
        with zipfile.ZipFile(io.BytesIO(book)) as z:
            self.assertNotIn("原始访谈留档", z.read("xl/workbook.xml").decode())
            self.assertEqual(len([n for n in z.namelist() if n.startswith("xl/worksheets/")]), 6)
        with zipfile.ZipFile(io.BytesIO(doc)) as z:
            self.assertIn("监管报送项目周报", z.read("word/document.xml").decode())

    def test_safe_local_plan(self):
        self.q.start("id,amt\nZ,invalid\n")
        with patch("server.local_model._generate", return_value=dict(priority="数据测试")) as llm:
            advice = self.op("advise", stage="项目验收", model=True)
        self.assertTrue(advice["selected"])
        self.assertEqual(advice["actions"][0]["label"], "数据测试")
        self.assertNotIn("信贷日终", str(llm.call_args))
        self.assertNotIn(self.p, str(llm.call_args))

    def test_internal_exceptions_and_no_conversion(self):
        self.q.start("id,amt\nA,wrong\n")
        check = self.op("prepare", **self.form())
        self.assertTrue(check["errors"])
        internal = self.signed(scope="internal", note="实施组周二跟进")
        self.packet(internal, "internal")
        with self.assertRaisesRegex(ValueError, "未授权"):
            self.op("client", self.reviewer, **self.ref(internal))

    def test_source_registry_and_physical_checks(self):
        c = self.fixture(test_customer.CustomerTests)
        c.save()
        e = self.fixture(test_extracts.ExtractTests)
        e.start(**e.prepare())
        b = self.fixture(test_batches.BatchTests)
        b.start(b.config("A,1\n", "A,2\n"))
        x = self.fixture(test_cross.Cross)
        x.start(x.pair())
        for service, project, name in [
            (c.s, c.p, "dictionary"),
            (e.s, e.p, "extract"),
            (b.s, b.p, "batch"),
            (x.service, x.project, "cross"),
        ]:
            with self.subTest(name=name), service.db() as db:
                items = list(dossier_sources.inventory(db, project).values())
                i = next(v for v in items if v["kind"] == name)
                self.assertGreater(dossier_sources.check_files(service, db, project, [i]), 0)
                if name == "batch":
                    self.assertTrue(i["blocks"])
                if name == "extract":
                    self.assertTrue(i["sample"])

    def test_blockers_name_the_missing_step(self):
        outline = dossiers._outline(
            "测试交付",
            [dict(kind="test", title="合成测试", blocks=[], warnings=[])],
            dict(high=6, open=10, unassigned=0),
        )
        self.assertTrue(any("问题台账" in x and "例外关闭" in x for x in outline["blocks"]))
        with self.s.db() as db:
            for key, mode, target, state in (
                ("local-proof", "local", "sandbox", "verified"),
                ("drill-proof", "drill", "offline", "drilled"),
                ("ssh-proof", "ssh", "demo", "waiting"),
                ("ssh-hold", "ssh", "hold", "uncertain"),
                ("ssh-seen", "ssh", "seen", "uncertain"),
            ):
                db.execute(
                    """INSERT INTO tasks(id,project,kind,title,status,created,prompt,payload,result)
                       VALUES(?,?,'deploy',?,'done',1,'','{}','{}')""",
                    (key, self.p, target),
                )
                db.execute(
                    """INSERT INTO release_jobs(id,project,mode,target,version,action,created,updated,actor,
                       requester,state,summary,plan) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (key, self.p, mode, target, "1.0.0", "发布", 1, 1, "陈明", "", state, "", "{}"),
                )
            db.execute("UPDATE release_jobs SET resolution=? WHERE id=?", ("已核实原版本运行。现场核对。", "ssh-seen"))
            items = {x["title"]: x["blocks"][0] for x in dossier_sources._closing(db, self.p)}
        self.assertIn("本地沙箱已验证", items["sandbox"])
        self.assertIn("应用部署", items["sandbox"])
        self.assertIn("健康回执", items["sandbox"])
        self.assertIn("工程包回执", items["sandbox"])
        self.assertNotIn("缺少远程健康回执", items["sandbox"])
        self.assertIn("离线演练已完成", items["offline"])
        self.assertIn("工程包回执", items["offline"])
        self.assertIn("SSH 预检", items["demo"])
        self.assertIn("登记核实结论", items["hold"])
        self.assertNotIn("SSH 预检", items["hold"])
        self.assertIn("SSH 预检", items["seen"])
        self.assertEqual(dossier_sources._qa_page("compliance"), "合规校验")
        self.assertEqual(dossier_sources._qa_page("cross"), "合规校验")
        self.assertIn("合规校验", dossier_sources._where(["尚未复核"], "cross")[0])
        self.assertIn("数据测试", dossier_sources._where(["尚未复核"], "test")[0])

    def _drill(self, project=None):
        project = project or self.p
        key = "drill-" + project
        with self.s.db() as db:
            db.execute(
                """INSERT INTO tasks(id,project,kind,title,status,created,prompt,payload,result)
                   VALUES(?,?,'deploy','offline','done',1,'','{}','{}')""",
                (key, project),
            )
            db.execute(
                """INSERT INTO release_jobs(id,project,mode,target,version,action,created,updated,actor,
                   requester,state,summary,plan) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (key, project, "drill", "offline", "1.0.0", "发布", 1, 1, "陈明", "", "drilled", "", "{}"),
            )
        return key

    def test_customer_client_scope_excludes_drill_records(self):
        self.q.start("id,amt\nK1,111")
        self._drill()
        items = self.op("index")["items"]
        drill = next(i for i in items if i.get("drill"))
        formal = [i["key"] for i in items if i["kind"] == "test"]
        self.assertTrue(drill["sample"])
        self.assertTrue(any("非正式" in x or "还不是正式部署回执" in x for x in drill["blocks"]))
        plan = self.op(
            "prepare",
            self.owner,
            **self.form(selected=formal + [drill["key"]], note="演练记录不进入客户交付"),
        )
        self.assertEqual([i["key"] for i in plan["info"]["items"]], formal)
        self.assertFalse(plan["info"]["sample"])
        self.assertTrue(any("演练记录已从客户交付范围排除" in x for x in plan["info"]["warnings"]))
        self.assertEqual(plan["errors"], [])
        kept = self.op(
            "prepare",
            **self.form(scope="internal", selected=formal + [drill["key"]], note="内部保留演练记录"),
        )
        self.assertIn(drill["key"], [i["key"] for i in kept["info"]["items"]])
        self.assertTrue(any("还不是正式部署回执" in x for x in kept["info"]["blocks"]))
        with self.assertRaisesRegex(ValueError, "成果"):
            self.op("prepare", self.owner, **self.form(selected=[drill["key"]]))

    def test_legacy_snapshot_without_drill_stays_current(self):
        self.q.start("id,amt\nK1,111")
        self._drill()
        items = self.op("index")["items"]
        drill = next(i for i in items if i.get("drill"))
        formal = [i["key"] for i in items if i["kind"] == "test"]
        key = self.signed(
            scope="internal",
            selected=formal + [drill["key"]],
            note="内部保留演练记录",
        )
        with self.s.db() as db:
            row = db.execute("SELECT snapshot FROM dossier_records WHERE id=?", (key,)).fetchone()
            info = json.loads(zlib.decompress(row[0]))
            for item in info["items"]:
                item.pop("drill", None)
            digest = dossier_sources.signature(info)
            db.execute(
                "UPDATE dossier_records SET snapshot=?, digest=? WHERE id=?",
                (zlib.compress(dump(info).encode(), 5), digest, key),
            )
        self.assertEqual(self.op("detail", id=key)["differences"], [])

    def test_practice_project_client_scope_keeps_drill_records(self):
        self._drill("huadong")
        items = dossiers.handle(
            self.s, dict(op="index", project="huadong", actor="项目组"), None
        )["items"]
        drill = next(i for i in items if i.get("drill"))
        plan = dossiers.handle(
            self.s,
            dict(
                op="prepare",
                project="huadong",
                actor="项目组",
                title="演练交接",
                stage="部署移交",
                scope="client",
                outward="演练项目仅供培训",
                selected=[drill["key"]],
                publicConfirmed=True,
                projectConfirmed=True,
                note="演练记录仅供内部对照",
            ),
            None,
        )
        self.assertIn(drill["key"], [i["key"] for i in plan["info"]["items"]])
        self.assertTrue(plan["info"]["sample"])

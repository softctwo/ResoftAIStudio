"""Disposable SQLite views, scope isolation, QA contracts and historical reconciliation."""

from __future__ import annotations

import base64
from contextlib import closing
import copy
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from threading import Event
import time
from unittest import TestCase
from unittest.mock import patch

from . import (
    access,
    dbx_connector as cx,
    mapping_excel,
    mart,
    mart_agent,
    mart_compare,
    mart_fixture as f,
    mart_plan,
    mart_query,
    mart_store,
    materials,
    operations,
    team,
    workbench,
)


class MartCase(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = workbench.Workbench(self.root / "sandbox", seed_examples=False)
        self.addCleanup(self.service.workers.shutdown)
        self.project = self.service.new_project("项目测试")["id"]
        self.db_file = self.root / "source #db.sqlite"
        with closing(sqlite3.connect(self.db_file)) as db:
            f.populate(db)
        self.cfg_file = self.root / "views.json"
        profile = f.profile(self.project)
        self.profile = dict(
            id="bank",
            project=self.project,
            label="联测数据库",
            vendor="适配示例",
            orgs=f.ORGS.copy(),
            views=profile["views"],
        )
        self.config = dict(
            version=1,
            profiles=[self.profile],
            links=dict(memory=dict(engine="sqlite", file=str(self.db_file))),
        )
        self.save_config()
        env = patch.dict(os.environ, RESOFT_DBX_CONFIG=str(self.cfg_file))
        env.start()
        self.addCleanup(env.stop)
        self.bounds = dict(day=f.DAY, orgs=f.ORGS.copy(), batch="B01")

    def save_config(self):
        self.cfg_file.write_text(
            json.dumps(self.config, ensure_ascii=False), encoding="utf8"
        )

    def call(self, op, person=None, **data):
        body = dict(op=op, project=self.project, actor="测试", profile="bank") | data
        access.guard(self.service, person, "/api/mart", body)
        return mart.handle(self.service, body, person)

    def material(self, data, name):
        if isinstance(data, str):
            data = data.encode()
        return materials.store(
            self.service, self.project, name, len(data), io.BytesIO(data)
        )

    def historical(self, layer, source):
        m = self.call(
            "history", mode="history", scope=self.bounds, layer=layer, source=source
        )
        return dict(
            source=m["source"], sha=m["sha"], fields=m["fields"], unit=m["unit"] or "元"
        )

    def draft(self, mode="first", batch="B01"):
        data = self.call("index")["drafts"]
        raw = data["bank"]
        raw.update(
            scope={**self.bounds, "batch": batch},
            mode=mode,
            metrics=data[cx.DEMO]["metrics"],
            options=data[cx.DEMO]["options"],
        )
        if mode == "history":
            for layer in ("report", "wire"):
                headers, rows = f.historical(layer, f.ORGS)
                body = "\n".join([",".join(headers), *(",".join(r) for _, r in rows)])
                doc = self.material(body, layer + ".csv")
                raw["history"][layer] = self.historical(layer, dict(id=doc["id"]))
        return raw

    def execute(self, raw, ready=True):
        pre = self.call("preview", draft=raw, profile=raw["profile"])
        job = self.call("run", confirmed=True, token=pre["token"])
        for _ in range(400):
            r = self.call("status", id=job["id"])
            if r["state"] not in ("queued", "running", "stopping"):
                break
            time.sleep(0.025)
        if not ready:
            return r
        self.assertEqual("done", r["state"], r["step"])
        return self.call("result", id=r["id"])

    def question(self, q="按机构和币种汇总贷款余额", view="loans", person=None, **kw):
        return self.call(
            "queryPlan", person, **(dict(scope=self.bounds, view=view, question=q) | kw)
        )

    def query(self, q="按机构和币种汇总贷款余额", view="loans", **kw):
        pre = self.question(q, view, **kw)
        return self.call("query", token=pre["token"], confirmed=True)


class Mart(MartCase):
    def test_scoped_aliases_never_return_credentials_or_paths(self):
        index = self.call("index")
        self.assertNotIn(str(self.root), json.dumps(index))
        self.assertEqual(index["profiles"][0]["views"][0]["engine"], "sqlite")
        self.assertEqual(
            [cx.DEMO],
            [p["id"] for p in self.call("index", project="huadong")["profiles"]],
        )
        with self.assertRaisesRegex(ValueError, "未获"):
            self.question(project="huadong")
        for key, value in (
            ("password", "a"),
            ("dsn", "local"),
            ("sql", "not allowed"),
            ("binary", "dbx"),
            ("plan", {}),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.question(**{key: value})
        self.config["links"]["memory"]["password"] = "forbidden"
        self.save_config()
        index = self.call("index")
        self.assertTrue(index["error"])
        self.assertNotIn("forbidden", str(index))
        with self.assertRaises(ValueError):
            self.question()

    def test_preview_is_single_use_subject_bound_and_expiring(self):
        a = team.Principal("a", "测试甲", False, {self.project: "tester"})
        b = team.Principal("b", "测试乙", False, {self.project: "engineer"})
        token = self.question(person=a)["token"]
        for who, ok in ((b, True), (a, False), (None, True)):
            with self.assertRaisesRegex(ValueError, "本人"):
                self.call("query", who, confirmed=ok, token=token)
        self.call("query", a, confirmed=True, token=token, actor="冒名")
        self.assertEqual(self.call("index")["logs"][0]["actor"], "测试甲")
        with self.assertRaisesRegex(ValueError, "本人"):
            self.call("query", a, confirmed=True, token=token)
        token = self.question()["token"]
        with (
            patch("server.mart_store.time.time", return_value=time.time() + 601),
            self.assertRaisesRegex(ValueError, "本人"),
        ):
            self.call("query", confirmed=True, token=token)

    def test_role_permissions(self):
        for role in ("reviewer", "reader", "operator", "product"):
            member = team.Principal("r", "用户", False, {self.project: role})
            with self.subTest(role=role), self.assertRaises(team.Denied):
                self.question(person=member)
            if role != "reviewer":
                with self.assertRaises(team.Denied):
                    self.call("index", member)
        for op, (cap, _) in mart.RIGHTS.items():
            self.assertEqual(access.action("/api/mart", {"op": op})[0], cap)

    def test_invalid_scope_is_rejected_before_database_io(self):
        bad = [
            dict(day="2024-02-30"),
            dict(day="20260331"),
            dict(batch="B01'"),
            dict(orgs=[]),
            dict(orgs=["001", "999"]),
            dict(orgs=["001", "001"]),
            dict(orgs=["1"]),
            dict(batch="all batches"),
        ]
        with patch("server.dbx_connector._sqlite", side_effect=AssertionError):
            for opts in bad:
                with self.subTest(opts=opts), self.assertRaises(ValueError):
                    self.question(scope=self.bounds | opts)
            with self.assertRaises(ValueError):
                self.question(view="sqlite_schema")
            with self.assertRaises(ValueError):
                self.call("inspect", views=["missing"])

    def test_no_unrequested_sql_or_misleading_question(self):
        for t in (
            "删除所有记录",
            "select * from loans",
            "余额小于0或大于100的明细",
            "按机构上月汇总",
            "贷款余额至少1万元的明细",
            "看今年余额",
            "查借据号为空并修改",
            "有多少笔；再去别的机构",
        ):
            with self.subTest(t=t), self.assertRaises(ValueError):
                self.question(t)
        p = cx.resolve(self.project, "bank")
        with self.assertRaisesRegex(ValueError, "未授权"):
            cx.select(p, p["views"][0], self.bounds, ["HIDDEN"])
        with (
            self.assertRaises(sqlite3.OperationalError),
            closing(cx._sqlite(p["links"]["memory"])) as db,
        ):
            db.execute("CREATE TABLE forbidden(ID)")

    def test_numeric_predicates_boundaries_and_currency_aggregation(self):
        out = self.query()
        self.assertEqual(
            out["rows"],
            [
                ["001", "CNY", "3", "239300.75"],
                ["001", "USD", "1", "3290.00"],
                ["002", "CNY", "2", "20199.99"],
            ],
        )
        self.assertEqual(self.query("统计笔数")["rows"], [["6"]])
        self.assertEqual(self.query("有多少笔")["rows"], [["6"]])
        for op, n in (
            ("大于", 0),
            ("大于等于", 1),
            ("小于", 5),
            ("小于等于", 6),
            ("!=", 5),
            ("=", 1),
        ):
            with self.subTest(op=op):
                self.assertEqual(
                    self.query("查余额" + op + "128300.25的明细")["total"], n
                )
        self.assertEqual(
            self.query("把贷款余额小于0的记录列给我看", "records")["total"], 1
        )
        self.assertEqual(
            self.query("按产品代码统计平均余额")["rows"][0][-1], "70500.083333"
        )
        self.assertEqual(
            self.query("币种为CNY的余额合计")["rows"], [["CNY", "5", "259500.74"]]
        )
        self.assertEqual(
            self.query("查重复借据号", "records")["rows"],
            [["002", "CNY", "000207", "2"]],
        )
        self.assertEqual(self.query("哪些风险分类为空")["total"], 1)
        self.assertEqual(self.query("查看前2条明细")["total"], 6)
        self.assertEqual(len(self.query("查看前2条明细")["rows"]), 2)
        self.assertEqual(
            self.query("查看前2条明细", scope=self.bounds | dict(orgs=["002"]))[
                "total"
            ],
            2,
        )

    def test_question_preserves_department_grain_and_nullable_denominators(self):
        self.assertEqual(self.query("本批次有多少条数据")["rows"], [["6"]])
        self.assertEqual(
            self.query("按机构统计风险分类空值率")["rows"],
            [["001", "4", "1", "25.00%"], ["002", "2", "0", "0.00%"]],
        )
        self.assertEqual(self.query("风险分类为空的有几笔")["rows"], [["6", "1"]])
        self.assertEqual(self.query("风险分类有多少种")["rows"], [["6", "1", "2"]])
        self.assertEqual(
            self.query("按机构统计借据号去重笔数", "records")["rows"],
            [["001", "5", "0", "5"], ["002", "3", "0", "2"]],
        )
        top = self.query("按机构查余额最高的前两笔")
        self.assertEqual(
            top["rows"], self.query("按机构查询贷款余额最高的前2笔明细")["rows"]
        )
        self.assertEqual(top["total"], 5)
        self.assertEqual(
            [r[top["headers"].index("LOAN_NO")] for r in top["rows"]],
            ["000101", "000102", "000103", "000106", "000207"],
        )
        bottom = self.query("查金额最低的前1笔", "records")
        self.assertEqual(bottom["total"], 2)
        self.assertIn("-2600.00", bottom["rows"][0])
        self.assertEqual(
            self.query("按机构查余额超过30000元的笔数")["rows"], [["001", "3"]]
        )
        self.assertEqual(self.query("产品代码为p1的明细")["total"], 0)
        self.assertEqual(self.query("产品代码为P1的明细")["total"], 4)
        self.assertEqual(self.query("风险分类为正常的明细")["total"], 0)
        for q in (
            "按机构查余额最高的0笔",
            "查询余额最高的201笔",
            "余额最低的前2笔和前5笔",
            "币种为CNY或USD的明细",
        ):
            with self.subTest(q=q), self.assertRaises(ValueError):
                self.question(q)

    def test_queries_reuse_only_projected_business_roles_and_same_unit(self):
        loan = self.profile["views"][2]
        with closing(sqlite3.connect(self.db_file)) as db:
            db.execute("ALTER TABLE DEMO_LOANS ADD COLUMN B007 TEXT")
            db.execute("UPDATE DEMO_LOANS SET B007='2.5'")
            db.commit()
        loan["columns"].append("B007")
        self.save_config()
        binding = dict(fields=dict(value="B007", currency="CURRENCY"), unit="万元")
        pre = self.question("按机构汇总余额", binding=binding)
        self.assertIn("万元", pre["plan"]["summary"])
        self.assertEqual(pre["plan"]["field"], "B007")
        self.assertNotIn("LOAN_BAL", pre["plan"]["columns"])
        res = self.call("query", confirmed=True, token=pre["token"], binding={})
        self.assertEqual(res["rows"][0], ["001", "CNY", "3", "7.5"])
        self.assertEqual(self.query("余额超过2万元的明细", binding=binding)["total"], 6)
        with self.assertRaisesRegex(ValueError, "单位"):
            self.question("余额超过2元的明细", binding=binding)
        for change in (
            dict(unit="英镑"),
            dict(fields=dict(value="HIDDEN")),
            dict(fields=dict(value="ORG_ID")),
            dict(fields=dict(value="B007", currency="B007")),
            dict(fields=dict(other="B007")),
            dict(sql="command"),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.question(binding=binding | change)

    def test_model_never_receives_rows_or_compiles_arbitrary_fields(self):
        p = cx.resolve(self.project, "bank")
        v = cx.find(p, "loans")
        res = mart_query._parse(v, "余额小于0的明细")
        q = "希望看到余额小于0的那些贷款清单"
        with patch(
            "server.local_model._generate", return_value=res | dict(operator=">=")
        ) as model:
            with self.assertRaisesRegex(ValueError, "方向"):
                self.question(q, model=True)
            self.assertNotIn("128300.25", str(model.call_args))
            self.assertNotIn(str(self.root), str(model.call_args))
        for patch_values in (
            dict(field="HIDDEN"),
            dict(operand="1"),
            dict(operator="<="),
            dict(groups=["HIDDEN"]),
            dict(limit=9000),
        ):
            with (
                self.subTest(patch_values=patch_values),
                patch("server.local_model._generate", return_value=res | patch_values),
                self.assertRaises(ValueError),
            ):
                self.question(q, model=True)
        with patch("server.local_model._generate", return_value=res.copy()):
            self.assertEqual(self.query(q, model=True)["rows"], [])

    def test_changed_schema_and_profile_invalidate_existing_query(self):
        first = self.question()["token"]
        with closing(sqlite3.connect(self.db_file)) as db:
            db.execute("ALTER TABLE DEMO_LOANS RENAME COLUMN RISK_CLASS TO NEW_CLASS")
        with self.assertRaisesRegex(ValueError, "授权视图"):
            self.call("query", token=first, confirmed=True)
        token = self.question("有多少笔", "credit")["token"]
        self.profile["orgs"] = ["001"]
        self.save_config()
        with self.assertRaisesRegex(ValueError, "配置"):
            self.call("query", token=token, confirmed=True)

    def test_summary_runs_in_database_and_checks_scope_and_null_denominators(self):
        self.profile["limit"] = 3
        self.save_config()
        with closing(sqlite3.connect(self.db_file)) as db:
            db.execute("UPDATE DEMO_LOANS SET RISK_CLASS=NULL WHERE LOAN_NO='000102'")
            db.execute(
                "UPDATE DEMO_LOANS SET RISK_CLASS=? WHERE LOAN_NO='000103'", (" \t \n",)
            )
            db.commit()
        with patch.object(
            cx, "read", side_effect=AssertionError("should not extract raw data")
        ):
            self.assertIn(
                "GROUP BY", self.question("按机构统计风险分类空值率")["plan"]["sql"]
            )
            out = self.query("按机构统计风险分类空值率")
            self.assertEqual((out["scanned"], out["transferred"]), (6, 2))
            self.assertEqual(
                out["rows"], [["001", "4", "3", "75.00%"], ["002", "2", "0", "0.00%"]]
            )
            self.assertEqual(
                self.query("统计风险分类空值率")["rows"], [["6", "3", "50.00%"]]
            )
            self.assertEqual(
                self.query("统计笔数", scope=self.bounds | dict(batch="N00"))["rows"],
                [["0"]],
            )
            with self.assertRaisesRegex(ValueError, "局部"):
                self.query("按借据号统计笔数")
            by_code = self.question("币种为USD的笔数")["plan"]
            self.assertTrue(by_code["aggregate"])
            self.assertEqual(by_code["exact"], [["CURRENCY", "USD"]])
            self.assertEqual(self.query("币种为USD的笔数")["rows"], [["1"]])
        self.assertFalse(self.question("余额小于100的笔数")["plan"]["aggregate"])
        with (
            patch.object(cx, "_read", return_value=[{"#rows": "5", "#scope": "50"}]),
            self.assertRaisesRegex(ValueError, "全量"),
        ):
            self.query("有几笔")

    def test_no_row_limit_is_ever_presented_as_population(self):
        self.profile["limit"] = 5
        self.save_config()
        with self.assertRaisesRegex(ValueError, "局部"):
            self.query("查看前2条明细")
        job = self.execute(self.draft(), False)
        self.assertEqual(job["state"], "failed")
        self.assertIn("超过 5 行", job["step"])
        with self.assertRaisesRegex(ValueError, "完整结果"):
            self.call("result", id=job["id"])
        self.assertEqual(self.service.tasks(self.project), [])

    def test_analyzer_tracks_clues_and_rejects_fabricated_columns(self):
        ai = dict(
            bindings=[
                dict(
                    view="loans", role="state", column="RISK_CLASS", reason="字段注释"
                ),
                dict(view="loans", role="value", column="invented", reason="无依据"),
            ],
            questions=["结清贷款是否纳入？"],
        )
        with patch("server.local_model._generate", return_value=ai) as call:
            reply = self.call(
                "analyze",
                views=["credit", "online", "loans"],
                model=True,
                excerpt="SELECT OUTSTANDING_FEN / 100 FROM DEMO_CREDIT\nUNION ALL SELECT PRINCIPAL FROM DEMO_ONLINE WHERE RISK_GRADE IS NOT NULL",
            )
            self.assertEqual(
                [s["line"] for s in reply["signals"] if s["label"] == "多源合并"], [2]
            )
            self.assertEqual(len(reply["suggestions"]), 1)
            self.assertEqual(reply["ideas"]["loans"]["fields"]["value"], "LOAN_BAL")
            self.assertIn("结清贷款是否纳入？", reply["questions"])
            self.assertNotIn("000101", str(call.call_args))
        with self.assertRaisesRegex(ValueError, "脱敏"):
            self.call("analyze", views=["loans"], excerpt="password=SHOULD_NOT_RUN")
        self.assertEqual(self.service.tasks(self.project), [])
        view = dict(layer="mart", columns=["AMT", "BAL"], scope={}, titles={})
        self.assertIn("value", mart_agent.hints(view)["candidates"])
        self.assertNotIn("value", mart_agent.hints(view)["fields"])

    def test_etl_projection_tracks_union_and_unit_direction(self):
        sql = """INSERT INTO DEMO_LOANS (LOAN_NO, CURRENCY, LOAN_BAL)
SELECT c.BILL_NO, c.CCY, c.OUTSTANDING_FEN / 100 FROM DEMO_CREDIT c
UNION ALL
SELECT w.LOAN_ID, w.CURR, w.PRINCIPAL FROM DEMO_ONLINE w"""

        def run(text):
            return self.call(
                "analyze", views=["credit", "online", "loans"], excerpt=text
            )

        for expr, match in [
            (" / 100", True),
            (" * 0.01", True),
            (" * 100", False),
            (" / 1000", False),
            ("", False),
            (" / 0", False),
        ]:
            with self.subTest(expr=expr):
                r = run(sql.replace(" / 100", expr))
                self.assertEqual(len(r["lineage"]), 6)
                first = r["lineage"][2]
                self.assertEqual(
                    (first["line"], first["target"], first["caution"]),
                    (2, "LOAN_BAL", not match),
                )
                self.assertEqual(r["lineage"][5]["method"], "直取")
                self.assertEqual(r["lineage"][5]["line"], 4)
                self.assertEqual(
                    any("倍率待核" in x for x in r["questions"]), not match
                )
        r = run(sql + " WHERE w.PRODUCT_ID='JOIN HIDDEN_SAMPLE' /* ROUND */ -- SUM() ")
        book = mapping_excel.read_workbook("分析底稿.xlsx", r["workbook"])
        self.assertNotIn("HIDDEN_SAMPLE", str(book))
        self.assertEqual(
            [x["label"] for x in r["signals"]], ["多源合并", "范围过滤", "单位与精度"]
        )
        self.assertIn("整除", str(book))
        self.assertEqual(len(book["sheets"][1]["rows"]), 7)
        for text in (
            "SELECT * FROM DEMO_CREDIT",
            sql.replace("w.CURR,", ""),
            sql.replace("DEMO_LOANS", "OTHER"),
            "WITH A AS (SELECT * FROM X) SELECT Y FROM A",
        ):
            x = run(text)
            self.assertTrue(x["diagnostics"])
            self.assertFalse(x["lineage"])
        r = run(
            "SELECT c.BILL_NO AS LOAN_NO, COALESCE(c.RISK_CODE, o.RISK_GRADE) AS RISK_CLASS FROM DEMO_CREDIT c LEFT JOIN DEMO_ONLINE o ON c.BILL_NO=o.LOAN_ID"
        )
        self.assertEqual(len(r["lineage"][1]["sources"]), 2)
        self.assertEqual(r["lineage"][1]["method"], "缺省值")
        self.assertTrue(r["lineage"][1]["caution"])

    def test_chain_and_historical_controls_retest_only_same_contract(self):
        raw = self.draft("history")
        result = self.execute(raw)
        self.assertEqual((result["run"]["issues"], result["total"]), (21, 7))
        self.assertEqual(
            {s["id"]: s["issues"] for s in result["stages"]},
            dict(
                source=0,
                mart=2,
                etl=3,
                report=0,
                wire=4,
                detail=4,
                metric=1,
                pastReport=1,
                pastWire=6,
            ),
        )
        m = result["metrics"][0]
        self.assertEqual(
            (m["expected"], m["actual"], m["history"], m["delta"], m["historyDelta"]),
            ("239300.75", "242100.75", "240100.75", "2800.00", "2000.00"),
        )
        key = next(t for t in result["items"] if "000101" in t["key"])
        self.assertEqual(key["first"], "etl")
        self.assertEqual(
            [r["value"] for r in key["rows"]],
            ["128400.25", "128300.25", "128300.25", "128400.25"],
        )
        self.assertEqual({r["delta"] for r in key["issues"]}, {"-100.00"})
        raw["scope"]["batch"] = "B02"
        second = self.execute(raw)
        self.assertEqual(second["changes"], {"持续": 4, "本轮未检出": 3})
        self.assertEqual(second["run"]["parent"], result["run"]["id"])
        self.assertTrue(all(t["first"].startswith("past") for t in second["items"]))
        raw["options"]["allowNegative"] = True
        self.assertFalse(self.execute(raw)["run"]["parent"])

    def breakdown(self, result, i=0):
        run = result["run"]
        return {
            r["layer"]: r
            for r in self.call(
                "breakdown", id=run["id"], digest=run["digest"], metric=i
            )
        }

    def test_per_key_changes_balance_history_and_preserve_blocked_groups(self):
        result = self.execute(self.draft("history"))
        parts = self.breakdown(result)
        self.assertEqual(parts["source"]["delta"], "-2700.00")
        history = parts["pastWire"]
        self.assertEqual(
            [x["delta"] for x in history["items"]], ["-1800.00", "1100.00", "-100.00"]
        )
        self.assertTrue(all(x["linked"] for x in history["items"]))
        self.assertEqual(
            (history["increase"], history["decrease"], history["remainder"]),
            ("1100.00", "-1900.00", "0.00"),
        )
        self.assertTrue(history["tied"])
        self.assertEqual(history["items"][0]["mart"], "缺行")
        blocked = self.breakdown(result, 2)["wire"]
        self.assertIn("重复", blocked["reason"])
        self.assertEqual(blocked["items"], [])
        with self.assertRaises(ValueError):
            self.call("breakdown", id=result["run"]["id"], metric=0, digest="mismatch")
        for pos in (-1, True, 999):
            with self.assertRaises(ValueError):
                self.breakdown(result, pos)
        first = self.execute(self.draft("first", "B02"))
        self.assertNotIn("pastWire", self.breakdown(first))

    def test_offsetting_details_are_exposed_with_no_net_change(self):
        with closing(sqlite3.connect(self.db_file)) as con:
            con.execute(
                "UPDATE DEMO_LOANS SET LOAN_BAL='128399.25' WHERE LOAN_NO='000101' AND BATCH_ID='B02'"
            )
            con.execute(
                "UPDATE DEMO_LOANS SET LOAN_BAL='71201.00' WHERE LOAN_NO='000102' AND BATCH_ID='B02'"
            )
            con.commit()
        result = self.execute(self.draft("first", "B02"))
        self.assertEqual(result["metrics"][0]["delta"], "0.00")
        source = self.breakdown(result)["source"]
        self.assertEqual(
            (
                source["changes"],
                source["delta"],
                source["increase"],
                source["decrease"],
            ),
            (2, "0.00", "1.00", "-1.00"),
        )
        self.assertEqual(len(source["items"]), 2)

    def test_breakdown_tracks_filter_changes_distinct_from_missing_rows(self):
        raw = self.draft("first", "B02")
        raw["metrics"] = [
            dict(
                code=f.METRIC,
                name="正常笔数",
                method="count",
                where="state",
                codes="01",
            )
        ]
        with closing(sqlite3.connect(self.db_file)) as con:
            con.execute(
                "UPDATE DEMO_LOANS SET RISK_CLASS='02' WHERE LOAN_NO='000101' AND BATCH_ID='B02'"
            )
            con.commit()
        source = self.breakdown(self.execute(raw))["source"]
        self.assertEqual(source["delta"], "-1")
        self.assertEqual(source["items"][0]["mart"], "未纳入")
        self.assertEqual(source["items"][0]["other"], "1")

    def test_new_system_does_not_consult_previous_returns(self):
        with patch("server.mart_history.read", side_effect=AssertionError):
            result = self.execute(self.draft("first", "B02"))
        self.assertFalse(result["run"]["issues"])
        self.assertTrue(
            {"etl", "metric", "detail"} <= {s["id"] for s in result["stages"]}
        )
        self.assertFalse(
            any(stage["id"].startswith("past") for stage in result["stages"])
        )
        self.assertIn("未执行历史比对", str(result["events"]))
        with (
            patch("server.mart_history.read", side_effect=AssertionError),
            self.assertRaisesRegex(ValueError, "不读取"),
        ):
            self.call("history", mode="first", source={"id": "ignored"})
        raw = self.draft()
        raw["history"] = {"wire": {"source": {"id": "old"}}}
        with self.assertRaisesRegex(ValueError, "首次"):
            self.call("preview", draft=raw)
        raw.update(history={}, mode="history")
        with self.assertRaisesRegex(ValueError, "每个启用"):
            self.call("preview", draft=raw)

    def test_frozen_receipts_file_hash_and_project_permissions(self):
        result = self.execute(self.draft("history"))
        key = result["run"]["id"]
        for op in ("result", "export", "status", "ticket"):
            with self.subTest(op=op), self.assertRaisesRegex(ValueError, "当前项目"):
                self.call(op, id=key, project="huadong")
        with self.call("export", id=key).stream as stream:
            raw = stream.read()
            book = mapping_excel.read_workbook(
                "审计.xlsx", base64.b64encode(raw).decode()
            )
            self.assertTrue(
                {
                    "沿途取值",
                    "指标差额分解",
                    "逐笔贡献示例",
                    "异常明细",
                    "控制合计",
                    "规则执行",
                    "制度版本",
                    "取数凭据",
                    "指标复算",
                }
                <= {s["name"] for s in book["sheets"]}
            )
            self.assertIn("本次减历史", str(book))
            self.assertIn("000101", str(book))
        with self.call("export", id=key, structured=True).stream as stream:
            receipt = json.load(stream)
            self.assertNotIn(str(self.root), str(receipt))
            self.assertEqual(
                result["run"]["digest"],
                cx.digest([self.project, key, receipt["config"], receipt["results"]]),
            )
        with self.service.db() as db:
            db.execute("UPDATE mart_runs SET digest='changed' WHERE id=?", (key,))
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.call("export", id=key)

    def test_demo_cannot_contaminate_deliverables(self):
        raw = self.call("index")["drafts"][cx.DEMO]
        result = self.execute(raw)
        self.assertEqual(self.service.tasks(self.project), [])
        with self.assertRaisesRegex(ValueError, "演练"):
            self.call("ticket", id=result["run"]["id"])
        live = self.draft()
        live.update(mode="history", history=raw["history"])
        with self.assertRaisesRegex(ValueError, "演练"):
            self.call("preview", draft=live)

    def test_confirmed_issue_is_deduplicated_across_current_batches(self):
        raw = self.draft("history")
        a = self.execute(raw)

        def record(result):
            group = next(t["group"] for t in result["items"] if "000102" in t["key"])
            return self.call(
                "ticket",
                id=result["run"]["id"],
                digest=result["run"]["digest"],
                group=group,
                category="产品问题",
                owner="业务复核",
                confirmed=True,
            )

        linked = record(a)
        self.assertEqual(linked["id"], record(a)["id"])
        raw["scope"]["batch"] = "B02"
        b = self.execute(raw)
        second = record(b)
        self.assertEqual(second["id"], linked["id"])
        self.assertTrue(second["existing"])
        with self.assertRaisesRegex(ValueError, "最新结果"):
            record(a)
        cases = operations.case_list(self.service, dict(project=self.project))
        self.assertEqual(cases["total"], 1)
        ticket = cases["items"][0]
        self.assertEqual(ticket["category"], "产品问题")
        self.assertNotIn("000102", ticket["evidence"])
        self.assertEqual(ticket["retest"], b["run"]["id"])

    def test_versions_and_rule_order_are_reproducible(self):
        raw = self.draft()
        self.assertEqual(self.call("save", draft=raw)["revision"], 1)
        saved = self.call("save", draft=raw)
        self.assertTrue(saved["existing"])
        raw["options"]["allowNegative"] = True
        self.assertEqual(self.call("save", draft=raw)["revision"], 2)
        v1 = self.call("open", id=saved["id"])
        self.assertFalse(v1["options"]["allowNegative"])
        raw["bindings"][0]["fields"] = dict(
            reversed(raw["bindings"][0]["fields"].items())
        )
        raw["bindings"][2]["rules"] = [
            dict(
                id="T01", field="LOAN_BAL", check="decimal", arg="18|2", message="测试"
            )
        ]
        self.assertTrue(
            any(r["message"] == "测试" for r in self.execute(raw)["counts"])
        )
        with self.assertRaises(ValueError):
            self.call("open", id=saved["id"], project="huadong")

    def test_three_independent_contracts_for_mart_report_and_wire(self):
        for active, mode, stage in [
            ({"mart"}, "mart", {"mart"}),
            ({"mart", "report"}, "first", {"mart", "report", "metric"}),
            ({"mart", "wire"}, "first", {"mart", "wire", "detail"}),
        ]:
            raw = self.draft(mode, "B02")
            raw["bindings"] = [
                b
                for v, b in zip(self.profile["views"], raw["bindings"], strict=True)
                if v["layer"] in active
            ]
            if "report" not in active:
                raw["metrics"] = []
            result = self.execute(raw)
            self.assertEqual(stage, {s["id"] for s in result["stages"]})
            self.assertTrue(any("未连接源" in s for s in result["events"]))

    def test_missing_zero_row_organization_is_blocked(self):
        with closing(sqlite3.connect(self.db_file)) as db:
            db.execute("DELETE FROM DEMO_RECORDS WHERE ORG_CODE='002'")
            db.commit()
        result = self.execute(self.draft("first", "B02"))
        self.assertTrue(
            any(i["check"] == "SCOPE.ORG" for r in result["items"] for i in r["issues"])
        )

    def test_matrix_cells_use_declared_unit_original_location_and_period(self):
        self.bounds["orgs"] = ["001"]
        raw = self.draft("history", "B02")
        raw["bindings"] = [b for b in raw["bindings"] if b["id"] != "records"]

        def matrix(day="2026-03-31", unit="万元"):
            data = mapping_excel.write_workbook(
                [
                    dict(
                        name="表一",
                        rows=[
                            [f"报告日：{day}", "机构代码：001", "金额单位：" + unit],
                            ["指标", "CNY", "USD"],
                            ["贷款余额", "24.010075", "0.329000"],
                        ],
                    )
                ]
            )
            doc = self.material(data, "指标矩阵.xlsx")
            return self.historical(
                "report",
                dict(
                    id=doc["id"],
                    method="cells",
                    sheet="表一",
                    pins="LN_BAL CNY B3\nLN_BAL USD C3",
                ),
            )

        raw["history"] = {"report": matrix()}
        self.assertEqual(raw["history"]["report"]["unit"], "万元")
        result = self.execute(raw)
        self.assertEqual(result["metrics"][0]["historyDelta"], "1900.000000")
        self.assertIn("B3", str(result["items"][0]["issues"]))
        raw["history"]["report"]["unit"] = "元"
        with self.assertRaisesRegex(ValueError, "单位"):
            self.call("preview", draft=raw)
        raw["history"]["report"] = matrix("2025-03-31")
        job = self.execute(raw, False)
        self.assertEqual(job["state"], "failed")
        self.assertIn("报告日", job["step"])

    def test_xml_history_checks_declared_count_and_full_columns(self):
        raw = self.draft("history", "B02")
        fields = (
            "DATA_DATE",
            "ORG_ID",
            "LOAN_NO",
            "CURRENCY",
            "LOAN_BAL",
            "RISK_CLASS",
            "PRODUCT",
        )
        data = "".join(
            "<r>"
            + "".join(
                f"<{k}>{v}</{k}>" for k, v in zip(fields, [f.DAY, *r], strict=True)
            )
            + "</r>"
            for r in f.RETURNS
        )

        def source(count):
            doc = self.material(
                f'<F day="{f.DAY}"><N>{count}</N>{data}</F>', "历史报文.xml"
            )
            return self.historical(
                "wire",
                dict(
                    id=doc["id"],
                    method="xml",
                    xml=dict(record="/F/r", day="/F/@day", count="/F/N"),
                ),
            )

        raw["history"]["wire"] = source(7)
        self.assertEqual(self.execute(raw)["run"]["issues"], 4)
        raw["history"]["wire"] = source(6)
        job = self.execute(raw, False)
        self.assertEqual(job["state"], "failed")
        self.assertIn("XML 声明 6 笔，实际明细 7 笔", job["step"])

    def test_rulebook_actual_publication_proof_and_effective_date(self):
        from . import test_rulebooks

        flow = test_rulebooks.Workflow()
        flow.service = self.service
        flow.project = self.project
        scope = dict(
            source=dict(
                kind="paste",
                title="合成采集要求",
                text="第一条 借据号必填。\n第二条 贷款余额不得为负数。",
            ),
            target=dict(
                kind="manual",
                name="贷款明细",
                columns=[
                    ["CONTRACT_NO", "借据号", "CHAR(12)", "Y"],
                    ["END_BAL", "贷款余额", "DECIMAL(18,2)"],
                ],
            ),
        )
        published = flow.op("submit", **flow.confirmed(flow.base(scope)))
        draft = self.draft()
        wire = next(v for v in draft["bindings"] if v["id"] == "records")
        wire["books"] = [flow.pin(published)]
        mapped = next(v for v in draft["bindings"] if v["id"] == "loans")
        pin = self.call("book", view="loans", day=f.DAY, book=flow.pin(published))
        self.assertEqual(
            pin["columnMap"], {"CONTRACT_NO": "LOAN_NO", "END_BAL": "LOAN_BAL"}
        )
        mapped["books"] = [pin]
        with self.assertRaisesRegex(ValueError, "确认制度列"):
            self.call("preview", draft=draft)
        pin["confirmed"] = True
        for field in ("", "LOAN_NO", "EXTERNAL"):
            pin["columnMap"]["END_BAL"] = field
            with self.assertRaisesRegex(ValueError, "物理列"):
                self.call("preview", draft=draft)
        pin["columnMap"]["END_BAL"] = "LOAN_BAL"
        saved = self.call("save", draft=draft)
        reopened = self.call("open", id=saved["id"])
        self.assertEqual(
            next(b for b in reopened["bindings"] if b["id"] == "loans")["books"][0][
                "columnMap"
            ],
            pin["columnMap"],
        )
        mapped_result = self.execute(reopened)
        self.assertEqual(mapped_result["books"], 2)
        target = next(
            i
            for i in mapped_result["counts"]
            if i["logical"] == "END_BAL" and i["field"] == "LOAN_BAL"
        )
        self.assertIn("第二条", target["citation"])
        self.assertEqual(target["checked"], 6)
        mapped["books"] = []
        r = self.execute(draft)
        self.assertEqual(r["books"], 1)
        self.assertTrue(
            any(
                s["failed"]
                and s["field"] == "END_BAL"
                and s["group"] == published["title"]
                for s in r["counts"]
            )
        )
        draft["scope"]["day"] = "2025-12-31"
        with self.assertRaisesRegex(ValueError, "适用期"):
            self.call("preview", draft=draft)
        draft["scope"]["day"] = f.DAY
        wire["books"][0]["digest"] = "fake"
        with self.assertRaisesRegex(ValueError, "校验"):
            self.call("preview", draft=draft)

    def test_immutable_inputs_checked_after_fetch_and_cancellation(self):
        raw = self.draft()

        def mutate(*args):
            with closing(sqlite3.connect(self.db_file)) as db:
                db.execute(
                    "UPDATE DEMO_CREDIT SET OUTSTANDING_FEN='1' WHERE RUN_NO='B01'"
                )
                db.commit()

        with patch.object(mart_compare, "_controls", side_effect=mutate):
            r = self.execute(raw, False)
            self.assertIn("数据库记录已变化", r["step"])
            self.assertEqual(r["state"], "failed")
        first = Event()
        resume = Event()
        read = cx.read

        def delay(*args):
            first.set()
            resume.wait(10)
            return read(*args)

        with patch.object(cx, "read", side_effect=delay):
            pre = self.call("preview", draft=raw)
            job = self.call("run", token=pre["token"], confirmed=True)
            try:
                self.assertTrue(first.wait(5))
                self.assertEqual(self.call("cancel", id=job["id"])["state"], "stopping")
            finally:
                resume.set()
            for _ in range(100):
                r = self.call("status", id=job["id"])
                if r["state"] == "cancelled":
                    break
                time.sleep(0.02)
            self.assertEqual(r["state"], "cancelled")
        self.assertFalse(self.service.tasks(self.project))

    def test_mixed_units_count_and_filtered_report_formulas(self):
        with closing(sqlite3.connect(self.db_file)) as db:
            db.execute("""INSERT INTO DEMO_INDICATORS SELECT RPT_DATE,ORG_ID,BATCH_ID,'COUNT',CURRENCY,
                CASE WHEN CURRENCY='USD' THEN '0' WHEN ORG_ID='001' THEN '2' ELSE '1' END
                FROM DEMO_INDICATORS WHERE BATCH_ID='B02'""")
            db.commit()
        raw = self.draft("first", "B02")
        raw["metrics"].append(
            dict(code="COUNT", method="count", where="product", codes="P2")
        )
        result = self.execute(raw)
        self.assertEqual(result["run"]["issues"], 0)
        counts = [m["expected"] for m in result["metrics"] if m["method"] == "count"]
        self.assertEqual(counts, ["2", "0", "1"])
        raw["metrics"][1]["where"] = "nonexistent"
        with self.assertRaisesRegex(ValueError, "条件列"):
            self.call("preview", draft=raw)

    def test_multiple_sources_aligned_by_key_and_ambiguous_cases(self):
        raw = self.draft("first", "B02")
        with closing(sqlite3.connect(self.db_file)) as db:
            db.execute(
                "UPDATE DEMO_CREDIT SET OUTSTANDING_FEN='12839925' WHERE BILL_NO='000101'"
            )
            db.execute(
                "INSERT INTO DEMO_ONLINE VALUES('2026-03-31','001','B02','000101','CNY','1.00','01','P1')"
            )
            db.commit()
        union = self.execute(raw)
        self.assertEqual(union["run"]["issues"], 1)
        self.assertEqual(union["items"][0]["issues"][0]["check"], "KEY.AMBIGUOUS")
        raw["options"]["combine"] = "sum"
        self.assertEqual(self.execute(raw)["run"]["issues"], 0)
        with closing(sqlite3.connect(self.db_file)) as db:
            db.execute("UPDATE DEMO_ONLINE SET RISK_GRADE='02' WHERE LOAN_ID='000101'")
            db.commit()
        self.assertEqual(
            self.execute(raw)["items"][0]["issues"][0]["check"], "KEY.AMBIGUOUS"
        )

    def test_stamp_serialization_and_no_blanket_rule_coverage(self):
        raw = self.draft("first", "B02")
        raw["bindings"][2]["rules"] = [
            dict(
                id="A",
                check="required_if",
                field="LOAN_NO",
                arg="RISK_CLASS=05",
                message="测试条件",
            )
        ]
        cfg = mart_plan.prepare(self.service, cx.resolve(self.project, "bank"), raw)
        again = copy.deepcopy(cfg)
        again["scope"]["batch"] = "B03"
        self.assertEqual(mart_store.contract(cfg), mart_store.contract(again))
        result = self.execute(raw)
        self.assertTrue(
            any(r["state"] == "待复核" and r["skipped"] for r in result["stages"])
        )
        self.assertTrue(
            any("未触发" in i["reason"] for t in result["items"] for i in t["issues"])
        )
        self.assertTrue(any("未引用" in txt for txt in result["events"]))

    def test_agency_not_in_this_authorization_is_not_a_missing_key(self):
        raw = self.draft("history", "B02")
        raw["scope"]["orgs"] = ["001"]
        failure = self.execute(raw, False)
        self.assertEqual(failure["state"], "failed")
        self.assertIn("机构", failure["step"])
        demo = self.call("index")["drafts"]["practice"]
        demo["scope"]["orgs"] = ["002"]
        run = self.execute(demo)
        self.assertFalse(any("001 / " in item["key"] for item in run["items"]))

    @staticmethod
    def follow(result, i=0):
        return dict(detailKey=result["detailKey"], position=i, cells=result["rows"][i])

    def test_drill_uses_only_a_confirmed_group_and_no_model(self):
        a = team.Principal("a", "测试甲", False, {self.project: "tester"})
        b = team.Principal("b", "测试乙", False, {self.project: "engineer"})
        pre = self.question(person=a)
        result = self.call("query", a, token=pre["token"], confirmed=True)
        follow = self.follow(result)
        with self.assertRaisesRegex(ValueError, "分组"):
            self.call("detailPlan", b, **follow)
        with (
            patch("server.mart_store.time.time", return_value=time.time() + 601),
            self.assertRaisesRegex(ValueError, "过期"),
        ):
            self.call("detailPlan", a, **follow)
        with self.assertRaisesRegex(ValueError, "本人"):
            self.call("query", a, token=result["detailKey"], confirmed=True)
        with (
            patch.object(
                cx, "read", side_effect=AssertionError("preview reads no rows")
            ),
            patch(
                "server.local_model._generate",
                side_effect=AssertionError("never send rows to a model"),
            ),
        ):
            for edits in (
                dict(position=1),
                dict(position=-1),
                dict(position=True),
                dict(position=999),
                dict(cells=["002", *follow["cells"][1:]]),
                dict(cells=[*follow["cells"][:-1], "0"]),
            ):
                with self.subTest(edits=edits), self.assertRaises(ValueError):
                    self.call("detailPlan", a, **(follow | edits))
            child = self.call("detailPlan", a, model=True, view="credit", **follow)
        self.assertEqual(child["view"], "loans")
        self.assertEqual(child["scope"], pre["scope"])
        self.assertEqual(child["plan"]["control"]["count"], 3)
        self.assertEqual(
            child["plan"]["exact"], [["ORG_ID", "001"], ["CURRENCY", "CNY"]]
        )
        with self.assertRaisesRegex(ValueError, "本人"):
            self.call("query", a, token=child["token"], confirmed=False)
        detail = self.call("query", a, token=child["token"], confirmed=True)
        self.assertEqual(
            {row[3] for row in detail["rows"]}, {"000101", "000102", "000204"}
        )
        self.assertNotIn("detailKey", detail)
        self.assertNotIn("000204", json.dumps(self.call("index", a)["logs"]))
        with self.assertRaisesRegex(ValueError, "本人"):
            self.call("query", a, token=child["token"], confirmed=True)

    def test_group_controls_rechecked_before_display(self):
        for text, view, counts in (
            ("按机构统计风险分类空值率", "loans", [1, None]),
            ("风险分类为空有几条", "loans", [1]),
            ("按机构统计产品去重数量", "loans", [4, 2]),
            ("查询重复借据号", "records", [2]),
            ("按币种合计贷款余额", "loans", [5, 1]),
            ("平均贷款余额", "loans", [5, 1]),
            ("按机构和币种统计笔数", "loans", [3, 1, 2]),
            ("统计笔数", "loans", [6]),
            ("按机构查余额大于30000元且产品P1的笔数", "loans", [2]),
            ("按机构和币种汇总指标值", "indicators", [1, 1, 1]),
        ):
            with self.subTest(text=text):
                agg = self.query(text, view)
                self.assertEqual(len(agg["rows"]), len(counts))
                for i, count in enumerate(counts):
                    if count is None:
                        self.assertTrue(agg["unavailable"][i])
                        with self.assertRaises(ValueError):
                            self.call("detailPlan", **self.follow(agg, i))
                        continue
                    pre = self.call("detailPlan", **self.follow(agg, i))
                    rows = self.call("query", token=pre["token"], confirmed=True)
                    self.assertEqual(rows["total"], count)
                    if view == "records":
                        self.assertEqual({r[3] for r in rows["rows"]}, {"000207"})
                    if "风险" in text:
                        self.assertEqual(rows["rows"][0][3], "000204")

    def test_drill_refuses_changed_group_and_deauthorized_endpoint(self):
        first = self.query()
        child = self.call("detailPlan", **self.follow(first))
        with closing(sqlite3.connect(self.db_file)) as db:
            db.execute("UPDATE DEMO_LOANS SET LOAN_BAL='1000' WHERE LOAN_NO='000101'")
            db.commit()
        with self.assertRaisesRegex(ValueError, "原分组"):
            self.call("query", token=child["token"], confirmed=True)
        self.assertEqual(len(self.call("index")["logs"]), 1)
        self.profile["orgs"] = ["001"]
        self.save_config()
        with self.assertRaisesRegex(ValueError, "授权"):
            self.call("detailPlan", **self.follow(first))

    def test_high_volume_drill_does_not_present_partial_details(self):
        self.profile["limit"] = 3
        self.save_config()
        agg = self.query("按机构统计笔数")
        self.assertIn("超过", agg["unavailable"][0])
        with self.assertRaises(ValueError):
            self.call("detailPlan", **self.follow(agg))
        second = self.call("detailPlan", **self.follow(agg, 1))
        rows = self.call("query", token=second["token"], confirmed=True)
        self.assertEqual(rows["total"], 2)
        self.assertNotIn(
            "detailKey",
            self.query("查看前1条明细", scope=dict(self.bounds, orgs=["002"])),
        )

    def test_customer_query_marks_practice_or_snapshot(self):
        data = self.call("index")
        self.assertEqual(data["notice"], "当前为演练或快照")
        bank = next(p for p in data["profiles"] if p["id"] == "bank")
        self.assertTrue(all(v["engine"] == "sqlite" for v in bank["views"]))
        practice = next(p for p in data["profiles"] if p["id"] == cx.DEMO)
        self.assertTrue(practice["demo"])
        with patch.dict(os.environ):
            os.environ.pop("RESOFT_DBX_CONFIG", None)
            bare = self.call("index")
        self.assertEqual([p["id"] for p in bare["profiles"]], [cx.DEMO])
        self.assertEqual(bare["notice"], "当前为演练或快照")
        result = self.execute(bare["drafts"][cx.DEMO])
        self.assertTrue(result["run"]["demo"])
        self.assertEqual(self.service.tasks(self.project), [])
        with self.assertRaisesRegex(ValueError, "演练"):
            self.call(
                "ticket",
                id=result["run"]["id"],
                digest=result["run"]["digest"],
                group="missing",
                confirmed=True,
            )

    def test_practice_project_keeps_exercise_wording(self):
        data = mart.handle(
            self.service, dict(op="index", project="huadong", actor="测试"), None
        )
        self.assertEqual(data["notice"], "")
        self.assertTrue(any(p["demo"] for p in data["profiles"]))

    def test_customer_live_dbx_profile_has_no_fallback_notice(self):
        live = dict(
            id="live",
            demo=False,
            views=[dict(engine="dbx", dialect="oracle")],
        )
        snapshot = dict(
            id="bank",
            demo=False,
            views=[dict(engine="sqlite", dialect="sqlite")],
        )
        practice = dict(id=cx.DEMO, demo=True, views=[dict(engine="fixture")])
        self.assertEqual(cx.query_notice(self.project, [live, practice]), "")
        self.assertEqual(
            cx.query_notice(self.project, [snapshot, practice]),
            "当前为演练或快照",
        )
        self.assertEqual(cx.query_notice("huadong", [practice]), "")
        self.assertTrue(cx.fallback_source(snapshot))
        self.assertTrue(cx.fallback_source(practice))
        self.assertFalse(cx.fallback_source(live))

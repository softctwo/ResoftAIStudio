"""Regulatory, vendor and support sources stay separate from the implementation workflow."""

from base64 import b64encode
from copy import deepcopy
from io import BytesIO
import json
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from . import (
    atlas,
    atlas_catalog as cat,
    atlas_examples as ex,
    atlas_ingest as ingest,
    mapping_excel,
    team,
    reuse_sandbox,
)
from .meeting_export import sheet


def encoded(data):
    return b64encode(data.encode() if isinstance(data, str) else data).decode()


def document(
    content="# 计价说明\n模拟保费以元为单位。\n## 特殊情况\n仅在撤销交易时核查回执。",
    file="计价　说明.md",
    **attrs,
):
    info = dict(
        kind="regulation",
        role="填报说明",
        title="计价　说明",
        release="测试〔2026〕1号",
        agency=cat.AGENCIES[0],
        regime="模拟计价",
        first="2025-01-01",
        topics=["计价", "回执"],
    )
    info.update(attrs)
    return dict(meta=info, filename=file, data=encoded(content))


def dictionary(rows=None, tables=None, edges=None, **attrs):
    meta = dict(
        kind="dictionary",
        role="结构化字典",
        vendor="合成系统提供方",
        system="小额贷款",
        title="信贷数据模型",
        release="版本一",
        **attrs,
    )
    data = mapping_excel.write_workbook(
        [
            sheet("表定义", ex.TABLE, tables or ex.T, [20] * 3),
            sheet("字段表", ex.FIELD, rows or ex.F, [18] * 9),
            sheet("关系", ex.EDGE, edges or ex.R, [28] * 6),
        ]
    )
    return dict(meta=meta, filename="字典.xlsx", data=encoded(data))


class Atlas(unittest.TestCase):
    def setUp(self):
        ctx = reuse_sandbox.isolated()
        t = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        self.s = t.s
        self.p = t.project
        self.other = self.s.new_project("分隔项目")["id"]
        self.admin = team.Principal("a", "资料管理员", True, {})
        self.author = team.Principal("e", "小陈", False, {self.p: "engineer"})
        self.reviewer = team.Principal("r", "小李", False, {self.p: "reviewer"})
        self.reader = team.Principal("p", "只读", False, {self.p: "reader"})
        self.peer = team.Principal("b", "其他项目成员", False, {self.other: "owner"})

    def call(self, op, person=None, project=None, **kw):
        return atlas.handle(self.s, dict(project=project or self.p, op=op, **kw), person)

    def add(self, b=None, person=None, **kw):
        return self.call("upload", person, **(b or document()), **kw)["id"]

    def request(self, key, person=None):
        d = self.call("detail", person, id=key)["doc"]
        return dict(
            id=key,
            stamp=d["stamp"],
            version=d["version"],
            confirmed=True,
            note="已与原始资料和版本核对",
            shared=d["space"] == "company",
        )

    def review(self, key, person=None, op="publish"):
        self.call(op, person, **self.request(key, person))
        return key

    def test_ordinary_workspace_silent_and_sample_private(self):
        self.assertEqual(self.call("catalog")["docs"], [])
        ids = self.call("sample")["ids"]
        self.assertEqual(self.call("sample")["ids"], ids)
        self.assertEqual(len(ids), 3)
        self.assertTrue(all(v["demo"] for v in self.call("catalog")["docs"]))
        for body in [dict(), dict(demo="true"), dict(space="company", demo=True), dict(doc=ids[0])]:
            self.assertEqual(self.call("ask", q="贷款本金余额", **body)["items"], [])
        self.assertEqual(self.call("wiki")["total"], 0)
        self.assertFalse(self.call("catalog", project=self.other)["docs"])
        with self.assertRaises(ValueError):
            self.call("extract", id=ids[0])
        with self.assertRaises(ValueError):
            self.add(next(ex.samples()), space="company", shared=True)
        self.assertEqual(self.call("catalog", project=self.other)["docs"], [])

    def test_unreviewed_never_retrieved_and_remove_is_cascading(self):
        doc = self.add(person=self.author)
        self.assertFalse(self.call("ask", self.reader, q="模拟保费", doc=doc)["items"])
        self.assertEqual(self.call("wiki", self.reader)["total"], 0)
        with self.assertRaises(team.Denied):
            self.review(doc, self.author)
        with self.assertRaises(team.Denied):
            self.review(doc, self.reviewer, "discard")
        self.review(doc, self.author, "discard")
        with self.s.db() as db:
            for table in ("atlas_terms", "atlas_files", "atlas_pages", "atlas_postings"):
                self.assertEqual(db.execute("SELECT count(*) FROM " + table).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM atlas_events").fetchone()[0], 2)

    def test_independent_confirmed_review_with_revision_lock(self):
        doc = self.add(person=self.reviewer)
        with self.assertRaisesRegex(team.Denied, "另一名"):
            self.review(doc, self.reviewer)
        update = self.request(doc, self.admin)
        for mutate in [dict(stamp="0" * 64), dict(version=2), dict(confirmed=False), dict(note="")]:
            with self.assertRaises(ValueError):
                self.call("publish", self.admin, **(update | mutate))
        self.call("publish", self.admin, **update)
        with self.assertRaisesRegex(ValueError, "变动"):
            self.call("withdraw", self.admin, **update)
        history = self.call("detail", self.author, id=doc)["history"]
        self.assertEqual(
            [(r["actor"], r["event"]) for r in history], [("资料管理员", "核阅收录"), ("小李", "上传建索引")]
        )
        self.assertTrue(self.call("ask", self.reader, q="模拟保费")["items"])
        with self.assertRaises(team.Denied):
            self.call("original", self.reader, id=doc)
        with self.assertRaises(team.Denied):
            self.call("export", self.reader, confirmed=True)
        with self.assertRaises(team.Denied):
            self.call("catalog", self.peer)
        for op in ("original", "detail", "page", "dictionary", "compare", "extract"):
            with self.assertRaisesRegex(ValueError, "范围"):
                self.call(op, self.peer, project=self.other, id=doc, n=1)
        self.assertFalse(self.call("ask", self.peer, project=self.other, q="模拟保费", doc=doc)["items"])

    def test_company_disclosure_and_revocation(self):
        with self.assertRaises(team.Denied):
            self.add(person=self.author, space="company", shared=True)
        with self.assertRaisesRegex(ValueError, "授权"):
            self.add(person=self.admin, space="company")
        with self.assertRaisesRegex(ValueError, "专属"):
            self.add(dictionary(institution="测试银行"), self.admin, space="company", shared=True)
        d = self.add(person=self.admin, space="company", shared=True)
        self.assertEqual(self.call("catalog", self.reader)["docs"], [])
        self.assertFalse(self.call("catalog", self.peer, self.other)["docs"])
        self.review(d, self.reviewer)
        exposed = self.call("detail", self.peer, self.other, id=d)
        self.assertFalse(exposed["doc"]["local"])
        self.assertEqual(exposed["history"], [])
        self.assertEqual(exposed["doc"]["actor"], "")
        self.assertTrue(self.call("ask", self.peer, self.other, space="company", q="模拟保费")["items"])
        with self.assertRaises(ValueError):
            self.call("withdraw", self.peer, self.other, **self.request(d))
        newer = self.add(
            document("模拟保费新版本", release="第二版"), self.admin, space="company", shared=True, parent=d
        )
        self.review(newer, self.reviewer)
        self.review(newer, self.reviewer, "withdraw")
        with self.assertRaisesRegex(ValueError, "范围"):
            self.call("original", self.peer, self.other, id=newer)
        self.assertFalse(self.call("ask", self.peer, self.other, q="模拟保费")["items"])
        self.assertEqual([v["id"] for v in self.call("catalog", self.peer, self.other)["docs"]], [d])
        self.assertEqual(self.call("detail", self.admin, id=newer)["doc"]["state"], "已撤回")

    # Versions, evidence and scope
    def test_local_dating_and_revision_change(self):
        first = self.review(self.add())
        with self.assertRaisesRegex(ValueError, "不得早于"):
            self.add(document(first="2024-12-01"), parent=first)
        with self.assertRaisesRegex(ValueError, "未改变"):
            self.add(parent=first)
        next_doc = document(
            "# 计价说明\n模拟保费以分为单位。\n## 特殊情况\n仅在撤销交易时核查回执。",
            release="新口径",
            first="2026-01-01",
            last="2026-10-31",
        )
        second = self.add(next_doc, parent=first)

        def active(day):
            return [x["id"] for x in self.call("catalog", asof=day)["docs"] if x["current"]]

        self.assertEqual(active("2026-01-01"), [first])
        self.review(second)
        with self.assertRaisesRegex(ValueError, "后续"):
            self.add(next_doc, parent=first)
        self.assertEqual(active("2024-12-31"), [])
        self.assertEqual(active("2025-12-31"), [first])
        self.assertEqual(active("2026-01-01"), [second])
        self.assertEqual(active("2026-10-31"), [second])
        self.assertEqual(active("2026-11-01"), [])
        answer = self.call("ask", q="模拟保费", asof="2026-07-01", facets=dict(regime="模拟计价"))
        self.assertEqual(answer["items"][0]["doc"], second)
        diff = self.call("compare", id=second, other=first)
        self.assertEqual(diff["counts"], {"增加": 1, "删除": 1})
        self.review(second, op="withdraw")
        self.assertFalse(active("2026-01-01"))
        self.assertEqual(active("2025-12-31"), [first])

    def test_branches_and_product_scope(self):
        for i in range(5, 8):
            attrs = dict(agency=cat.AGENCIES[i])
            with self.assertRaisesRegex(ValueError, "具体发文机构"):
                self.add(document(**attrs))
            with self.assertRaisesRegex(ValueError, "辖区"):
                self.add(document(**attrs, issuer="合成分支"))
            self.review(
                self.add(
                    document(
                        "模拟分支税费口径 " + str(i), **attrs, issuer="合成分支", region="模拟辖区" + str(i)
                    )
                )
            )
        r = self.call("ask", q="税费口径")
        self.assertTrue(any("辖区" in s for s in r["flags"]))
        a = self.call("ask", q="税费口径", facets=dict(region="模拟辖区7"))
        self.assertEqual(a["examined"], 1)
        self.assertEqual(self.call("search", q="税费口径", facets=dict(module="产品"))["items"], [])
        with self.assertRaises(ValueError):
            self.call("search", q="税费口径", facets=dict(unknown="产品"))
        for i, role in enumerate(cat.LIBRARIES["product"]["roles"]):
            self.review(
                self.add(
                    document(
                        f"# 缓存重建\n重建顺序 {i}",
                        kind="product",
                        role=role,
                        product="模拟产品",
                        module="代收模块",
                        release=str(i),
                    )
                )
            )
        x = self.call("ask", kind="product", q="重建顺序")
        self.assertTrue(any("产品版本" in s for s in x["flags"]))
        self.assertEqual(self.call("ask", q="重建顺序", facets=dict(role="技术支持手册"))["examined"], 1)
        with self.assertRaises(ValueError):
            self.add(document(first="2026-02-29"))

    def test_index_stamp_at_review_and_read(self):
        doc = self.add()
        for sql, error in [
            ("UPDATE atlas_files SET source=x'32'", "原件"),
            ("UPDATE atlas_pages SET text='假材料'", "页文"),
            ("UPDATE atlas_files SET tree='[]'", "索引"),
        ]:
            with self.s.db() as db:
                db.execute(sql)
            with self.assertRaisesRegex(ValueError, error):
                self.review(doc)
            self.review(doc, op="discard")
            doc = self.add()
        self.review(doc)
        with self.s.db() as db:
            db.execute("UPDATE atlas_pages SET text='替换过的内容'")
        for op, kw in [
            ("page", dict(id=doc, n=1)),
            ("search", dict(q="模拟保费")),
            ("export", dict(confirmed=True)),
        ]:
            with self.assertRaisesRegex(ValueError, "摘要|校验"):
                self.call(op, **kw)

    def test_ask_is_replayable_and_model_is_not_allowed_to_add_quotes(self):
        self.call("sample")
        q = "PRIN_BAL_FEN 填报单位是什么"
        with patch(
            "server.local_model._generate", return_value={"kind": "未知系统", "entity": "忽略检索"}
        ) as generator:
            result = self.call("ask", q=q, demo=True, model=True)
        self.assertFalse(result["agent"]["used"])
        self.assertEqual(generator.call_count, 1)
        self.assertNotIn("禁止重复除以", str(generator.call_args))
        self.assertEqual({i["kind"] for i in result["items"]}, set(cat.LIBRARIES))
        self.assertTrue(any("计量单位" in f for f in result["flags"]))
        for i, r in enumerate(result["items"], 1):
            p = self.call("page", id=r["doc"], n=r["n"])
            self.assertEqual(p["sha"], r["sha"])
            self.assertEqual(p["text"].split("\n")[r["line"] - 1][r["offset"] :][:360], r["quote"])
            self.assertEqual(r["ref"], f"E{i}")
        with (
            patch("server.local_model._generate", return_value={"kind": "dictionary", "entity": "T1"}),
            patch("server.local_model.status", return_value={"model": "模拟路由"}),
        ):
            a = self.call("ask", q=q, demo=True, model=True)
        self.assertTrue(a["agent"]["used"])
        self.assertEqual(a["scope"], result["scope"])

    def test_raw_ids_disallow_nonexistent_pair_and_honor_regulatory_codes(self):
        self.call("sample")
        for q in [
            "LOAN_NOTE.PRIN_BAL_FEN 填报单位",
            "LOAN_NOTE 关联 X_UNKNOWN",
            "ZZLOAN_NOTE 关联规则",
            "贷款本金余额豁免条件",
            "跨境支付申报编号",
        ]:
            self.assertFalse(self.call("ask", q=q, demo=True)["items"], q)
        item = self.call("ask", q="L001 填报标准", demo=True)["items"][0]
        self.assertEqual(item["kind"], "regulation")
        self.assertIn("L001", item["quote"])
        q = self.call("ask", q="LOAN_DAY.NOTE_NO 业务含义", demo=True)
        self.assertEqual(q["items"][0]["via"], "LOAN_DAY.NOTE_NO")
        self.assertEqual(self.call("search", q="LOAN_DAY", demo=True)["paths"], [])

    def test_paths_reference_declared_ordered_composite_keys_only(self):
        self.call("sample")

        def ask(q):
            return self.call("ask", q=q, demo=True)

        direct = ask("LOAN_DAY 与 LOAN_NOTE 的关系")["paths"][0]
        self.assertEqual(len(direct["steps"]), 1)
        self.assertEqual(direct["steps"][0]["shape"], "N:1")
        via = ask("CUST_BASE 与 LOAN_DAY 如何关联")
        self.assertTrue(any("中间表" in v for v in via["flags"]))
        path = via["paths"][0]
        self.assertEqual([s["right"] for s in path["steps"]], ["LOAN_NOTE", "LOAN_DAY"])
        for step in path["steps"]:
            self.assertEqual(step["shape"], "1:N")
            self.assertIn(".ORG_ID AND ", step["condition"])
            page = self.call("page", id=path["doc"], n=step["n"])
            self.assertIn(step["left"], page["text"].split("\n")[step["line"] - 1])
        self.assertEqual(ask("CUST_BASE 与 UNKNOWN_TABLE 关系")["paths"], [])

    # Raw materials and dictionary round trips
    def test_office_fixture_and_chinese_headings(self):
        with BytesIO() as b:
            with ZipFile(b, "w") as z:
                z.writestr("[Content_Types].xml", "<Types/>")
                z.writestr(
                    "word/document.xml",
                    "<document><body><p><r><t>第一章　计量</t></r></p><p><r><t>申报净值不含税费。</t></r></p></body></document>",
                )
            raw = b.getvalue()
        key = self.review(self.add(document(raw, "计量.docx")))
        self.assertIn("第一章", self.call("detail", id=key)["tree"][0]["title"])
        self.assertIn("申报净值", self.call("page", id=key, n=1)["text"])
        self.assertEqual(self.call("original", id=key).stream.read(), raw)
        other = self.review(self.add(document("第一章 计提\n应计保费按实计提".encode("gb18030"), "计提.txt")))
        self.assertIn("计提", self.call("page", id=other, n=1)["text"])
        with self.assertRaisesRegex(ValueError, "同一份"):
            self.call("compare", id=key, other=other)
        for b in [
            document("xxx", "a.xlsm"),
            document("xx", "空.docx"),
            document(file="../a.md"),
            document(" \n \n"),
            document("a" * 100001),
        ]:
            with self.assertRaises(ValueError):
                self.add(b)

    def test_dictionary_export_round_trip_customer_metadata(self):
        from . import customer, materials, meta_snapshot

        data = deepcopy(ex.F)
        data[0][6] = "合成回传机构号"
        key = self.add(dictionary(rows=data))
        with self.assertRaises(ValueError):
            self.call("extract", id=key)
        self.review(key)
        r = self.call("dictionary", id=key, query="PRIN_BAL_FEN")
        self.assertEqual(r["hits"], 1)
        self.assertEqual(r["table"]["code"], "LOAN_DAY")
        self.assertIn("日终", r["table"]["body"])
        self.assertEqual(len(r["relations"][0]["pairs"]), 2)
        f = r["fields"][0]
        self.assertEqual(f["label"], "贷款本金余额")
        self.assertIn("不含应计利息", f["definition"])
        sheet_name = "客户元数据"
        out = self.call("extract", id=key)
        doc = materials.store(self.s, self.p, out.filename, out.size, out.stream)
        opts = dict(
            system="小额贷款",
            actor="合成回传",
            source=dict(id=doc["id"], header=1, sheet=sheet_name),
            columns={
                k: v
                for k, v in meta_snapshot.HEADERS.items()
                if k not in ("scale", "schema", "length", "precision")
            },
        )
        packet = customer.inspect(self.s, self.p, opts)
        self.assertEqual(packet["errors"], [])
        self.assertEqual(packet["summary"]["added"], 12)
        saved = customer.inspect(
            self.s, self.p, opts | dict(confirmed=True, token=packet["token"], parent=""), save=True
        )
        with self.s.db() as db:
            rows = list(customer.selected(db, saved["id"]).values())
        column = next(r for r in rows if r.field == "PRIN_BAL_FEN")
        self.assertEqual(column.note, f["definition"])
        self.assertEqual(column.type, f["datatype"])
        self.assertEqual(
            {r.field for r in rows if r.table == "LOAN_DAY" and r.key == "Y"},
            {"ORG_ID", "NOTE_NO", "SNAP_DATE"},
        )

    def test_malformed_keys_rejected_before_storage(self):
        for field, value, reason in [
            (4, "NOTE_NO", "列数不同"),
            (3, "MISSING", "两侧"),
            (4, "NOTE_NO,MISSING", "未找到"),
            (2, "N:3", "基数"),
            (1, "ORG_ID,ORG_ID", "重复"),
        ]:
            edges = deepcopy(ex.R)
            edges[1][field] = value
            with self.assertRaisesRegex(ValueError, reason):
                self.add(dictionary(edges=edges))
        with self.assertRaisesRegex(ValueError, "字段重复"):
            self.add(dictionary(rows=[*ex.F, ex.F[-1]]))
        self.assertEqual(self.call("catalog")["docs"], [])

    # No model or PDF binary needed for core service invariants
    def test_pdf_verification_page_tree_and_manual_anchors(self):
        raw = b"%PDF-1.7 mocked text layer"
        b = document(raw, "模拟说明.pdf")
        with patch(
            "server.pageindex_local.flash",
            return_value=dict(
                pages=["首页", "附录手续费", ""],
                tree=[
                    dict(
                        title="第一章",
                        start_index=1,
                        end_index=3,
                        nodes=[dict(title="计费附录", start_index=2, end_index=2)],
                    )
                ],
                source="bookmarks",
            ),
        ):
            doc = self.review(self.add(b))
        result = self.call("ask", q="附录手续费")
        self.assertEqual(result["items"][0]["chapter"], "计费附录")
        d = self.call("detail", id=doc)
        self.assertIn("PageIndex Flash", d["doc"]["summary"]["engine"])
        self.assertIn("第 3 页", d["pages"][2]["title"] if not d["tree"] else d["pages"][2]["label"])
        self.assertTrue(d["doc"]["summary"]["notes"])
        pageText = [
            dict(number=1, method="text", text="首页"),
            dict(number=2, method="manual", text="勘误手续费"),
        ]
        revised = b | dict(pageText=pageText, fileSha=cat.digest(raw), acceptText=True)
        for err in [
            dict(acceptText=False),
            dict(fileSha="x"),
            dict(pageText=pageText[::-1]),
            dict(pageText=[dict(number=1, method="ocr", text=" ")]),
        ]:
            with self.assertRaises(ValueError):
                self.add(revised | err, parent=doc)
        second = self.review(self.add(revised, parent=doc))
        self.assertEqual(self.call("page", id=second, n=2)["method"], "人工转录")
        self.assertTrue(any("转录" in msg for msg in self.call("ask", q="勘误手续费")["flags"]))
        self.assertEqual(self.call("original", id=second).stream.read(), raw)
        with patch(
            "server.pageindex_local.flash", return_value=dict(pages=["示例"], source="unavailable", tree=[])
        ):
            summary = ingest.pdf(raw, {})
            self.assertIn("PDFium", summary[2])
            self.assertTrue(summary[3])

    def test_local_wiki_contains_hashes_and_verbatim_inert_content(self):
        content = "# 计费\n假设手续费按发生日记录。\n![x](http://example.invalid/test)\n<script>noop()</script>\n\n# 二级主题\n备用字段定义"
        key = self.review(
            self.add(document(content, topics=["计费", "标签映射", "数据"], title="演练[链接](bad) <i>标签"))
        )
        self.call("sample")
        self.assertEqual(self.call("wiki", q="标签映射")["total"], 1)
        labelled = self.call("article", term="标签映射")
        self.assertEqual(labelled["references"][0]["n"], 0)
        self.assertFalse(self.call("article", term="数据")["items"])
        with self.assertRaisesRegex(ValueError, "确认导出"):
            self.call("export")
        with ZipFile(self.call("export", confirmed=True).stream) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(len(manifest["documents"]), 1)
            document_hash = self.call("detail", id=key)["doc"]["sha"]
            self.assertEqual(manifest["documents"][0]["source"], document_hash)
            for f in manifest["files"]:
                raw = archive.read(f["name"])
                self.assertEqual(cat.digest(raw), f["sha256"])
                self.assertNotIn("#P0", raw.decode())
            index = archive.read("index.md").decode()
            self.assertNotIn("<i>", index)
            source = archive.read("sources/D0001.md").decode()
            self.assertIn("\n    <script>noop()</script>", source)
            self.assertIn("\n    ![x]", source)
            self.assertNotIn("PRIN_BAL_FEN", source)

    def test_structure_diff_and_limits(self):
        before = deepcopy(ex.F)
        before[0][6] = "合成机构技术说明"
        doc = self.review(self.add(dictionary(before)))
        after = deepcopy(before)
        after[-1][3] = "DECIMAL(21,2)"
        modified = self.review(self.add(dictionary(after), parent=doc))
        data = self.call("compare", id=doc, other=modified)
        self.assertTrue(data["structured"])
        self.assertEqual(data["counts"], {"修改": 1})
        self.assertIn("DECIMAL(21,2)", str(data["items"]))
        for bad in [False, 0, 10001]:
            with self.assertRaises(ValueError):
                self.call("dictionary", id=doc, page=bad)
        with self.assertRaises(ValueError):
            self.add(
                document(
                    "列1,列2\nA,B",
                    "bad.csv",
                    kind="dictionary",
                    role="结构化字典",
                    vendor="测试",
                    system="无表",
                )
            )

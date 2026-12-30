"""PDF capture stores a reviewed text index, not arbitrary file bytes or editable provenance claims."""

import hashlib
import json
import tempfile
import unittest
import time
from zipfile import ZipFile
from . import workbench, notice_pages, requirements


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def notice(texts):
    document = "\n".join(texts)
    return dict(
        name="演练.pdf",
        total=8,
        confirmed=True,
        sha=digest("synthetic-pdf"),
        textSha=digest(document),
        pages=[
            dict(
                number=i * 2 + 2,
                method="text" if not i else "ocr",
                lines=len(x.splitlines()),
                edited=bool(i),
                sha=digest(x),
            )
            for i, x in enumerate(texts)
        ],
    )


class Pages(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.s = workbench.Workbench(temp.name)
        self.addCleanup(self.s.workers.shutdown)
        self.p = self.s.new_project("发文测试")["id"]
        self.q = self.s.new_project("其他项目")["id"]
        self.parts = [
            "核对说明\n第一条 余额按人民币元。不得为空。",
            "第二条 机构代码必须有效。\n第三条 按月报送。",
        ]
        self.doc = "\n".join(self.parts)
        self.info = notice(self.parts)

    def submit(self, raw=None, kind="policy", **fields):
        payload = (
            dict(document=self.doc, mapping="", dictionary="")
            if kind == "policy"
            else dict(data="id,a\n1,2", rules="id,field,check,arg,message\nA,a,required,,必填")
        )
        return self.s.submit(
            dict(
                title="合成发文",
                project=self.p,
                jobs=[
                    dict(kind=kind, payload=payload, pdfSource=self.info if raw is None else raw, **fields)
                ],
            )
        )[0]

    def result(self, key):
        for _ in range(200):
            t = self.s.task(key, self.p)
            if t["status"] != "running":
                self.assertIn(t["status"], ("waiting", "done"), t["summary"])
                return t
            time.sleep(0.01)
        self.fail("发文任务超时")

    def register(self, op, **data):
        return requirements.handle(
            self.s, dict(op=op, project=self.p, actor="核对人员", confirmed=True) | data
        )

    def test_multi_page_splits_and_roundtrip_to_requirement_and_excel(self):
        task = self.result(self.submit())
        self.assertIn("PDF 页码索引", task["result"]["content"])
        self.assertEqual([c["pdf"]["number"] for c in task["result"]["clauses"]], [2, 2, 2, 4, 4])
        pages = task["pdfSource"]["pages"]
        self.assertEqual([r["start"] for r in pages], [1, 3])
        doc = self.register("index")["items"][0]
        reqs = self.register("matrix", asset=doc["id"])["items"]
        self.assertEqual([r["pdf"]["line"] for r in reqs], [1, 2, 2, 1, 2])
        self.assertEqual(reqs[-1]["pdf"]["method"], "ocr")
        with self.register("export", asset=doc["id"]).stream as f, ZipFile(f) as z:
            xml = z.read("xl/worksheets/sheet3.xml").decode()
            self.assertIn("本机识别", xml)
            self.assertIn("演练.pdf", xml)
            self.assertIn(self.info["sha"], xml)
        with self.s.db() as db:
            self.assertIsNone(notice_pages.read(db, self.q, task["id"]))
        later = self.result(self.submit(task["pdfSource"]))
        self.assertNotEqual(later["id"], task["id"])
        self.assertEqual(self.register("index")["items"][0]["id"], doc["id"])
        self.assertEqual(self.register("matrix", asset=doc["id"])["items"][0]["pdf"]["task"], task["id"])

    def test_malformed_manifests_do_not_create_or_cross_reference_tasks(self):
        a, b = self.info["pages"]
        for updates in [
            dict(total=0),
            dict(total=1001),
            dict(name="../test.pdf"),
            dict(name="x.docx"),
            dict(confirmed=1),
            dict(sha="broken"),
            dict(textSha=digest("edited")),
            dict(pages=[a]),
            dict(pages=[a, a]),
            dict(pages=[a, b | dict(number=1)]),
            dict(pages=[a, b | dict(number=9)]),
            dict(pages=[a, b | dict(lines=1)]),
            dict(pages=[a | dict(edited="x"), b]),
            dict(pages=[a, b | dict(method=["ocr"])]),
            dict(pages=[a | dict(sha=b["sha"]), b]),
        ]:
            with self.assertRaises(ValueError):
                self.submit(self.info | updates)
        with self.assertRaises(ValueError):
            self.submit(kind="test")
        self.assertFalse(self.s.tasks(self.p))

    def test_only_exact_task_references_inherit_verified_page_boundaries(self):
        original = self.result(self.submit())
        link = dict(document=dict(kind="task", field="document", id=original["id"]))

        def follow(project, text):
            job = dict(kind="policy", assets=link, payload=dict(mapping="", dictionary="", document=text))
            return self.s.submit(dict(title="复用原文", project=project, jobs=[job]))[0]

        reused = self.result(follow(self.p, self.doc))
        self.assertEqual(reused["pdfSource"], original["pdfSource"])
        self.assertEqual(reused["result"]["clauses"][3]["pdf"]["number"], 4)
        with self.assertRaises(ValueError):
            follow(self.p, self.doc + "。")
        with self.assertRaises(ValueError):
            follow(self.q, self.doc)
        with self.assertRaises(ValueError):
            self.submit(assets=link)

    def test_line_break_and_limit_checks(self):
        for text in ["测试\r\n下一条", "\n缩进", "文本 \n", "行\u2028行", "x" * 50001]:
            with self.assertRaises(ValueError):
                notice_pages.normalize(notice([text]), text)
        obj = notice_pages.normalize(self.info | dict(data="unwanted", path="/fake/path"), self.doc)
        self.assertNotIn("data", obj)
        self.assertNotIn("path", obj)

    def slice_notice(self, texts, numbers):
        document = "\n".join(texts)
        return document, dict(
            name="演练.pdf",
            total=8,
            confirmed=True,
            sha=digest("synthetic-pdf"),
            textSha=digest(document),
            pages=[
                dict(
                    number=number,
                    method="text",
                    lines=len(text.splitlines()),
                    edited=False,
                    sha=digest(text),
                )
                for number, text in zip(numbers, texts)
            ],
        )

    def test_resume_slice_merges_same_original_and_keeps_page_audit(self):
        first = self.result(self.submit())
        with self.s.db() as db:
            cover = notice_pages.coverage(db, self.p, self.info["sha"])
        self.assertEqual(cover["covered"], [2, 4])
        self.assertEqual(cover["remaining"], [1, 3, 5, 6, 7, 8])
        self.assertEqual(cover["slices"][0]["pages"], [2, 4])
        extra = "第四条 合成续页只作演练。"
        document, raw = self.slice_notice([extra], [6])
        later = self.result(
            self.s.submit(
                dict(
                    title="续做发文",
                    project=self.p,
                    jobs=[
                        dict(
                            kind="policy",
                            payload=dict(document=document, mapping="", dictionary=""),
                            pdfSource=raw,
                        )
                    ],
                )
            )[0]
        )
        self.assertEqual(later["pdfSource"]["pages"][0]["number"], 6)
        with self.s.db() as db:
            cover = notice_pages.coverage(db, self.p, self.info["sha"])
            audits = notice_pages.audits(db, self.p, self.info["sha"])
        self.assertEqual(cover["covered"], [2, 4, 6])
        self.assertNotIn(6, cover["remaining"])
        self.assertEqual([row["pages"] for row in audits], [[2, 4], [6]])
        self.assertEqual(audits[0]["skipped"], [1, 3, 5, 6, 7, 8])
        self.assertEqual(first["pdfSource"]["sha"], later["pdfSource"]["sha"])

    def test_missing_page_or_hash_mismatch_blocks_citation(self):
        task = self.result(self.submit())
        mark = task["result"]["clauses"][0]["pdf"]
        with self.s.db() as db:
            notice_pages.cite(db, self.p, mark)
            with self.assertRaises(ValueError) as missing:
                notice_pages.cite(db, self.p, mark | dict(number=3))
            self.assertIn("缺页", str(missing.exception))
            with self.assertRaises(ValueError) as hashed:
                notice_pages.cite(db, self.p, mark | dict(sha=digest("other-synthetic-pdf")))
            self.assertIn("摘要", str(hashed.exception))
        req = self.register("matrix", asset=self.register("index")["items"][0]["id"])["items"][0]
        with self.s.db() as db:
            db.execute(
                "UPDATE notice_sources SET sha=?, manifest=? WHERE task=?",
                (
                    digest("tampered-synthetic-pdf"),
                    json.dumps(
                        task["pdfSource"] | dict(sha=digest("tampered-synthetic-pdf")),
                        ensure_ascii=False,
                    ),
                    task["id"],
                ),
            )
        with self.assertRaises(ValueError) as blocked:
            self.register("detail", id=req["id"])
        self.assertTrue("缺页" in str(blocked.exception) or "摘要" in str(blocked.exception))

    def test_resume_rejects_total_or_page_text_mismatch(self):
        self.result(self.submit())
        document, raw = self.slice_notice(["第四条 合成续页只作演练。"], [6])
        with self.assertRaises(ValueError):
            self.s.submit(
                dict(
                    title="页数不符",
                    project=self.p,
                    jobs=[
                        dict(
                            kind="policy",
                            payload=dict(document=document, mapping="", dictionary=""),
                            pdfSource=raw | dict(total=9),
                        )
                    ],
                )
            )
        changed, altered = self.slice_notice(["核对说明\n第一条 余额改按万元统计。"], [2])
        with self.assertRaises(ValueError) as conflict:
            self.s.submit(
                dict(
                    title="同页改写",
                    project=self.p,
                    jobs=[
                        dict(
                            kind="policy",
                            payload=dict(document=changed, mapping="", dictionary=""),
                            pdfSource=altered,
                        )
                    ],
                )
            )
        self.assertIn("不一致", str(conflict.exception))

    def test_legacy_sources_keep_archived_pages_when_resuming(self):
        self.result(self.submit())
        with self.s.db() as db:
            db.execute("DELETE FROM notice_files WHERE project=?", (self.p,))
            db.execute("DELETE FROM notice_slice_audits WHERE project=?", (self.p,))
            cover = notice_pages.coverage(db, self.p, self.info["sha"])
            listed = notice_pages.files(db, self.p)
        self.assertEqual(cover["covered"], [2, 4])
        self.assertEqual(listed[0]["covered"], [2, 4])
        extra = "第四条 合成续页只作演练。"
        document, raw = self.slice_notice([extra], [6])
        self.result(
            self.s.submit(
                dict(
                    title="旧档续做",
                    project=self.p,
                    jobs=[
                        dict(
                            kind="policy",
                            payload=dict(document=document, mapping="", dictionary=""),
                            pdfSource=raw,
                        )
                    ],
                )
            )[0]
        )
        with self.s.db() as db:
            cover = notice_pages.coverage(db, self.p, self.info["sha"])
        self.assertEqual(cover["covered"], [2, 4, 6])
        self.assertNotIn(2, cover["remaining"])

    def test_failed_analysis_keeps_pages_resumable(self):
        mapping = "source,target,type,transform,sourceTable,targetTable\ncust_id,client_code,TEXT,COPY,CORE,RPT"
        key = self.s.submit(
            dict(
                title="缺字典失败",
                project=self.p,
                jobs=[
                    dict(
                        kind="policy",
                        payload=dict(document=self.doc, mapping=mapping, dictionary=""),
                        pdfSource=self.info,
                    )
                ],
            )
        )[0]
        task = self.s.task(key, self.p)
        for _ in range(200):
            if task["status"] != "running":
                break
            time.sleep(0.01)
            task = self.s.task(key, self.p)
        self.assertEqual(task["status"], "failed")
        with self.s.db() as db:
            cover = notice_pages.coverage(db, self.p, self.info["sha"])
            audits = notice_pages.audits(db, self.p, self.info["sha"])
        self.assertEqual(cover["covered"], [])
        self.assertEqual(cover["remaining"], [1, 2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(audits[0]["pages"], [2, 4])
        retry = self.result(self.submit())
        self.assertIn(retry["status"], ("waiting", "done"))
        with self.s.db() as db:
            cover = notice_pages.coverage(db, self.p, self.info["sha"])
        self.assertEqual(cover["covered"], [2, 4])

    def test_legacy_conflicting_slices_block_citation(self):
        task = self.result(self.submit())
        changed = "核对说明\n第一条 余额改按万元统计。不得为空。"
        document = changed + "\n" + self.parts[1]
        altered = self.info | dict(
            textSha=digest(document),
            pages=[
                dict(number=2, method="text", lines=2, edited=False, sha=digest(changed)),
                self.info["pages"][1],
            ],
        )
        with self.s.db() as db:
            db.execute("DELETE FROM notice_files WHERE project=?", (self.p,))
            db.execute(
                """INSERT INTO tasks(id,project,batch,kind,title,created,status,prompt,payload)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    "legacy-conflict",
                    self.p,
                    "legacy",
                    "policy",
                    "旧冲突切片",
                    1,
                    "done",
                    "",
                    json.dumps(dict(document=document, mapping="", dictionary="")),
                ),
            )
            db.execute(
                "INSERT INTO notice_sources VALUES(?,?,?,?,?)",
                (
                    "legacy-conflict",
                    self.p,
                    altered["sha"],
                    altered["textSha"],
                    json.dumps(altered, ensure_ascii=False),
                ),
            )
            cover = notice_pages.coverage(db, self.p, self.info["sha"])
            with self.assertRaises(ValueError) as blocked:
                notice_pages.cite(db, self.p, task["result"]["clauses"][0]["pdf"])
        self.assertEqual(cover["covered"], [])
        self.assertIn("不一致", str(blocked.exception))

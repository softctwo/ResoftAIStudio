"""PDF capture stores a reviewed text index, not arbitrary file bytes or editable provenance claims."""

import hashlib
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

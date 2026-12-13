"""Build bounded local chapter trees and line-addressable evidence from office documents and PDFs."""

from __future__ import annotations
import base64
import binascii
import re

from . import atlas_dictionary, mapping_excel, office, pageindex_local
from .atlas_catalog import digest, norm, visible
from .workbench import checked

FILES = {"pdf": 16, "xlsx": 16, "csv": 16, "txt": 8, "md": 8, "docx": 2}
CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]")
TOOLS = {"hybrid": "书签与版式", "detected": "版式识别", "bookmarks": "PDF 书签", "pages": "逐页索引"}
HEADING = re.compile(
    r"^(?:第[一二三四五六七八九十百千零〇0-9]+([编篇章节条])|([一二三四五六七八九十]+)、|（[一二三四五六七八九十]+）|([0-9]+(?:\.[0-9]+){0,5})[.、 \t]+|附[件录表][一二三四五六0-9]*)"
)


def load(body):
    filename = checked(body.get("filename"), 180)
    ext = filename.rpartition(".")[-1].lower()
    if not filename or not visible(filename) or any(c in filename for c in "/\\") or ext not in FILES:
        raise ValueError("请上传 PDF、DOCX、XLSX、CSV、TXT 或 Markdown 原件")
    text = body.get("data")
    if not isinstance(text, str) or not text or len(text) > 24_000_000:
        raise ValueError("请上传非空原件")
    try:
        raw = base64.b64decode(text, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("请重新选择原件") from None
    if not raw or len(raw) > FILES[ext] << 20:
        raise ValueError(f"{ext.upper()} 文件请控制在 {FILES[ext]} MiB 以内")
    return filename, ext, raw


def page(n, title, label, text, method):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if CONTROLS.search(text):
        raise ValueError("原文含非法控制字符，请核实 " + label)
    return dict(n=n, title=title[:180], label=label, text=text, method=method, sha=digest(text))


def node(title, depth, start, end):
    return dict(title=title.strip()[:180] or f"第 {start} 页", depth=depth, start=start, end=end)


def heading(text):
    v = text.strip()
    if len(v) > 110:
        return None
    tag = re.fullmatch(r"(#{1,6})\s+(.+)", v)
    if tag:
        return len(tag[1]) - 1, tag[2]
    m = HEADING.match(v)
    if not m:
        return None
    if m[1]:
        depth = {"编": 0, "篇": 0, "章": 0, "节": 1, "条": 2}[m[1]]
    elif m[3]:
        depth = m[3].count(".")
    else:
        depth = 1 if v.startswith("（") else 0
    return depth, v


def article(text, mode):
    if not text.strip() or len(text) > 2_000_000:
        raise ValueError("请提供非空正文，单份最多 200 万字")
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n")
    pages = []
    tree = []
    buf = []
    start = 1
    length = 0
    title = "正文"

    def finish(end):
        if not any(s.strip() for s in buf):
            return
        caption = f"文本行 {start}–{end}"
        pages.append(page(len(pages) + 1, title, caption, "\n".join(buf), mode))

    for i, line in enumerate(text.split("\n"), 1):
        h = heading(line)
        if h or length + len(line) > 4000 or len(buf) >= 70:
            finish(i - 1)
            buf.clear()
            length = 0
            start = i
        if h:
            level, title = h
            if not tree and pages:
                tree.append(node("前言", 0, 1, len(pages)))
            tree.append(node(title, level, len(pages) + 1, len(pages) + 1))
        if len(line) > 100000:
            raise ValueError("文本单行过长，请按段落换行")
        length += len(line) + 1
        buf.append(line)
    finish(i)
    stack = []
    for item in tree:
        while stack and stack[-1]["depth"] >= item["depth"]:
            stack.pop()["end"] = item["start"] - 1
        stack.append(item)
    for item in stack:
        item["end"] = len(pages)
    if not tree:
        tree = [node(p["label"], 0, p["n"], p["n"]) for p in pages]
    return pages, tree


def pdf(raw, body):
    notes = []
    pages = []
    tree = []
    uploaded = body.get("pageText")
    if uploaded is not None:
        if body.get("fileSha") != digest(raw) or body.get("acceptText") is not True:
            raise ValueError("客户端页文须核对原件指纹和转录结果")
        if not raw.startswith(b"%PDF-") or not isinstance(uploaded, list) or not 1 <= len(uploaded) <= 1000:
            raise ValueError("PDF 页文数量或文件格式不正确")
        for i, r in enumerate(uploaded, 1):
            if (
                not isinstance(r, dict)
                or r.get("method") not in ("text", "ocr", "manual")
                or r.get("number") != i
            ):
                raise ValueError("页文须按原页顺序完整提供")
            method = {"text": "客户端文字层", "ocr": "客户端 OCR", "manual": "人工转录"}[r["method"]]
            pages.append(page(i, f"第 {i} 页", f"原件第 {i} 页", checked(r.get("text"), 120000), method))
        notes.append("页文由客户端提供，可能与原页不一致。请核对原件后收录。")
        engine = "客户端逐页索引"
    else:
        result = pageindex_local.flash(raw)
        source = result["source"]

        def flatten(items, level=0):
            if not isinstance(items, list) or level > 16:
                raise ValueError("PDF 目录层级异常")
            for t in items:
                a, b = t.get("start_index"), t.get("end_index")
                if type(a) is int and type(b) is int and 1 <= a <= b <= len(result["pages"]):
                    tree.append(node(CONTROLS.sub(" ", str(t.get("title", ""))), level, a, b))
                flatten(t.get("nodes", []), level + 1)

        flatten(result["tree"])
        if tree:
            engine = "PageIndex Flash " + pageindex_local.VERSION + " · " + TOOLS.get(source, "章节树")
        else:
            engine = "PDFium 逐页索引"
            notes.append("PageIndex 未生成可用章节结构，保留逐页文字和定位。")
        for i, text in enumerate(result["pages"], 1):
            title = next((v["title"] for v in tree if v["start"] <= i <= v["end"]), f"第 {i} 页")
            pages.append(page(i, title, f"原件第 {i} 页", CONTROLS.sub(" ", text), "原件文字层"))
    if not tree:
        tree = [node(p["title"], 0, p["n"], p["n"]) for p in pages]
    missing = [p["n"] for p in pages if not p["text"].strip()]
    if len(missing) == len(pages):
        raise ValueError("PDF 无可读文字，请在客户端提取页文并核实扫描结果")
    if missing:
        notes.append(
            f"{len(missing)} 页未读出文字，请回看原件或使用客户端 OCR。页码 "
            + "、".join(map(str, missing[:15]))
        )
    return pages, tree, engine, notes


def workbook(ext, data, structured):
    book = (
        mapping_excel.read_workbook("索引.xlsx", data, visible_only=True)
        if ext == "xlsx"
        else mapping_excel.read_csv_sheets([dict(name="字典.csv", encoded=data)])
    )
    if any("公式" in v for v in book["warnings"]):
        raise ValueError("表格含公式，请导出为纯值后再导入")
    pages = []
    tree = []
    anchors = {}
    for tab in book["sheets"]:
        name = tab["name"]
        start = len(pages) + 1
        contents = []
        length = 0

        def finish():
            if not contents:
                return
            label = f"{name} · 第 {contents[0][0]}–{contents[-1][0]} 行"
            n = len(pages) + 1
            for i, (line, _) in enumerate(contents, 1):
                anchors[name, line] = dict(n=n, line=i, source=line, sheet=name)
            pages.append(page(n, name, label, "\n".join(s for _, s in contents), "表格原行"))

        for line, row in enumerate(tab["rows"], 1):
            if not any(v.strip() for v in row):
                continue
            text = (
                str(line)
                + "\t"
                + "\t".join(v.replace("\t", " ").replace("\n", " ").replace("\r", " ") for v in row).rstrip()
            )
            if len(text) > 64000:
                raise ValueError(name + " 单行内容过长，请分列处理")
            if length + len(text) > 6500 or len(contents) >= 40:
                finish()
                contents.clear()
                length = 0
            contents.append((line, text))
            length += len(text) + 1
        finish()
        if len(pages) >= start:
            tree.append(node(name, 0, start, len(pages)))
    model, notes = atlas_dictionary.model(book["sheets"], anchors) if structured else (None, [])
    return pages, tree, model, [*notes, *book["warnings"]]


def terms(info, tree, model):
    known = {}

    def add(k, label, n=0):
        label = label.strip()
        if not 2 <= len(label) <= 96 or not visible(label):
            return
        key = norm(label)
        if key:
            known.setdefault((key, k, n), (key, label, k, n))

    for t in info["topics"]:
        add("主题", t)
    for key, label in (
        ("vendor", "厂商"),
        ("system", "系统"),
        ("agency", "机构类别"),
        ("issuer", "发文机构"),
        ("regime", "制度"),
        ("product", "产品"),
        ("module", "模块"),
    ):
        add(label, info.get(key, ""))
    if model:
        for t in model["tables"]:
            add("物理表", t["code"], t["anchor"]["n"])
            add("逻辑表", t["label"], t["anchor"]["n"])
        for f in model["fields"]:
            add("业务字段", f["label"], f["anchor"]["n"])
            add("物理字段", f["code"], f["anchor"]["n"])
    else:
        for t in tree:
            if not re.fullmatch(r"(?:第 \d+ 页|文本行 .+|Page \d+)", t["title"]):
                add("章节", t["title"], t["start"])
    return list(known.values())


def build(info, ext, raw, body):
    structured = info["kind"] == "dictionary" and info["role"] == "结构化字典"
    if structured and ext not in ("xlsx", "csv"):
        raise ValueError("结构化字典请上传 Excel 或 CSV，说明类文档请选择数据模型或业务说明")
    notes = []
    model = None
    if ext == "pdf":
        pages, tree, engine, notes = pdf(raw, body)
    elif ext in ("xlsx", "csv"):
        pages, tree, model, notes = workbook(ext, body["data"], structured)
        engine = "表、字段与关系索引" if structured else "工作表与行号索引"
    else:
        if ext == "docx":
            text = office.convert("文档.docx", body["data"])
            mode = "Word 提取行"
        else:
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                try:
                    text = raw.decode("gb18030")
                except UnicodeDecodeError:
                    raise ValueError("文本请使用 UTF-8 或 GB18030 编码") from None
            mode = "原文行"
        pages, tree = article(text, mode)
        engine = "标题与段落索引"
    total = sum(len(p["text"]) for p in pages)
    if not pages or len(pages) > 8000 or total > 9_000_000 or len(tree) > 8000:
        raise ValueError("请提供含正文的文件，单份最多 8000 个索引单元、900 万字")
    labels = terms(info, tree, model)
    summary = dict(
        units=len(pages),
        characters=total,
        nodes=len(tree),
        engine=engine,
        notes=notes,
        terms=len(labels),
        **{k: len((model or {}).get(k, [])) for k in ("tables", "fields", "relations")},
    )
    return summary, pages, tree, labels, model

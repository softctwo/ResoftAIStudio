"""Bounded, incremental XML reading. No XPath, network, user-defined entities or schema resolution."""

from __future__ import annotations

import codecs
import json
import re
from xml.parsers import expat

SEP = "\x1f"
MAX_PATHS = 2048
MAX_DEPTH = 24
MAX_SIZE = 65536
MAX_NAME = 128
MAX_PATH = 512
MAX_SCALARS = 16384000


def encoding(path):
    with path.open("rb") as f:
        head = f.read(1024)
    if not head:
        raise ValueError("XML 文件为空")
    if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    if head.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    if b"\x00" in head[:4]:
        raise ValueError("UTF-16 XML 需要字节序标记，或请使用 UTF-8")
    if head.startswith(b"<?xml") and b"?>" not in head:
        raise ValueError("XML 声明长度不能超过 1,024 字节")
    decl = re.match(rb"""<\?xml\s[^?]*?\bencoding\s*=\s*['"]([A-Za-z0-9_.-]+)['"]""", head)
    if not decl:
        return "utf-8"
    name = decl[1].decode().lower()
    if name not in ("utf-8", "utf8", "gbk", "gb2312", "gb18030"):
        raise ValueError("XML 仅支持 UTF-8、带字节序标记的 UTF-16、GBK、GB2312 和 GB18030")
    return name


def walk(fp, codec, listener, *, namespaces=None):
    """Supply element paths, positions and exact parsed string values to a streaming visitor."""
    parser = expat.ParserCreate(namespace_separator=SEP)
    parser.buffer_text = True
    parser.buffer_size = 8192
    stack = []
    labels = {} if namespaces is None else {uri: tag for tag, uri in namespaces.items()}
    cache = {}
    decoder = codecs.getincrementaldecoder(codec)(errors="strict")
    nodes = 0

    def fail(*_):
        raise ValueError("XML 不接受 DTD、实体声明、外部引用或处理指令")

    def declaration(version, name, standalone):
        if version != "1.0":
            raise ValueError("仅支持 XML 1.0")
        if not name:
            return
        n = name.lower().replace("-", "")
        if n != codec.removesuffix("-sig").replace("-", ""):
            raise ValueError("XML 编码声明和文件不一致")

    def token(raw):
        if raw in cache:
            return cache[raw]
        if len(cache) >= MAX_PATHS:
            raise ValueError("XML 标签和属性名过多，请拆分报文")
        if SEP in raw:
            uri, name = raw.split(SEP, 1)
            if uri not in labels:
                if namespaces is not None:
                    raise ValueError("XML 命名空间与已核对的报文版本不同")
                if len(labels) >= 32 or len(uri) > 512 or not uri.isprintable():
                    raise ValueError("XML 命名空间过多或地址过长")
                labels[uri] = "n" + str(len(labels) + 1)
            name = labels[uri] + ":" + name
        else:
            name = raw
        if len(name) > MAX_NAME:
            raise ValueError("XML 元素名或属性名超过 128 字")
        cache[raw] = name
        return name

    def begin(name, attrs):
        nonlocal nodes
        if len(stack) >= MAX_DEPTH or len(attrs) > 512:
            raise ValueError("XML 嵌套不能超过 24 层，每个元素最多 512 个属性")
        nodes += 1 + len(attrs)
        if nodes > MAX_SCALARS:
            raise ValueError("XML 元素与属性合计过多，请拆分文件")
        if stack:
            parent = stack[-1]
            if parent[2] and "".join(parent[2]).strip():
                raise ValueError(f"XML 第 {parent[4]} 行含混合文本和子元素，请提供结构化报文")
            parent[2].clear()
            parent[1] = True
        path = (stack[-1][0] if stack else "") + "/" + token(name)
        if len(path) > MAX_PATH:
            raise ValueError("XML 路径过长，请拆分层次")
        line, col = parser.CurrentLineNumber, parser.CurrentColumnNumber + 1
        stack.append([path, False, [], 0, line, col])
        listener.begin(path, line, col)
        for key, value in attrs.items():
            full = path + "/@" + token(key)
            if len(full) > MAX_PATH or len(value) > MAX_SIZE:
                raise ValueError(f"XML 第 {line} 行属性路径或值过长")
            listener.value(full, value, line, col)

    def data(value):
        if not stack:
            return
        current = stack[-1]
        if current[1]:
            if value.strip():
                raise ValueError(f"XML 第 {current[4]} 行含混合文本与子元素")
            return
        current[3] += len(value)
        if current[3] > MAX_SIZE:
            raise ValueError(f"XML 第 {current[4]} 行文本超过 65,536 字")
        current[2].append(value)

    def finish(_):
        path, parent, parts, _, line, col = stack.pop()
        if not parent:
            listener.value(path, "".join(parts), line, col)
        listener.end(path, parser.CurrentLineNumber)

    parser.XmlDeclHandler = declaration
    parser.StartDoctypeDeclHandler = fail
    parser.EntityDeclHandler = fail
    parser.ExternalEntityRefHandler = fail
    parser.SkippedEntityHandler = fail
    parser.ProcessingInstructionHandler = fail
    parser.StartElementHandler = begin
    parser.EndElementHandler = finish
    parser.CharacterDataHandler = data
    try:
        while chunk := fp.read(32768):
            parser.Parse(decoder.decode(chunk), False)
            yield None
        parser.Parse(decoder.decode(b"", final=True), True)
        yield None
    except UnicodeError:
        raise ValueError(f"XML 内容与 {codec} 编码不匹配，请核对声明和实际编码") from None
    except expat.ExpatError as exc:
        raise ValueError(f"XML 结构无效，请核对第 {exc.lineno} 行、第 {exc.offset + 1} 列") from None
    listener.namespaces = {tag: uri for uri, tag in labels.items()}


class Structure:
    def __init__(self):
        self.paths = {}
        self.parents = []
        self.namespaces = {}

    def add(self, path):
        row = self.paths.get(path)
        if row is None:
            if len(self.paths) >= MAX_PATHS:
                raise ValueError("XML 唯一元素和属性路径不能超过 2,048 条")
            row = self.paths[path] = dict(count=0, repeated=False, values=0)
        row["count"] += 1
        if self.parents:
            seen = self.parents[-1]
            if path in seen:
                row["repeated"] = True
            seen.add(path)
        return row

    def begin(self, path, line, col):
        self.add(path)
        self.parents.append(set())

    def value(self, path, value, line, col):
        row = self.add(path) if "/@" in path else self.paths[path]
        row["values"] += 1

    def end(self, path, line):
        self.parents.pop()


def detect(path):
    codec = encoding(path)
    tree = Structure()
    with path.open("rb") as fp:
        for _ in walk(fp, codec, tree):
            pass
    if not tree.paths:
        raise ValueError("XML 不含有效元素")
    # Namespace aliases follow URI order. Changing prefixes or XML element order
    # must not silently turn two qualified names into one field.
    labels = {u: f"n{i}" for i, u in enumerate(sorted(tree.namespaces.values()), 1)}

    def canonical(path):
        return re.sub(r"(?<=/)(@?)(n\d+):", lambda m: m[1] + labels[tree.namespaces[m[2]]] + ":", path)

    entries = {canonical(p): item for p, item in tree.paths.items()}
    raw = dict(entries=entries, namespaces={a: u for u, a in labels.items()})
    if len(json.dumps(raw, ensure_ascii=False).encode()) > 1024 * 1024:
        raise ValueError("XML 结构定义超过 1 MiB，请精简层级或按报文拆分")
    warnings = []
    if codec == "utf-8":
        with path.open("rb") as fp:
            head = fp.read(1024)
        if not re.match(rb"<\?xml\s[^?]*?\bencoding\s*=", head):
            warnings.append(
                "未声明编码，按 UTF-8 读取。请核对原件和本次字段样例，GB 系列报文应由来源方声明编码。"
            )
    return dict(format="xml", encoding=codec, delimiter="", sheets=[], warnings=warnings, xmlTree=raw)

"""Stable XML element paths and source coordinates for a flat, single-grain wire comparison."""

from __future__ import annotations
from collections import Counter, defaultdict
import json
import re

from . import materials, wire_tree, wire_locations, wire_context
from .workbench import checked


def candidates(tree):
    """Every descendant scalar must occur at most once under the proposed record element."""
    data = tree["entries"]
    leaves = defaultdict(list)
    blocked = set()
    for path, row in data.items():
        current = path
        attribute = "/@" in path
        if row["values"] and not attribute:
            leaves[current].append(path)
        if row["values"] not in (0, row["count"]):
            blocked.add(path)
        for _ in range(path.count("/") - 1):
            current = current.rsplit("/", 1)[0]
            if row["repeated"] or row["values"] not in (0, row["count"]):
                blocked.add(current)
            if row["values"]:
                leaves[current].append(path)

    result = []
    for path, fields in leaves.items():
        n = data[path]["count"]
        if path in blocked or len(fields) < 2 or len(fields) > 512 or n > materials.MAX_RECORDS:
            continue
        absent = sum(n - data[p]["count"] for p in fields)
        result.append(dict(path=path, rows=n, columns=len(fields), absent=absent, fields=sorted(fields)))
    return sorted(result, key=lambda r: (-r["rows"], r["absent"], -r["columns"], len(r["path"]), r["path"]))


def tree_for(db, project, doc):
    if doc["format"] != "xml":
        raise ValueError("XML 结构仅适用于 .xml 报文")
    saved = db.execute(
        "SELECT meta FROM materials WHERE project=? AND id=? AND sha=?", (project, doc["id"], doc["sha"])
    ).fetchone()
    if not saved:
        raise ValueError("找不到本项目的 XML 记录")
    tree = json.loads(saved["meta"]).get("xmlTree")
    if not tree:
        raise ValueError("XML 路径信息缺失，请重新导入文件")
    return tree


def options(service, project, doc):
    with service.db() as db:
        tree = tree_for(db, project, doc)
    groups = candidates(tree)
    if not groups:
        raise ValueError(
            "未找到 2 至 512 个单值字段的 XML 记录。明细有重复子组时，请选择更细的记录或分别导出"
        )
    return tree, groups


def schema(service, project, body):
    with service.db() as db:
        doc = materials.get(db, project, body.get("id"))
    tree, groups = options(service, project, doc)
    if "record" in body:
        record = checked(body["record"], 512)
        if not any(g["path"] == record for g in groups):
            raise ValueError("请选择本文件中的明细路径")
        return dict(id=doc["id"], sha=doc["sha"], record=record, options=wire_context.choices(tree, record))
    controls = [p for p, v in tree["entries"].items() if v["values"] == v["count"] == 1]
    return dict(
        id=doc["id"],
        sha=doc["sha"],
        namespaces=tree["namespaces"],
        controls=controls,
        groups=[{k: v for k, v in g.items() if k != "fields"} for g in groups],
    )


def names(record, fields):
    def local(full):
        return full.rsplit("/", 1)[-1].lstrip("@").split(":")[-1]

    counts = Counter(local(f).casefold() for f in fields)
    used = set()
    aliases = []
    for n, path in enumerate(fields, 1):
        name = local(path)
        if counts[name.casefold()] > 1:
            name = (
                (path[len(record) + 1 :] or ".")
                if path.startswith(record + "/") or path == record
                else path.lstrip("/")
            )
        if len(name) > 128 or name.casefold() in used or not name:
            name = f"XML_{n:03d}"
            while name.casefold() in used or name.casefold() in counts:
                name += "_"
        aliases.append(name)
        used.add(name.casefold())
    return aliases


def layout(service, project, doc, source):
    if not isinstance(source, dict) or source.get("method") != "xml":
        raise ValueError("XML 文件请使用报文比对中的 XML 记录方式")
    tree, groups = options(service, project, doc)
    raw = source.get("xml")
    if not isinstance(raw, dict):
        raise ValueError("请先选择 XML 明细记录路径")
    record = checked(raw.get("record", ""), 512)
    group = next((g for g in groups if g["path"] == record), None)
    if not group:
        raise ValueError("XML 记录路径不存在、包含重复子组或结构不一致，请检查明细粒度")
    fields = group["fields"]
    if group["absent"]:
        example = next(k for k in fields if tree["entries"][k]["count"] != group["rows"])
        raise ValueError(
            f"XML 有 {group['absent']} 个字段位置缺失，如 {example}。请区分标签缺失与空值，按同一结构提供明细"
        )
    xml = dict(record=record, paths=fields, namespaces=tree["namespaces"])
    for key in ("count", "day"):
        path = checked(raw.get(key, ""), 512)
        if path:
            meta = tree["entries"].get(path)
            if (
                not meta
                or meta["values"] != 1
                or meta["count"] != 1
                or path == record
                or path.startswith(record + "/")
            ):
                raise ValueError("XML 控制值请选明细以外只出现一次的元素或属性")
        xml[key] = path
    if xml["count"] and xml["count"] == xml["day"]:
        raise ValueError("XML 声明笔数与报告日不能取同一位置")
    inherited = wire_context.validate(tree, record, raw.get("inherit", []), [xml["count"], xml["day"]])
    if inherited:
        fields = fields + list(inherited)
        if len(fields) > 512:
            raise ValueError("明细与上级字段合计不可超过 512 列")
        xml.update(inherit=list(inherited), owners=inherited, paths=fields)
    if raw.get("paths") is not None and (
        raw["paths"] != fields or raw.get("namespaces") != xml["namespaces"]
    ):
        raise ValueError("XML 字段路径或命名空间已变化，请重新核对结构")
    spec = dict(
        id=doc["id"],
        method="xml",
        xml=xml,
        encoding=doc["encoding"],
        names=names(record, fields),
        header=1,
        delimiter="",
        sheet="",
        sep="",
        terminated=False,
    )
    if source.get("formatPack"):
        spec["formatPack"] = checked(source.get("formatPack"), 40)
    return spec


class Records:
    def __init__(self, spec, index=None):
        self.conf = spec["xml"]
        self.wanted = self.conf["record"]
        self.names = spec["names"]
        self.fields = {p: i for i, p in enumerate(self.conf["paths"])}
        self.context = wire_context.Projection(self.conf["owners"]) if self.conf.get("owners") else None
        self.controls = {self.conf[k]: k for k in ("day", "count") if self.conf[k]}
        self.values = None
        self.totals = {}
        self.n = 0
        self.done = []
        self.index = index

    def begin(self, path, line, col):
        if path == self.wanted:
            self.n += 1
            if self.n > materials.MAX_RECORDS:
                raise ValueError(f"XML 记录超过 {materials.MAX_RECORDS} 笔")
            self.values = [None] * len(self.fields)
            self.start = (line, col)
            self.width = 0
            if self.context:
                for field, (start, offset, text) in self.context.inputs(line):
                    self.capture(field, text, start, offset)

    def value(self, path, text, line, col):
        if path in self.controls:
            key = self.controls[path]
            if key in self.totals or not text.strip() or len(text) > 32:
                raise ValueError(f"XML 第 {line} 行控制值缺失、重复或超过 32 字")
            self.totals[key] = dict(line=line, col=col, value=text)
            return
        if self.values is None:
            if self.context:
                self.context.value(path, text, line, col)
            return
        self.capture(path, text, line, col)

    def capture(self, path, text, line, col):
        n = self.fields.get(path)
        if n is None:
            raise ValueError(f"XML 第 {line} 行出现未约定的字段路径")
        if self.values[n] is not None:
            raise ValueError(f"XML 第 {line} 行字段 {self.names[n]} 重复，请选择更细的层级")
        self.width += len(text)
        if len(text) > 2048 or self.width > 65536:
            raise ValueError(f"XML 第 {self.n} 笔字段超过 2,048 字或整笔超过 65,536 字")
        self.values[n] = (line, col, text) if self.index else text

    def end(self, path, line):
        if self.context:
            self.context.end(path)
        if path != self.wanted:
            return
        if None in self.values:
            missing = self.names[self.values.index(None)]
            raise ValueError(f"XML 第 {self.n} 笔缺少 {missing}，请复核报文结构")
        if self.index:
            self.index.add(self.n, *self.start, line, self.values)
            self.values = [c[2] for c in self.values]
        self.done.append((self.n, self.values))
        self.values = None

    def finish(self, day, profile):
        from .wire_engine import calendar

        if not self.n or set(self.totals) != set(self.controls.values()):
            raise ValueError("XML 缺少约定的控制值或明细记录")
        count = self.totals.get("count")
        if count:
            n = count["value"]
            if not re.fullmatch("[0-9]{1,16}", n):
                raise ValueError(f"XML 第 {count['line']} 行声明笔数应为整数")
            if int(n) != self.n:
                raise ValueError(f"XML 声明 {n} 笔，实际明细 {self.n} 笔")
        report = self.totals.get("day")
        if report:
            date = calendar(report["value"])
            if not date or (day and day != date):
                raise ValueError(f"XML 第 {report['line']} 行报告日无效或与本批次不一致")
        if profile is not None:
            if self.context:
                profile.update(inherited=len(self.context.bindings), projectedBytes=self.context.used)
            profile.update(rows=self.n, record=self.wanted, controls=self.totals, columns=len(self.names))


def rows(fp, spec, day="", profile=None, *, index=None):
    records = Records(spec, index)
    for _ in wire_tree.walk(fp, spec["encoding"], records, namespaces=spec["xml"]["namespaces"]):
        yield from records.done
        records.done.clear()
    records.finish(day, profile)
    if index:
        index.flush()


def inspect_line(service, project, db, cfg, body):
    side = body.get("side")
    number = body.get("line")
    if side not in ("left", "right") or cfg[side].get("method") != "xml":
        raise ValueError("请选择当前批次的 XML 报文")
    if type(number) is not int or not 1 <= number <= materials.MAX_RECORDS:
        raise ValueError("请选择正确的 XML 记录序号")
    spec = cfg[side]
    with service.db() as state:
        doc = materials.get(state, project, spec["id"])
    materials.verify(service, project, doc)
    if doc["format"] != "xml" or doc["sha"] != cfg["wire"]["docs"][side]:
        raise ValueError("XML 报文原件与批次不符")
    if not db.execute("SELECT 1 FROM raw WHERE side=? AND line=?", (int(side == "right"), number)).fetchone():
        raise ValueError("此记录不在本批次中")
    item = wire_locations.Reader(db, side, spec).at(number)
    return item | dict(
        sha=doc["sha"],
        encoding=spec["encoding"],
        record=spec["xml"]["record"],
        namespaces=spec["xml"]["namespaces"],
    )


def marked_rows(service, project, db, item, side):
    """Verify the immutable source, then retrieve only groups containing a traceable observation."""
    cfg = item["config"]
    doc = item["docs"][side]
    spec = cfg[side]
    if doc["sha"] != cfg["wire"]["docs"][side]:
        raise ValueError("XML 原件摘要与批次不一致")
    materials.verify(service, project, doc)
    marks = "SELECT line,col FROM wire_marks"
    if side == "right":
        marks = """SELECT t.rl,m.col FROM wire_marks m JOIN raw a ON a.side=0 AND a.line=m.line
                 JOIN results t ON t.k=a.k"""
    marker = int(side == "right")
    marked = db.execute(
        marks
        + """
         UNION SELECT line,col FROM wire_invalid WHERE side=?
         UNION SELECT r.line,-1 FROM raw r JOIN results t ON r.k=t.k WHERE r.side=?
               AND (t.lc<>1 OR t.rc<>1 OR r.miss<>0)
         ORDER BY 1,2""",
        (marker, marker),
    )
    by_name = {field: i for i, field in enumerate(spec["names"])}
    tag = "本次" if not marker else "基准"
    reader = wire_locations.Reader(db, side, spec)
    current = None
    for number, col in marked:
        if current is None or current["number"] != number:
            current = reader.at(number)
        prefix = [tag, number, current["start"], current["col"], current["end"]]
        if col < 0:
            yield prefix + ["未配对", spec["xml"]["record"], current["start"], current["col"], ""]
            continue
        field = cfg["wire"]["columns"][col][side]
        cell = current["fields"][by_name[field]]
        yield prefix + [
            field,
            cell["path"],
            cell["line"],
            cell["col"],
            json.dumps(cell["value"], ensure_ascii=False),
        ]


def export(archive, db, item, sheets, service, project):
    from .handover import _sheet

    origins = []
    controls = []
    cfg = item["config"]
    xml = item["summary"]["wire"]["xml"]
    for side, t in xml.items():
        name = "本次" if side == "left" else "基准"
        spec = cfg[side]
        conf = spec["xml"]
        for n, p in zip(spec["names"], conf["paths"], strict=True):
            owner = conf.get("owners", {}).get(p)
            origins.append([name, spec["encoding"], "上级 " + owner if owner else conf["record"], n, p])
        for alias, uri in conf["namespaces"].items():
            origins.append([name, spec["encoding"], "命名空间", alias, uri])
        for key, tag in [("count", "声明笔数"), ("day", "报告日")]:
            info = t["controls"].get(key, {})
            controls.append(
                [
                    name,
                    tag,
                    conf[key],
                    info.get("value", ""),
                    info.get("line", ""),
                    info.get("col", ""),
                    t["rows"],
                    "已核实" if info else "未设置",
                    cfg["wire"]["docs"][side],
                ]
            )
    for title, header, data, widths in [
        (
            "XML字段路径",
            ["来源", "编码", "记录路径", "列名", "完整路径或命名空间"],
            origins,
            [10, 12, 46, 30, 66],
        ),
        (
            "XML控制核对",
            ["来源", "控制项", "路径", "声明值", "原行", "起始列", "实际笔数", "状态", "原件摘要"],
            controls,
            [10, 14, 42, 20, 13, 13, 14, 12, 72],
        ),
    ]:
        sheets.append(_sheet(title, header, data, widths))
        archive.csv("底稿/" + title + ".csv", header, data)
    archive.csv(
        "底稿/XML原件定位.csv",
        [
            "来源",
            "记录序号",
            "记录起始行",
            "起始列",
            "结束行",
            "字段",
            "路径",
            "字段起始行",
            "字段起始列",
            "解析值（JSON 字符串）",
        ],
        (row for side in xml for row in marked_rows(service, project, db, item, side)),
    )

"""Explicit scalar projections from XML parent groups, scoped by the enclosing element."""

from __future__ import annotations
from collections import defaultdict


MAX_INHERITED_BYTES = 256 * 1024 * 1024


def choices(tree, record):
    data = tree["entries"]
    groups = set()
    parent = record
    while "/" in parent:
        parent = parent.rsplit("/", 1)[0]
        if parent:
            groups.add(parent)
    eligible = {}
    for field, row in data.items():
        if (
            not row["values"]
            or row["values"] != row["count"]
            or field == record
            or field.startswith(record + "/")
        ):
            continue
        current = field
        while current and current not in groups:
            if data[current]["repeated"]:
                break
            current = current.rsplit("/", 1)[0]
        if current and current in groups and field != current:
            eligible[field] = dict(scope=current, groups=data[current]["count"], occurrences=row["count"])
    return eligible


def validate(tree, record, selected, controls):
    if (
        not isinstance(selected, list)
        or len(selected) > 16
        or any(not isinstance(v, str) or not v or len(v) > 512 for v in selected)
    ):
        raise ValueError("上级字段最多 16 项，请使用本文件识别的路径")
    if not selected:
        return {}
    options = choices(tree, record)
    if len(set(selected)) != len(selected):
        raise ValueError("上级字段重复")
    if any(v not in options for v in selected):
        raise ValueError("上级字段路径无效或同一上级有重复值，请核对字段粒度")
    if set(selected) & set(controls):
        raise ValueError("上级字段与文件控制项不可重复使用")
    return {v: options[v]["scope"] for v in selected}


class Projection:
    """Only values already seen under the active parent are visible to child records."""

    def __init__(self, bindings):
        self.bindings = bindings
        self.clear = defaultdict(list)
        for field, scope in bindings.items():
            self.clear[scope].append(field)
        self.active = {}
        self.used = 0

    def value(self, path, text, line, col):
        if path in self.bindings:
            if path in self.active:
                raise ValueError(f"XML 第 {line} 行上级字段重复，请核对 {path}")
            if len(text) > 2048:
                raise ValueError(f"XML 第 {line} 行上级字段超过 2,048 字")
            self.active[path] = (line, col, text, len(text.encode()))

    def end(self, path):
        for field in self.clear.get(path, ()):
            self.active.pop(field, None)

    def inputs(self, line):
        for field, scope in self.bindings.items():
            if field not in self.active:
                raise ValueError(
                    f"XML 第 {line} 行明细之前缺少上级字段 {field}。请核对 {scope} 下的顺序或缺失值"
                )
            start, col, text, size = self.active[field]
            self.used += size
            if self.used > MAX_INHERITED_BYTES:
                raise ValueError("XML 上级字段展开超过 256 MiB，请按机构或时点拆分报文")
            yield field, (start, col, text)

"""Verify a period's ledger against an immutable system snapshot without updating original rows."""

from __future__ import annotations

from collections import Counter
from contextlib import closing
import csv
import hashlib
import io
import sqlite3
from . import ledger_design as design, materials, requirements, standard_spec as spec

GOOD = ("待补录", "已入账一致", "独立登记", "已停用")
BAD = ("填写有误", "台账重复", "系统重复", "入账冲突")


def checked_rows(rows, cols, prior=()):
    if not isinstance(rows, list) or len(rows) > design.MAX_ROWS:
        raise ValueError(f"单期上限 {design.MAX_ROWS} 条，请按范围分册")
    if len(rows) * (len(cols) + 7) > 200000:
        raise ValueError("该期台账超过 20 万单元格，请按范围分册")
    if len(spec.dump(rows)) > design.MAX_DATA:
        raise ValueError("台账内容超过单期 400 万字符上限，请拆分")
    known = {v["id"]: v for v in prior}
    seen = set()
    result = []
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError("请核实逐笔台账内容")
        key = row.get("id")
        if not isinstance(key, str) or not design.IDENT.fullmatch(key) or key in seen:
            raise ValueError(f"第 {number} 笔记录编号缺失或重复")
        seen.add(key)
        vals = row.get("values")
        if (
            not isinstance(vals, list)
            or len(vals) != len(cols)
            or any(not isinstance(v, str) or len(v) > 1024 or not v.isprintable() for v in vals)
        ):
            raise ValueError(f"第 {number} 笔列数不符、含换行或超过 1024 字符")
        clean = dict(
            id=key,
            values=vals,
            receipt=design.single(row.get("receipt", ""), 240),
            note=design.single(row.get("note", ""), 500),
            stop=design.single(row.get("stop", ""), 300),
        )
        if "【清空】" in (clean["receipt"], clean["note"], clean["stop"]):
            raise ValueError("【清空】为回填专用标记")
        old = known.get(key)
        if old and old["stop"] and old != clean:
            raise ValueError(f"第 {number} 笔已停用，请另行新增并保留旧记录")
        if old and clean["stop"] and (old["values"] != vals or old["receipt"] != clean["receipt"]):
            raise ValueError(f"第 {number} 笔停用时请保留已保存的原值和原始凭据")
        result.append(clean)
    if known.keys() - seen:
        raise ValueError("已保存的台账记录不可直接删除，请填写停用原因")
    return result


def diff(before, after, cols):
    original = {v["id"]: v for v in before}
    kinds = Counter()
    edits = []
    for n, row in enumerate(after, 1):
        earlier = original.get(row["id"])
        if earlier == row:
            continue
        label = "新增" if earlier is None else "停用" if row["stop"] else "变更"
        kinds[label] += 1
        change = dict(id=row["id"], line=n, kind=label, changes=[])
        if earlier:
            change["changes"] = [
                dict(field=c["field"], old=old, value=value)
                for c, old, value in zip(cols, earlier["values"], row["values"])
                if old != value
            ]
            for k, caption in (("receipt", "原始凭据"), ("note", "核实说明"), ("stop", "停用原因")):
                if earlier[k] != row[k]:
                    change["changes"].append(dict(field=caption, old=earlier[k], value=row[k]))
        edits.append(change)
    return dict(counts=dict(kinds), items=edits)


def inspect_rows(rows, cols, day):
    records = []
    index = {}
    for n, r in enumerate(rows, 1):
        key = []
        issues = []
        for c, v in zip(cols, r["values"]):
            if c["key"]:
                key.append(v)
            if r["stop"]:
                continue
            try:
                design.cell(v, c, day)
            except ValueError as e:
                issues.append(c["field"] + " · " + str(e))
        if not r["stop"] and not r["receipt"]:
            issues.append("原始凭据 · 请登记可复查的单据位置或编号")
        status = "已停用" if r["stop"] else "填写有误" if issues else "独立登记"
        rec = dict(id=r["id"], line=n, key=key, state=status, issues=issues, system=[], differences=[])
        records.append(rec)
        if not r["stop"] and all(key):
            index.setdefault(tuple(key), []).append(rec)
    for group in index.values():
        if len(group) < 2:
            continue
        where = "、".join(str(x["line"]) for x in group[:8])
        for rec in group:
            rec.update(state="台账重复")
            rec["issues"].append("相同业务键见第 " + where + " 笔" + ("等" if len(group) > 8 else ""))
    return records, index


def same_values(cols, left, right, day):
    changes = []
    for col, a, b in zip(cols, left, right):
        if a == b:
            continue
        try:
            if design.cell(a, col, day) == design.cell(b, col, day):
                continue
        except ValueError:
            pass
        changes.append(dict(field=col["field"], value=a, system=b[:1024]))
    return changes


def scan(service, project, form, doc, writer, index, rows):
    cols = form["columns"]
    count = duplicate = invalid = 0
    examples = []
    keys = [i for i, c in enumerate(cols) if c["key"]]
    mandatory = [i for i, c in enumerate(cols) if c["key"] or c["kind"] == "数据日期"]
    day = form["date"]
    collision = set()
    # Disk-backed uniqueness index bounds memory for large files. Only candidate keys retain source values.
    with (
        materials.table(service, project, doc, form["source"]) as (header, table),
        closing(sqlite3.connect("")) as seen,
    ):
        if header != [x["field"] for x in cols]:
            raise ValueError("台账列须与系统明细的字段和顺序完全一致，避免错列拼接")
        seen.execute("CREATE TABLE seen (key BLOB PRIMARY KEY) WITHOUT ROWID")
        add = seen.cursor()
        for line, values in table:
            count += 1
            if writer:
                writer.writerow(values)
            key = tuple(values[i] for i in keys)
            try:
                for i in mandatory:
                    design.cell(values[i], cols[i], day)
            except ValueError as e:
                invalid += 1
                if len(examples) < 20:
                    examples.append(f"系统第 {line} 行 · " + cols[i]["field"] + " · " + str(e))
                continue
            # Key columns can never be numeric. Preserve leading zeroes, case and field boundaries.
            add.execute(
                "INSERT OR IGNORE INTO seen VALUES(?)", (hashlib.sha256(spec.dump(key).encode()).digest(),)
            )
            if not add.rowcount:
                duplicate += 1
                if len(examples) < 20:
                    examples.append(f"系统第 {line} 行 · 业务键重复")
            active = index.get(key)
            if not active:
                continue
            for r in active:
                if len(r["system"]) < 12:
                    r["system"].append(line)
            if len(active) != 1:
                continue
            r = active[0]
            if r["state"] == "填写有误":
                continue
            if key in collision:
                if r["state"] != "系统重复":
                    r["state"] = "系统重复"
                    r["issues"] = ["系统中存在多笔同键明细，不能合并"]
                continue
            collision.add(key)
            delta = same_values(cols, rows[r["line"] - 1]["values"], values, day)
            if delta:
                r.update(state="入账冲突", differences=delta)
                r["issues"].append("已存在相同业务键，" + str(len(delta)) + " 个字段不一致")
            else:
                r["state"] = "已入账一致"
    return dict(rows=count, duplicates=duplicate, invalid=invalid, examples=examples)


def inspect(service, project, form, doc, rows, previous=None, sink=None):
    previous = previous or {}
    cols = form["columns"]
    records, index = inspect_rows(rows, cols, form["date"])
    writer = None
    missing = []
    warnings = []
    stats = None
    try:
        if sink is not None:
            text = io.TextIOWrapper(sink, encoding="utf-8-sig", newline="")
            writer = csv.writer(text)
            writer.writerow([x["field"] for x in cols])
        if doc:
            stats = scan(service, project, form, doc, writer, index, rows)
            if stats["duplicates"] or stats["invalid"]:
                missing.append("系统明细存在重复业务键、无效主键或跨期记录，须先核实数据范围")
            for rec in records:
                if rec["state"] == "独立登记":
                    rec["state"] = "待补录"
        else:
            warnings.append(
                "独立台账尚未与系统查重，只可单独使用。与系统数据合并前须加载未补录的同口径明细。"
            )
        totals = Counter(v["state"] for v in records)
        add = totals["待补录"] + totals["独立登记"]
        output = (stats["rows"] if stats else 0) + add
        blocked = sum(totals[k] for k in BAD)
        if blocked:
            missing.append(f"{blocked} 笔记录存在填写、重复或入账冲突问题")
        if not output or not rows or len(rows) == totals["已停用"]:
            missing.append("至少保留一笔有效台账记录")
        if output > materials.MAX_RECORDS:
            missing.append(f"合并后超过 {materials.MAX_RECORDS} 行，请分批处理")
        if not any(c["kind"] == "数据日期" for c in cols):
            warnings.append("未指定数据日期字段，须人工核实快照时点")
        if totals["已入账一致"]:
            warnings.append("已在系统入账且内容一致的记录不会重复添加")
        if form["demo"]:
            warnings.append("含合成演练依据，仅限练习")
        for k, label in (
            ("owner", "责任岗位"),
            ("purpose", "补录事由与依据"),
            ("scope", "覆盖范围及与系统的边界"),
            ("exit", "退出机制"),
            ("expires", "停止使用日"),
        ):
            if not form[k]:
                missing.append("请填写" + label)
        if form["expires"] and form["expires"] <= requirements.today():
            missing.append("台账已到停止使用日，请申请修订或停用")
        if writer and not missing:
            for row, rec in zip(rows, records):
                if rec["state"] in ("待补录", "独立登记"):
                    writer.writerow(row["values"])
    finally:
        if writer:
            text.detach()
    source = {k: doc[k] for k in ("id", "name", "sha", "size")} if doc else None
    proof = dict(
        stats=stats,
        source=source,
        rows=len(rows),
        blocked=blocked,
        add=add,
        output=output,
        counts=dict(totals),
        items=records,
        missing=missing,
        alerts=warnings,
    )
    proof["token"] = spec.digest([project, form, rows, proof])
    return dict(form=form, rows=rows, proof=proof, changes=diff(previous.get("rows", []), rows, cols))

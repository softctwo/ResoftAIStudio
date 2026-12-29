"""Validate provenance and completeness before the normal customer dictionary parser sees a collection."""

from __future__ import annotations

import json
import re

from . import collection_sql as sql, meta_snapshot as snapshot

ROLES = ("table", "field", "type", "key", "nullable", "name", "tableName", "domain", "note")


class Receipt:
    def __init__(self, row, spec):
        self.spec = spec
        self.key = row["id"]
        self.expected = json.loads(row["scope"])
        self.notes = 0
        self.inherited = 0

    def bind(self, config, headers):
        names = sql.headers(self.spec["comments"])
        got = {x.lower() for x in headers}
        missing = [name for name in names if name not in got]
        extra = sorted(got - set(names))
        if missing or extra:
            parts = ["回传表头需与采集 SQL 一致"]
            if missing:
                parts.append("缺少列：" + "、".join(missing))
            if extra:
                parts.append("多余列：" + "、".join(extra))
            parts.append("仅接受以下列：" + "、".join(names))
            raise ValueError("。".join(parts))
        config.update(
            collect=self.key,
            querySha=self.spec["sha"],
            fixed="",
            fillDown=False,
            columns={k: k for k in ROLES},
            originalHeaders=headers,
        )

    def rows(self, headers, records, before):
        indices = {x.lower(): k for k, x in enumerate(headers)}
        labels = {v.table.casefold(): v.tableName for v in before.values() if v.tableName}
        dialect = self.spec["dialect"]
        schema = self.spec["schema"]
        targets = dict(sql.names(dialect, schema, self.spec["tables"]))
        count = {}
        seen = set()
        for n, values in records:
            row = {k: values[i].strip() for k, i in indices.items()}
            if row["task_id"] != self.key or row["db_schema"] != schema:
                raise ValueError(f"第 {n} 行任务号或来源模式与采集单不符")
            physical = row["table_name"]
            if physical not in targets:
                raise ValueError(f"第 {n} 行出现未列入采集范围的表，请核对大小写和本次清单")
            table = targets[physical]
            total = row["field_count"]
            if not re.fullmatch("[1-9][0-9]{0,5}", total) or int(total) > snapshot.MAX_FIELDS:
                raise ValueError(f"第 {n} 行可见字段总数无效")
            sums = count.setdefault(table, [int(total), 0])
            if sums[0] != int(total):
                raise ValueError(f"第 {n} 行同表可见字段总数不一致")
            sums[1] += 1
            field = row["column_name"]
            key = snapshot.address(table, field)
            if key in seen:
                raise ValueError(f"第 {n} 行物理字段重复，请按原查询导出")
            seen.add(key)
            dtype = row["data_type"]
            if not dtype or dtype.upper() in snapshot.UNKNOWN:
                raise ValueError(f"第 {n} 行缺少字段类型，请改用补齐口径的客户字典")
            if dialect == "postgres":
                dtype = re.sub("^character varying(?=[(]|$)", "VARCHAR", dtype, flags=re.I)
            old = before.get(key)
            note = row.get("column_note", "")
            if old and old.note:
                self.notes += int(bool(note) and note != old.note)
                note = old.note
            if old and (old.name or old.note or old.domain or old.tableName):
                self.inherited += 1
            yield (
                n,
                [
                    table,
                    field,
                    dtype,
                    row["is_pk"],
                    row["is_nullable"],
                    old.name if old else "",
                    labels.get(table.casefold(), ""),
                    old.domain if old else "",
                    note,
                ],
            )
        missing = sorted(set(targets.values()) - set(count))
        if missing:
            raise ValueError(
                "回传缺少 "
                + str(len(missing))
                + " 张表，例如 "
                + "、".join(missing[:3])
                + "。请核实权限或名称后重新导出。"
            )
        mismatched = [
            f"{table} 可见字段共 {total} 个，实际收到 {actual} 个"
            for table, (total, actual) in sorted(count.items())
            if total != actual
        ]
        if mismatched:
            raise ValueError("；".join(mismatched) + "。请关闭导出行数限制并重新导出。")

    def coverage(self, columns):
        absent = [r for r in self.expected if snapshot.address(*r) not in columns]
        return dict(
            missing=len(absent),
            examples=absent[:18],
            matched=len(self.expected) - len(absent),
            inherited=self.inherited,
            preserved=self.notes,
        )

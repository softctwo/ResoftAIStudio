"""Three-way mapping updates. Preserve spelling, extra columns and all original workbook tabs."""

from __future__ import annotations

from collections import defaultdict

from . import interview_form as form, etl_design, mapping_store, blueprint


def _put(raw, index, value):
    if len(raw) <= index:
        raw.extend([""] * (index + 1 - len(raw)))
    raw[index] = value


def _valid_mapping(old, new, assignments, latest, base):
    v = new[:3]
    key = tuple(x.casefold() for x in v)
    change_key = key != old.src
    if change_key or 3 in assignments:
        if any(v) and not all(v[1:]):
            raise ValueError("请同时提供物理源表与源字段")
        if 3 in assignments and not all(v[1:]):
            raise ValueError("需要完整的源表和源字段才能维护来源类型")
    if 3 in assignments:
        if (4, key) in latest.invalid:
            raise ValueError("来源已经有重复的目录记录")
        dest = latest.sources.get(key)
        previous = base.sources.get(key)
        before = previous[4] if previous else ""
        current = dest[4] if dest else ""
        if current not in (before, assignments[3]):
            raise ValueError("来源类型已被其他人修改，请核实目录定义")
        if change_key and current and current != assignments[3]:
            raise ValueError("该新来源已定义不同类型，请在源字段目录核实")
    if 4 in assignments and assignments[4]:
        if new[4] == "常量" and not new[5]:
            raise ValueError("常量加工须填写默认值")
        if new[4] == "字典转换" and not latest.codes.get(new[6]):
            raise ValueError("请先在码值转换页维护字典 ID 及枚举")
        if new[4] == "优先级" and not all(new[7:11]):
            raise ValueError("优先级需完整的关联表、字段和左右关联键")
        if not form.independent(new[4]) and not all(v[1:]):
            raise ValueError("所选加工逻辑需要源表与源字段")
    return key


class Plan:
    def __init__(self, base, latest, records, scenes, updates, annotations=None):
        self.latest = latest
        self.current = form.collect(latest, scenes, False)
        self.changes = {}
        self.rows = []
        types = defaultdict(lambda: defaultdict(list))
        for token, proposed in updates.items():
            original = records[token]
            now = self.current.get(token)
            spec = form.LAYOUT[original.sheet]
            changes = {i: v for i, v in proposed.items() if original.values[i] != v}
            if not changes:
                continue
            remaining = {i: v for i, v in changes.items() if not now or now.values[i] != v}
            differences = [
                dict(
                    field=spec.editable[i],
                    before=original.values[i],
                    current=now.values[i] if now else None,
                    after=v,
                )
                for i, v in changes.items()
            ]
            row = dict(
                id=token,
                sheet=spec.sheet,
                label=spec.name,
                row=now.row if now else 0,
                subject=original.where,
                changes=differences,
                reason="",
                status="可回填",
            )
            if annotations and token in annotations:
                row["hint"] = annotations[token]
            self.rows.append(row)
            if not now:
                row.update(status="并发冲突", reason="本行已被删除、移到其他表或当前业务标识有重复")
                continue
            # Fixed columns carry the target definition; computed gap labels can legitimately change.
            a = original.fixed[:-1] if now.sheet == 3 else original.fixed
            b = now.fixed[:-1] if now.sheet == 3 else now.fixed
            if a != b:
                row.update(status="并发冲突", reason="所在行已有其他更改 · 目标定义")
                continue
            kept, held = [], []
            for i, v in enumerate(now.values):
                if v == original.values[i]:
                    continue
                name = spec.editable[i]
                if i in changes:
                    if v != changes[i]:
                        held.append(name)
                        remaining.pop(i, None)
                else:
                    kept.append(name)
            # 来源身份或加工规则变了以后，依附于它们的答复不能写到新的对象上。
            if now.sheet == 3:
                source_moved = any(
                    spec.editable[i] in kept or spec.editable[i] in held for i in (0, 1, 2)
                )
                if source_moved and 3 in remaining:
                    held.append(spec.editable[3])
                    remaining.pop(3, None)
                rule_moved = spec.editable[4] in kept or spec.editable[4] in held
                if rule_moved and 5 in remaining:
                    held.append(spec.editable[5])
                    remaining.pop(5, None)
            if held:
                row["held"] = held
            if not remaining:
                if held:
                    row.update(status="并发冲突", reason="所在行已有其他更改 · " + "、".join(held))
                else:
                    row.update(status="已一致", reason="项目现值与答复相同，不重复写入")
                continue
            notes = []
            if kept:
                notes.append("保留现版 " + "、".join(kept))
            if held:
                notes.append("未写入冲突列 " + "、".join(held))
            if notes:
                row["reason"] = "按列合并：" + "；".join(notes)
            new = list(now.values)
            try:
                for i, v in remaining.items():
                    rule = ""
                    if now.sheet == 3 and spec.editable[i] == "默认值":
                        rule = remaining.get(4, now.values[4] if len(now.values) > 4 else "")
                    form.validate_value(spec.editable[i], v, rule=rule)
                    new[i] = v
                if now.sheet == 3:
                    key = _valid_mapping(now, new, remaining, latest, base)
                    if 3 in remaining:
                        types[key][remaining[3]].append(row)
            except ValueError as e:
                row.update(status="待核实", reason=str(e))
                continue
            self.changes[token] = remaining
        for variants in types.values():
            if len(variants) > 1:
                for rows in variants.values():
                    for r in rows:
                        self.changes.pop(r["id"], None)
                        r.update(status="待核实", reason="同一来源收到多个不同类型，须先统一口径")

    def public(self, identity):
        selected = list(self.changes)
        return dict(
            items=self.rows,
            eligible=len(selected),
            version=self.latest.version,
            cells=sum(len(v) for v in self.changes.values()),
            token=form.digest([identity, self.latest.version, self.latest.digest, self.rows]),
        )

    def merge(self, raw, selected):
        if (
            not isinstance(selected, list)
            or not selected
            or not all(isinstance(k, str) and k in self.changes for k in selected)
            or len(selected) != len(set(selected))
        ):
            raise ValueError("只能选择当前预检通过且未重复的回填行")
        sheets = raw["sheets"]
        directory = sheets[4]["rows"]
        existing = dict(self.latest.source_lines)
        touched = set()
        changed_types = set()
        scenes = set()
        shared = set()
        total = 0
        for token in selected:
            r = self.current[token]
            edits = self.changes[token]
            row = sheets[r.sheet]["rows"][r.row - 1]
            for i, v in edits.items():
                column = form.LAYOUT[r.sheet].columns[i]
                if column >= 0:
                    _put(row, column, v)
                    total += 1
            if r.sheet == 3:
                scenes.add(r.key[1])
                if len(row) >= 5 and all(v.strip() for v in row[3:5]) and set(edits) & {0, 1, 2, 3}:
                    key = tuple(v.strip().casefold() for v in row[2:5])
                    if key not in existing:
                        directory.append(
                            [v.strip() for v in row[2:5]]
                            + [""] * (len(blueprint.LAYOUT["源字段目录"].split()) - 3)
                        )
                        existing[key] = len(directory)
                        touched.add(key)
                    if 3 in edits and key not in changed_types:
                        dest = directory[existing[key] - 1]
                        if (dest[4] if len(dest) > 4 else "") != edits[3]:
                            _put(dest, 4, edits[3])
                            touched.add(key)
                            changed_types.add(key)
            elif r.sheet == 2:
                scenes.add(r.key[1])
            else:
                shared.add(r.key[0])
        for sid, (_, s) in self.latest.scenes.items():
            if s[1] in shared or any(
                form.source_key(v) in touched for _, v in self.latest.links.get(sid, [])
            ):
                scenes.add(sid)
        checked = mapping_store._validate(raw)
        updated = etl_design.Workbook(checked, self.latest.version + 1, self.latest.date)
        if len(updated.issues) > len(self.latest.issues):
            raise ValueError("答复造成新的重复键或无效关联，请先检查取数标识")
        ready_before = ready_after = 0
        regressions = []
        for key in scenes:
            # Only structural compilation runs during acceptance. Files, SQL and network are not executed.
            before = self.latest.scene(key).info["ready"]
            after = updated.scene(key).info["ready"]
            ready_before += int(before)
            ready_after += int(after)
            if before and not after:
                regressions.append(key)
        return dict(
            rows=len(selected),
            cells=total + len(changed_types),
            regressions=sorted(regressions),
            sources=len(touched),
            scenes=len(scenes),
            before=ready_before,
            after=ready_after,
        )

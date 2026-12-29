"""Create a reviewable, project-private plan from a target interface. Never infer source business logic."""

from __future__ import annotations
from collections import Counter, defaultdict
from . import etl_design, mapping_store, meta_lineage, volume_limits
from .standard_spec import digest, cell, layout, selection
from .workbench import checked

TABLE_TAGS = ["目标表", "表中文名", "主题域"]
FIELD_TAGS = ["中文名", "数据类型", "主键", "必填"]


def rows(data):
    return [row for row in data[1:] if any(v.strip() for v in row)]


def by_group(records):
    groups = defaultdict(list)
    for row in records:
        groups[cell(row, 0)].append(row)
    return groups


def fresh(used, kind, seed):
    prefix = kind + digest(seed)[:12].upper()
    name = prefix
    n = 0
    while name in used:
        n += 1
        name = prefix + "_" + str(n)
    used.add(name)
    return name


def suggestions(db, project, tables):
    version, workbook = meta_lineage.load(db, project)
    data, fields, *_ = layout(workbook)
    local = rows(data)
    by_id = by_group(rows(fields))
    options = defaultdict(list)
    blank = []
    for row in local:
        tid = cell(row, 0)
        fields = {cell(f, 2).upper() for f in by_id[tid] if cell(f, 2)}
        options[cell(row, 1).upper()].append((tid, cell(row, 2), fields))
        if not cell(row, 1) and tid:
            blank.append(dict(id=tid, label=cell(row, 2), fields=len(fields)))
    hints = {}
    for t in tables:
        key = t["table"].upper()
        active = options.get(key, [])
        expected = {r[0].upper() for r in t["fields"]}
        if active:
            hints[t["table"]] = dict(state="已存在" if len(active) == 1 else "物理名重复", candidates=[])
            continue
        matches = []
        for tid, name, actual in options[""]:
            same = name.casefold() == t["label"].casefold()
            overlap = len(expected & actual)
            if same or overlap >= 3 and overlap == len(expected) == len(actual):
                matches.append(
                    dict(id=tid, reason="表中文名相同" if same else "字段集合相同", overlap=overlap)
                )
        hints[t["table"]] = dict(state="待绑定" if matches else "可新增", candidates=matches[:12])
    return dict(version=version, hints=hints, blank=blank)


def plan(db, project, series, tables, body):
    base, raw = meta_lineage.load(db, project)
    if type(body.get("base")) is not int or body["base"] != base:
        raise ValueError("项目工作簿已有更新，请重新加载后预检")
    chosen = selection(body.get("tables"), {t["table"] for t in tables})
    bindings = body.get("bindings", {})
    if not isinstance(bindings, dict) or any(
        k not in chosen or not isinstance(v, str) or not v for k, v in bindings.items()
    ):
        raise ValueError("请重新选择目标表对应关系")
    sync = body.get("sync") is True
    owner = checked(body.get("owner", ""), 40)
    if owner and (not owner.isprintable() or owner[0] in "=+-@"):
        raise ValueError("请检查项目负责人")
    meta = suggestions(db, project, tables)
    main, defs, scopes, links = layout(raw)
    old = etl_design.Workbook(raw, base, "2000-01-01")
    originals = by_group(rows(main))
    sets = by_group(rows(defs))
    inputs = by_group(rows(links))
    scenarios = defaultdict(list)
    physical = defaultdict(list)
    for r in rows(main):
        if cell(r, 1):
            physical[cell(r, 1).upper()].append(cell(r, 0))
    all_scopes = Counter()
    for r in rows(scopes):
        scenarios[cell(r, 1)].append(cell(r, 0))
        all_scopes[cell(r, 0)] += 1
    all_fields = Counter(cell(r, 1) for r in rows(defs))
    taken_fields = set(all_fields) | {cell(r, 1) for r in rows(links)}
    taken_scopes = set(all_scopes) | set(inputs)
    taken_tables = set(originals) | set(sets) | set(scenarios)
    counts = Counter(
        tables=0, fields=0, scenes=0, mappings=0, kept=0, conflicts=0, local=0, adjusted=0, linked=0, order=0
    )
    applied = []
    details = []
    pairs = []
    used = set()

    def log(table, field, action, before="", after="", tags=None):
        details.append(
            dict(table=table, field=field, action=action, before=before, after=after, tags=tags or [])
        )

    def cells(row, start, values, tags, table, field):
        differences = []
        for k, value in enumerate(values, start):
            original = cell(row, k)
            if value != original and value:
                differences.append((k, tags[k - start], original, value))
        if not differences:
            if field:
                counts["kept"] += 1
            return
        # Retain an entire definition when a non-empty local value differs.
        conflict = not sync and any(before for _, _, before, _ in differences)
        for k, _, _, value in differences:
            if not conflict:
                row.extend([""] * max(0, k + 1 - len(row)))
                row[k] = value
        counts["conflicts" if conflict else "adjusted"] += 1
        log(
            table,
            field,
            "保留差异" if conflict else "修订定义" if any(b for _, _, b, _ in differences) else "补齐定义",
            " · ".join(b or "空白" for _, _, b, _ in differences),
            " · ".join(v for _, _, _, v in differences),
            [tag for _, tag, _, _ in differences],
        )

    for t in tables:
        name = t["table"]
        if name not in chosen:
            continue
        ref = name.upper()
        existing = physical.get(ref, [])
        if len(existing) > 1:
            raise ValueError(name + " 在项目里有多个同名目标表，请先合并或重命名")
        picked = bindings.get(name)
        if existing and picked:
            raise ValueError(name + " 已存在物理表绑定")
        if not existing and not picked and meta["hints"][name]["state"] == "待绑定":
            raise ValueError("请先确认 " + name + " 对应的空白物理表或明确选择新增")
        if picked and picked != "+":
            if picked not in originals or any(cell(row, 1) for row in originals[picked]):
                raise ValueError("只允许绑定未填写物理名的项目表")
            existing = [picked]
        title = [name, t["label"], t["domain"]]
        if not existing:
            tid = fresh(taken_tables, "T", [series, ref])
            main.append([tid, *title, owner])
            counts["tables"] += 1
            log(name, "", "新增目标表", "", t["label"])
        else:
            tid = existing[0]
            if not tid or len(originals[tid]) != 1 or tid in used:
                raise ValueError("目标表 ID 重复或被多次绑定")
            tr = originals[tid][0]
            if picked:
                while len(tr) < 2:
                    tr.append("")
                tr[1] = name
                counts["linked"] += 1
                log(name, "", "绑定物理名", tid, name)
            cells(tr, 2, title[1:], TABLE_TAGS[1:], name, "")
        used.add(tid)
        pairs.append(dict(table=name, id=tid))
        by_name = {}
        for row in sets[tid]:
            fid = cell(row, 1)
            col = cell(row, 2).upper()
            if not col or not fid or col in by_name or all_fields[fid] != 1:
                raise ValueError(name + " 有空白或重复的字段标识，请先处理再采纳")
            by_name[col] = row
        desired = {r[0].upper() for r in t["fields"]}
        for col, row in by_name.items():
            if col not in desired:
                counts["local"] += 1
                log(name, cell(row, 2), "项目特有", cell(row, 3), "")
        for f in t["fields"]:
            col = f[0].upper()
            field = by_name.get(col)
            if field is None:
                fid = fresh(taken_fields, "F", [series, ref, col])
                row = [tid, fid, *f, "", ""]
                defs.append(row)
                sets[tid].append(row)
                counts["fields"] += 1
                log(name, f[0], "新增字段", "", " · ".join(f[1:]), FIELD_TAGS)
            else:
                cells(field, 3, f[1:], FIELD_TAGS, name, cell(field, 2))
        actual = {cell(row, 2).upper(): pos for pos, row in enumerate(sets[tid], 1)}
        for pos, f in enumerate(t["fields"], 1):
            location = actual[f[0].upper()]
            if location != pos:
                counts["order"] += 1
                log(name, f[0], "保留列序", str(location), str(pos), ["目标字段位置"])
        if not scenarios[tid]:
            sid = fresh(taken_scopes, "S", [series, ref])
            scopes.append([sid, tid, t["label"][:64], "", owner])
            scenarios[tid].append(sid)
            all_scopes[sid] = 1
            counts["scenes"] += 1
            log(name, "", "新增场景", "", sid)
        limit = volume_limits.scene_fields()
        if len(sets[tid]) > limit:
            raise ValueError(name + f" 在合并后将超过每场景 {limit} 个字段")
        for sid in scenarios[tid]:
            if not sid or all_scopes[sid] != 1:
                raise ValueError(name + " 的场景 ID 为空或重复")
            applied.append(sid)
            known = [cell(r, 1) for r in inputs[sid]]
            if len(set(known)) != len(known):
                raise ValueError(name + " 的同一场景含有重复映射，请先核对")
            present = set(known)
            for field in sets[tid]:
                if cell(field, 1) not in present:
                    if len(links) >= 25000:
                        raise ValueError("合并后映射行超过工作簿上限，请减少选择范围")
                    links.append([sid, cell(field, 1), *([""] * 13)])
                    counts["mappings"] += 1

    modified = any(counts[k] for k in ("tables", "fields", "scenes", "mappings", "adjusted", "linked"))
    new = etl_design.Workbook(mapping_store._validate(raw), base + int(modified), "2000-01-01")
    if len(new.issues) > len(old.issues):
        raise ValueError("合并会产生新的结构问题，请先核对表、字段和场景编号")

    def ready(w, sid):
        return sid in w.scenes and w.scene(sid).info["ready"]

    before = {s for s in applied if ready(old, s)}
    after = {s for s in applied if ready(new, s)}
    impact = dict(
        before=len(before), after=len(after), affected=len(applied), regressions=sorted(before - after)
    )
    return raw, dict(
        base=base,
        modified=modified,
        counts=dict(counts),
        pairs=pairs,
        impact=impact,
        details=details,
        sync=sync,
        owner=owner,
        bookDigest=new.digest,
    )

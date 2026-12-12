"""Match only the selected customer dictionary. Never invent missing physical sources from target types."""

from __future__ import annotations

from collections import Counter, defaultdict
import unicodedata

from . import customer, interview_form as form, mapping_engine as engine, mapping_rules


def label(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _source(record):
    table, alias = mapping_rules._declaration(record.values[1])
    name = record.values[2]
    if table and not mapping_rules._TABLE.fullmatch(table):
        return None
    if "." in name:
        qualifier, _, field = name.rpartition(".")
        if not qualifier or qualifier.casefold() not in {
            x.casefold() for x in (alias, table, table.split(".")[-1]) if x
        }:
            return None
        name = field
    if name and not engine._IDENT.fullmatch(name):
        return None
    if name and not table:
        return None
    if alias and not name:
        return None
    return table, name


def suggestions(db, project, asset_id, records):
    asset = customer.version(db, project, asset_id)
    if not customer.current(db, project, asset):
        raise ValueError("客户字典已有新版，请刷新后重新匹配")
    system = asset["system"]
    # Build small lookups for exact identifiers, or unambiguous names within the selected system.
    physical = defaultdict(list)
    names = defaultdict(list)
    for row in db.execute(
        """SELECT table_name, field, name, datatype, line FROM customer_fields
          WHERE asset=? AND status!='移除'""",
        (asset["id"],),
    ):
        table = row["table_name"].casefold()
        for t in (table, ""):
            physical[t, row["field"].casefold()].append(row)
            if row["name"]:
                names[t, label(row["name"])].append(row)
    changes = {}
    hints = {}
    skipped = Counter()
    concerns = []
    ambiguous = {}

    def skip(reason, item, token):
        skipped[reason] += 1
        if reason in ("无需匹配或其他系统", "无需补录"):
            return
        concerns.append(
            dict(
                id=token,
                sheet="字段映射",
                label="取数回填",
                row=item.row,
                subject=item.where,
                changes=[],
                status="待核实",
                reason=reason,
            )
        )

    for token, r in records.items():
        if r.sheet != 3:
            continue
        v = r.values
        if form.independent(v[4]) or (v[0] and v[0].casefold() != system.casefold()):
            skipped["无需匹配或其他系统"] += 1
            continue
        result = _source(r)
        if result is None:
            skip("来源表达式待核实", r, token)
            continue
        table, field = result
        t = table.casefold()
        target = r.fixed[2]
        desc = label(r.fixed[3])
        options = physical.get((t, (field or target).casefold()), [])
        reason = "明确来源" if field else "目标英文名一致"
        if not field and desc and options:
            # A known disagreement in business meaning must not be silently resolved by spelling.
            lookup = t, target.casefold()
            if lookup not in ambiguous:
                business = defaultdict(list)
                for option in options:
                    if option["name"]:
                        business[label(option["name"])].append(option)
                ambiguous[lookup] = business
            business = ambiguous[lookup]
            if desc in business:
                options = business[desc]
                reason = "目标中英文名一致"
            elif business:
                skip("同名异义", r, token)
                continue
        if not options and not field and desc:
            options = names.get((t, desc), [])
            reason = "目标中文名一致"
        if len(options) != 1:
            skip("同名多义" if options else "未匹配", r, token)
            continue
        col = options[0]
        source_type = col["datatype"]
        original = engine._parse_type(source_type)
        if not original or v[3] and engine._parse_type(v[3]) != original:
            skip("源类型需核实", r, token)
            continue
        candidate = [system, col["table_name"], col["field"], source_type]
        updates = {i: x for i, x in enumerate(candidate) if x and not v[i]}
        if (
            not v[4]
            and not any(v[5:])
            and reason in ("明确来源", "目标中英文名一致")
            and original == engine._parse_type(r.fixed[4])
            and field.casefold() in ("", target.casefold())
            and (not desc or label(col["name"]) == desc)
        ):
            updates[4] = "直取"
        if not updates:
            skipped["无需补录"] += 1
            continue
        changes[token] = updates
        hints[token] = (
            f"{reason} · {system} V{asset['version']} 第 {col['line']} 行 · {col['table_name']}.{col['field']} {col['name']} {source_type}"
        )
    return (
        changes,
        hints,
        concerns,
        dict(
            id=asset["id"], system=system, version=asset["version"], digest=asset["digest"], skipped=skipped
        ),
    )

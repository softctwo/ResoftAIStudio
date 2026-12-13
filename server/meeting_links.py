"""Resolve approved, dictionary-bound equijoins from a meeting. No free-form SQL."""

from __future__ import annotations
import re
import unicodedata
from collections import defaultdict
from . import mapping_engine as engine


def norm(s):
    return unicodedata.normalize("NFKC", s).casefold().strip()


def entries(origin, columns, related):
    return [(origin, columns)] + [(t["origin"], t["columns"]) for t in related]


def columns(ctx):
    if not ctx.related:
        return ctx.columns
    return [
        c | dict(field=origin["table"] + "." + c["field"], table=origin["table"], physical=c["field"])
        for origin, items in entries(ctx.origin, ctx.columns, ctx.related)
        for c in items
    ]


def token(ctx, table, field):
    return f"{table}.{field}" if field and ctx.related else field


def registry(ctx):
    return {
        token(ctx, o["table"], c["field"]): (o, c)
        for o, cols in entries(ctx.origin, ctx.columns, ctx.related)
        if o
        for c in cols
    }


def multi_reader(cols):
    full = {}
    physical = defaultdict(set)
    for i, c in enumerate(cols):
        full[norm(c["field"])] = i
        physical[norm(c["physical"])].add(i)

    def read(s):
        # Consume a dotted token as a whole, never match a different system by its suffix.
        text = norm(s)
        matches = set()
        for key in re.findall(r"[a-z_$#][a-z0-9_$#]*(?:\.[a-z_$#][a-z0-9_$#]*)*", text):
            if "." in key:
                if key in full:
                    matches.add(full[key])
            else:
                matches.update(physical.get(key, ()))
        for key in re.findall(r"(?:^|[\s,:、(])([\w#$]+(?:\.[\w#$]+){1,3})(?=$|[\s,。、)])", text):
            if key in full:
                matches.add(full[key])
        return matches, bool(matches)

    return read


def read_priority(text, cols, reader):
    """Only recognize a fallback on raw NULL, not conditional overrides."""
    pattern = r"(?:优先取(?:自)?|先取(?:自)?|优先使用)\s*([\w.#$]+)\s*[,、 ]*\s*(?:原值|主值|该值)?(?:为|是)?(?:空值?|null)时(?:再|才|则)?(?:取自?|改取|使用)\s*([\w.#$]+)"
    m = re.search(pattern, norm(text))
    if not m:
        return None
    a, b = [reader(v)[0] for v in m.groups()]
    if len(a) != 1 or len(b) != 1:
        return None
    left, right = next(iter(a)), next(iter(b))
    if left == right or norm(cols[left]["field"]) != m[1] or norm(cols[right]["field"]) != m[2]:
        return None
    return left, right


def _prefix(table):
    return r"(?<![a-z0-9_$.#])" + re.escape(norm(table)) + r"\s*\.\s*"


def _identifier(cols):
    # Match the field as a token to avoid accepting a prefix like ID for ID_2.
    return {norm(c["field"]): c for c in cols}


def _risks(orig, keys, right):
    result = []
    if not orig["id"]:
        result.append("手工登记的关联表，需与数据负责人核实")
    pk = {norm(c["field"]) for c in right.values() if c["key"] == "Y"}
    if not pk or not pk.issubset({norm(b["field"]) for _, b in keys}):
        result.append("关联键未覆盖已登记主键，请以唯一性检查和联调为准")
    for a, b in keys:
        left_type, right_type = engine._parse_type(a["type"]), engine._parse_type(b["type"])
        if not left_type or not right_type or left_type.family != right_type.family:
            result.append(f"{a['field']} 与 {b['field']} 类型需核实，文件按文本精确匹配")
        if b["nullable"] != "N":
            result.append(b["field"] + " 未声明非空")
        if a["nullable"] != "N":
            result.append(a["field"] + " 可能缺失，确认未命中处理")
    return result


def proposal(lines, main, base, other, cols):
    from . import meeting_notes

    m, o = main["table"], other["table"]
    left, right = _identifier(base), _identifier(cols)
    table = re.compile(r"(?<![a-z0-9_$.#])" + re.escape(norm(o)) + r"(?![a-z0-9_$#])")
    field = r"([\w#$]{1,64})(?![a-z0-9_$#])"
    pair = re.compile(_prefix(m) + field + r"\s*(?:=|等于|对应)\s*" + _prefix(o) + field)
    options = []
    for n, raw in enumerate(lines, 1):
        text = norm(raw)
        if not table.search(text) or not re.search(r"关联|连接|联接|join|联合唯一|匹配键|连接键", text):
            continue
        problems = []
        if (
            meeting_notes.UNCERTAIN.search(text)
            or meeting_notes.NEGATIVE.search(text)
            or re.search(
                r"不确认|不唯一|非唯一|未核实|无法确认|不[做用]?左|不保留|多对多|一对多|内联|右联|全联|丢弃|过滤|排除|[<>!≠]|或|其中|额外|改成|覆盖原|此处未|暂时|暂用|不确认|不采用|不做|非左|未做|(?<![a-z0-9_])or(?![a-z0-9_])|手工调|考核|人工调",
                text,
            )
        ):
            problems.append("条件有分歧、含额外筛选或尚未确认")
        if not re.search(r"(?:业务|最终|双方|书面|共同|重新)确认|确认无误|补访答复", text):
            problems.append("缺少明确的业务确认")
        if not re.search(r"左(?:关联|连接|联接)|left (?:outer )?join", text):
            problems.append("未明确左关联")
        if not re.search(
            r"(?:关联表|右表|联合|组合|键|维表|记录|该表|全表|"
            + re.escape(norm(o))
            + r")\s*(?:内|中|侧|上|中组合|的组合|必须|应|需|保持|保证|为|按键|按组合键|在表内|复合键){0,3}唯一(?!性待)",
            text,
        ):
            problems.append("未确认关联表按键唯一")
        if not re.search(
            r"(?:未命中|无匹配|匹配不到|无对应|未匹配)(?:时|记录|的记录|后|仍|也|则|要|将|[, ]|需){0,6}(?:保留主表|保留原记录|关联字段留空|关联值留空|留空|保留左表)",
            text,
        ):
            problems.append("缺少未命中时保留主表的处理说明")
        pairs = pair.findall(text)
        if (
            not 1 <= len(pairs) <= 8
            or len({a for a, _ in pairs}) != len(pairs)
            or len({b for _, b in pairs}) != len(pairs)
            or re.search(
                r"=|等于|对应键|\b(?:and|where|on)\b\s*(?:\w+\.)+\w+|[.][a-z0-9_$#]+", pair.sub(" ", text)
            )
        ):
            problems.append("请逐对写明 1 至 8 组主表.字段 = 关联表.字段，不得重复或附加表达式")
        keys = []
        for a, b in pairs[:8]:
            if a not in left or b not in right:
                problems.append("两侧字段未在各自来源表登记")
            else:
                keys.append((left[a], right[b]))
        options.append((n, keys, problems, bool(re.search(r"(?:最终|重新)确认", text))))
    if options:
        line, keys, errors, final = options[-1]
        if not final and any(k != keys or p for _, k, p, _ in options[:-1]):
            errors.append("存在不同关联说法，请追加最终确认段")
    else:
        line, keys, errors = 0, [], ["缺少该表的关联原话"]
    return dict(
        origin=other,
        size=len(cols),
        line=line,
        refs=[v[0] for v in options],
        left=",".join(a["field"] for a, _ in keys),
        right=",".join(b["field"] for _, b in keys),
        errors=list(dict.fromkeys(errors)),
        risk=_risks(other, keys, right),
    )


def analyze(ctx):
    return [
        proposal(ctx.text, ctx.origin, ctx.columns, link["origin"], link["columns"]) for link in ctx.related
    ]


# Persist every decision in existing workbook columns so generated SQL, replay and lineage share one contract.
def selections(ctx, plan):
    values = plan.get("joins", [])
    if not isinstance(values, list) or len(values) != len(ctx.related):
        raise ValueError("关联表范围已变化，请重新研判")
    clean = []
    for definition, item in zip(ctx.related, values, strict=True):
        t = definition["origin"]["table"]
        if not isinstance(item, dict) or item.get("table") != t:
            raise ValueError("请选择原访谈的关联表")
        clean.append(dict(table=t, ack=item.get("ack") is True))
    return clean


def allocate(ctx, plan, analysis, catalogue, refs):
    """Freeze each used edge once, preferring explicit fallback fields over an extra main row."""
    if not ctx.related:
        return {}, {}, []
    base = ctx.origin["table"]
    known = {item["origin"]["table"] for item in ctx.related}
    taken = defaultdict(list)
    assigned = defaultdict(list)
    retained = defaultdict(list)
    slots = []
    for f, p in zip(ctx.fields, plan["picks"], strict=True):
        if p["action"] == "待追问":
            continue
        previous = f["prior"]
        if p["action"] == "保留原值":
            table = previous[1]
            if table and table != base:
                taken[table].append(f["id"])
            if previous[7]:
                fallback = token(ctx, previous[6], previous[7])
                if fallback not in catalogue:
                    raise ValueError("保留的备用字段不在本次访谈范围")
                refs[fallback] = catalogue[fallback]
            if previous[6]:
                taken[previous[6]].append(f["id"])
                if previous[8] or previous[9]:
                    retained[previous[6]].append((f["id"], previous))
            if table and (
                table != base and table not in known or token(ctx, table, previous[2]) not in catalogue
            ):
                raise ValueError(f["field"] + " · 保留的来源不在本次访谈范围内")
            if table:
                orig, c = catalogue[token(ctx, table, previous[2])]
                if orig["system"] != previous[0]:
                    raise ValueError(f["field"] + " · 保留项的来源系统与本次字典不同")
                refs[token(ctx, table, previous[2])] = (orig, c)
            continue
        if p["field"] not in catalogue:
            continue
        orig, _ = catalogue[p["field"]]
        t = orig["table"]
        if p["rule"] == "优先级":
            backup = catalogue.get(p.get("backup"))
            if t != base or not backup or backup[0]["table"] not in known:
                raise ValueError(f["field"] + " · 优先级必须先取主表，再选已登记的关联表备用字段")
            child = backup[0]["table"]
            taken[child].append(f["id"])
            assigned[child].append(f["id"])
        elif t != base:
            taken[t].append(f["id"])
        else:
            slots.append(f["id"])
    if set(taken) - known:
        raise ValueError("保留的关联未纳入本次访谈，请先核实来源表")
    anchors = {}
    trace = {}
    proof = []
    for j, decision in zip(analysis["joins"], plan["joins"], strict=True):
        o = j["origin"]
        t = o["table"]
        if not taken[t]:
            if decision["ack"]:
                raise ValueError(t + " · 尚无已采用的关联取值，请先核实字段或取消关联确认")
            continue
        if j["errors"]:
            raise ValueError(
                t + " · " + "；".join(j["errors"][:3]) + "。请补充确认原话或将相关字段设为待追问"
            )
        if not decision["ack"]:
            raise ValueError(t + " · 请确认关联键、唯一性和未命中处理")
        for a, b in engine.key_pairs(j["left"], j["right"]):
            for field in [token(ctx, base, a), token(ctx, t, b)]:
                refs[field] = catalogue[field]
        for fid, old in retained[t]:
            if old[1] != base or (
                ",".join(engine.join_columns(old[8])).casefold(),
                ",".join(engine.join_columns(old[9])).casefold(),
            ) != (j["left"].casefold(), j["right"].casefold()):
                raise ValueError(t + " · 原关联键与新确认的条件不同，请重新采用对应的主表字段")
        for fid in assigned[t]:
            anchors[fid] = j
        if not retained[t] and not assigned[t]:
            if not slots:
                raise ValueError(t + " · 请至少采用一个独立的主表字段来登记这组关联键")
            fid = slots.pop(0)
            assigned[t].append(fid)
            anchors[fid] = j
        for fid in [*taken[t], *assigned[t]]:
            trace[fid] = j
        proof.append(
            j
            | dict(fields=list(dict.fromkeys(taken[t])), anchors=[*assigned[t], *[k for k, _ in retained[t]]])
        )
    return anchors, trace, proof

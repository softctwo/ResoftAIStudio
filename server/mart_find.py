"""Locate fields and prepare questions using only registered, project-scoped metadata.

Search never opens the business database, calls a model or creates a read permit.
The operator must still pick a view, preview a question and approve the read.
"""

from __future__ import annotations

import re
from collections import Counter

from . import dbx_connector as cx, mart_agent, mart_query
from .workbench import checked

PAGE = 12
LAYERS = {
    "source": {"上游", "上游系统", "源", "源系统", "源表"},
    "mart": {"集市", "数据集市", "集市明细", "集市层"},
    "report": {"指标", "报表", "报表指标", "指标层"},
    "wire": {"报文", "明细报文", "报送明细", "报文层"},
}
VIEW = r"(?:数据表|视图|表)"
FIELD = r"(?:字段|列)"
NAMES = r"(?:有哪些|有什么|包含哪些|有哪几[张个]?|有什么样的|都有哪些)"
QUANTITY = r"(?:哪些|哪几[张个]?|哪个|哪张|哪一[张个]?)"
UNIT = r"(?:的)?(?:金额)?单位(?:是(?:什么|多少|元还是分)|如何|怎么填)?"
PREFIXES = r"(?:请帮我|帮我|请问|请|想知道|我想知道)"
FIELDS = re.compile(r"(?:查找|找|查|列出|搜索|查看)" + FIELD + r"[ ：:]*")
VIEWS = re.compile(r"(?:查找|找|查|列出|搜索|查看)" + VIEW + r"[ ：:]*")


def _named(text):
    """Only explicit source selectors can forward an untouched question."""
    for pattern in (
        r"[【\[]([^】\]]+)[】\]][，,:：\s]*(.+)",
        r"(?:在|从)(.+)(?:中|里)[，,:：\s]*(.+)",
    ):
        m = re.fullmatch(pattern, text)
        if m:
            return m[1].strip(), m[2].strip()
    return "", text


def _units(text):
    # “金额单位” is a request about the bound amount even for an opaque physical column.
    m = re.fullmatch(r"(.*?)(?:的)?(?:是|用的?是?)?(?:什么)?" + UNIT, text)
    return None if not m else m[1].strip()


def _intent(text):
    """Separate the subject from the field names. Never interpret a field list as a query."""
    name, text = _named(text)
    criteria = re.fullmatch(r"(.*?)" + NAMES + FIELD, text)
    if criteria:
        return "columns", name or criteria[1], ""
    match = VIEWS.match(text)
    if match:
        return "views", text[match.end() :], ""
    if re.fullmatch(
        r"(?:列出|显示|查看)?(?:全部|所有|可查|已授权|已登记)?(?:的)?" + VIEW + r"列表",
        text,
    ):
        return "views", name, ""
    subset = re.fullmatch(r"(.*?)" + NAMES + VIEW, text)
    if subset:
        return "views", name or subset[1], ""
    if text in {"全部表", "所有表", "可查视图", "找表找字段", "查字典"}:
        return "views", name, ""
    match = FIELDS.match(text)
    if match:
        return "fields", name, text[match.end() :]
    for pattern in (
        r"(.+?)(?:字段|列)?(?:分别)?(?:出现|存在)?在"
        + QUANTITY
        + VIEW
        + r"(?:中|里|上)?",
        r"(?:找出|查找|查询|列出)?(?:同时)?(?:含有|包含|有)(.+?)(?:字段)?的" + VIEW,
    ):
        m = re.fullmatch(pattern, text)
        if m:
            return "fields", name, m[1]
    reverse = re.fullmatch(
        r"(.*?)"
        + QUANTITY
        + VIEW
        + r"(?:中|里)?(?:同时|都)?(?:包含|含有|有)(.+?)(?:字段)?",
        text,
    )
    if reverse:
        return "fields", name or reverse[1], reverse[2]
    unit = _units(text)
    if unit is not None:
        return "units", name, unit
    title = re.fullmatch(
        r"(.+?)(?:的)?(?:字段名?|列名?|物理(?:字段|列)名?)(?:是(?:什么|哪[个一]?[列个]?)|叫(?:什么|啥)|怎么写)",
        text,
    )
    if title:
        return "fields", name, title[1]
    if text.endswith("叫什么"):
        return "fields", name, text[:-3]
    if name:
        return "route", name, text
    return "fields", "", re.sub(r"^(?:查字典|查询字典)[ ：:]*", "", text)


def _names(v):
    table = v["table"]
    return {
        v["label"].casefold(),
        table.casefold(),
        (v["schema"] + "." + table).casefold() if v["schema"] else table.casefold(),
        v["id"].casefold(),
    }


def _select(views, name, partial):
    if not name:
        return views
    name = name.casefold()
    # Exact labels and layer selectors can collide. Keep both visible.
    found = [v for v in views if name in _names(v) or name in LAYERS[v["layer"]]]
    if found or not partial:
        return found
    return [v for v in views if any(name in x for x in _names(v))]


def _subject(views, mode, name, target):
    target = target.strip()
    if mode not in ("fields", "units"):
        return name.strip(), target
    if not name and target:
        if "的" in target:
            left, right = target.split("的", 1)
            if left and _select(views, left.strip(), False):
                return left.strip(), right.strip()
        if mode == "units" and _select(views, target, False):
            return target, ""
        # Support “信贷系统余额单位是什么”, but never discard an unknown qualifier.
        for idx in range(len(target) - 1, 0, -1):
            left, right = target[:idx], target[idx:]
            if right in ("余额", "贷款余额", "金额", "指标值") and _select(
                views, left, False
            ):
                return left, right
    return name.strip(), target


def _terms(target, views):
    if not target:
        return []
    if any(
        target.casefold() in {c.casefold(), v["titles"].get(c, "").casefold()}
        for v in views
        for c in v["columns"]
    ):
        return [target]
    terms = list(
        dict.fromkeys(s.strip() for s in re.split(r"[、,，]|以及|和|与", target))
    )
    if "" in terms or len(terms) > 6:
        raise ValueError("可同时查找 1 至 6 个字段，请用顿号分隔")
    return terms


def _match(view, roles, term, units):
    # Do not broaden a physical identifier to every differently named column of the same role.
    needle = term.casefold()
    found = {}
    for c in view["columns"]:
        title = view["titles"].get(c, "").casefold()
        role = roles.get(c)
        if units and role != "value":
            continue
        if needle == c.casefold():
            found[c] = "物理列名"
        elif needle == title:
            found[c] = "业务名称"
        elif needle in c.casefold() or needle in title:
            found[c] = "名称包含"
        elif (
            role
            and not term.isascii()
            and (
                term in mart_agent.question_aliases(view, role, c)
                or (role == "value" and term == "金额")
            )
        ):
            found[c] = "角色近义词"
    return found


def _proposals(v, column, role):
    org = v["scope"]["org"]
    fields = mart_query.roles(v)
    if not column or role in {"org", "day", "batch"}:
        yield "按机构计数", "count", "", [org], "按机构统计笔数"
        return
    if role == "value":
        if fields.get("currency") and (v["layer"] != "report" or fields.get("key")):
            yield "分币种汇总", "sum", column, [
                org,
                fields["currency"],
            ], "按机构和币种汇总{}"
        yield "检查格式", "badAmount", column, [org], "按机构检查{}格式"
    if role in ("key", "second"):
        yield "查重复", "duplicate", column, [], "查重复{}"
    yield "查空值率", "nullRate", column, [org], "按机构统计{}空值率"
    if role != "value":
        yield "分组计数", "count", "", [column], "按{}统计笔数"


def _suggestions(v, column, role):
    """Keep a proposed question only if the standard parser recovers the chosen column."""
    title = v["titles"].get(column, "")
    proposals = []
    for label, kind, target, groups, template in _proposals(v, column, role):
        for name in dict.fromkeys([title, column]):
            if not name and column:
                continue
            text = template.format(" " + name + " ")
            try:
                intent = mart_query.interpret(v, text, False)
            except ValueError:
                continue
            if (
                intent["operation"] == kind
                and intent["field"] == target
                and intent["groups"] == groups
                and not intent["filters"]
            ):
                proposals.append(dict(label=label, text=text))
                break
    return proposals


def _columns(view, mode, terms):
    fields = {v: k for k, v in mart_query.roles(view).items()}
    if mode in ("route", "views"):
        return [dict(id=view["id"], column="", role="", reason="", source="")]
    searches = [_match(view, fields, term, mode == "units") for term in terms]
    if not all(searches):
        return []
    rows = []
    for c in view["columns"]:
        role = fields.get(c, "")
        if mode == "units" and role != "value":
            continue
        hits = [group[c] for group in searches if c in group]
        if searches and not hits:
            continue
        source = ""
        if role:
            if c in view["scope"].values():
                source = "范围字段"
            elif view.get("bound"):
                source = "联测口径"
            elif c in view["fields"].values():
                source = "登记口径"
            else:
                source = "名称推断"
        rows.append(
            dict(
                id=view["id"],
                column=c,
                role=role,
                reason="、".join(dict.fromkeys(hits)),
                source=source,
            )
        )
    return rows


def find(profile, body):
    if set(body) - {
        "actor",
        "project",
        "op",
        "profile",
        "question",
        "bindings",
        "stamp",
        "page",
        "view",
    }:
        raise ValueError("查找只接受当前项目的已登记字典和检索词")
    if body.get("stamp") != cx.digest(profile):
        raise ValueError("项目字典已变动，请刷新项目后重新查找")
    bindings = body.get("bindings", {})
    if not isinstance(bindings, dict) or set(bindings) - {
        v["id"] for v in profile["views"]
    }:
        raise ValueError("请仅使用当前项目内的视图口径")
    views = [
        mart_query.with_binding(v, bindings.get(v["id"])) for v in profile["views"]
    ]
    page = body.get("page", 0)
    if type(page) is not int or page < 0:
        raise ValueError("查找页码无效")
    question = checked(body.get("question", ""), 240).rstrip("。？?！!").strip()
    if "view" in body:
        views = [cx.find(dict(views=views), body["view"])]
        mode, subject, target = "columns", views[0]["label"], ""
    else:
        question = re.sub("^" + PREFIXES, "", question).strip()
        mode, subject, target = _intent(question or "有哪些表")
        subject, target = _subject(views, mode, subject, target)
        views = _select(views, subject, mode == "views")
    terms = _terms(target, views) if mode in ("fields", "units") else []
    if mode == "fields" and not terms:
        raise ValueError("请填写要找的业务名称或物理字段")
    matches = []
    by_id = {v["id"]: v for v in views}
    for v in views:
        matches.extend(_columns(v, mode, terms))
    counts = Counter(m["id"] for m in matches)
    units = sorted({by_id[m["id"]]["unit"] for m in matches if m["role"] == "value"})
    start = page * PAGE
    items = matches[start : start + PAGE]
    if page and not items:
        raise ValueError("没有更多匹配结果，请重新查找")
    for item in items:
        v = by_id[item["id"]]
        item.update(unit=v["unit"], matches=counts[item["id"]])
        if mode == "route":
            item["actions"] = [dict(label="带入问句", text=target)]
        else:
            item["actions"] = _suggestions(v, item["column"], item["role"])
    return dict(
        items=items,
        views=len(counts),
        count=len(matches),
        mode=mode,
        page=page,
        size=PAGE,
        subject=subject,
        terms=terms,
        units=units,
        question=target if mode == "route" else "",
    )

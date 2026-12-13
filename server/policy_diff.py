"""Conservative alignment of two *selected* policy texts.

A match proposes a reading order. It does not assign legal meaning to missing
pages, change project requirements, or carry forward acceptance signatures.
"""

from __future__ import annotations
from collections import Counter, defaultdict
from difflib import SequenceMatcher
import re
from .policy_enhanced import _ARTICLE
from .intake import digest, encode

RULES = [
    (
        "日期与时点",
        r"\d{4}\s*[-年/]\s*\d{1,2}\s*[-月/]\s*\d{1,2}\s*日?|当日|上月末|季末|年末|次日|月末|生效|施行|废止|过渡期",
    ),
    (
        "金额与单位",
        r"亿(?:元|人民币)|万(?:元|人民币)|千元|百元|人民币|美元|欧元|元|角|分(?:为单位|计价)|百分比|百分点|基点|%|‰|％|CNY|USD|EUR",
    ),
    (
        "频率与期限",
        r"每日|每月|每周|每季(?:度)?|每年|按日|按月|按周|按季(?:度)?|按年|日度|月度|年度|年报|季报|月报|周报|日报|[零一二三四五六七八九十百两\d]+(?:个)?(?:自然日|工作日|日内|天内|个月|小时)",
    ),
    (
        "数值与精度",
        r"[+-]?\d+(?:[.,，]\d+)*|[一二三四五六七八九十百两][一二三四五六七八九十百千万亿两]*(?:位|笔|成|倍|元)|四舍五入|截断|向上取整|向下取整|小数点",
    ),
    (
        "适用与约束",
        r"不适用|适用于?|不含|含有|包含|不纳入|纳入|排除|除外|无需|免报|不再|禁止|不得|不应|必须|应当|必填|选填|可为空|不能为空|允许|严禁|仅限|至少|最多|不超过|不低于|不大于|不少于|不小于|超过|大于|小于|等于|高于|低于|[<>≤≥＝=]+",
    ),
    ("表号与标识", r"[a-zA-Z][a-zA-Z_0-9.]*\d[a-zA-Z_0-9.]*|[a-zA-Z]\w*_[a-zA-Z_0-9]+"),
]
RX = [(k, re.compile(r)) for k, r in RULES]
HINTS = {
    "日期与时点": "核实生效期、存量过渡和首次报送日，分开验证新旧批次。",
    "金额与单位": "核对字段单位与换算方向，用同一笔明细复算汇总和勾稽。",
    "频率与期限": "重查日历、数据截止时点和任务调度，补充边界日期用例。",
    "数值与精度": "复核阈值、精度和取整顺序，增加等于及上下边界测试。",
    "适用与约束": "确认适用机构、豁免条件及强制程度，补测正例与反例。",
    "表号与标识": "核对报表、接口和字段标识，沿映射确认受影响的取数与校验。",
}
ONLY_OLD = "仅对照版"
ONLY_NEW = "仅当前版"


def body(row):
    text = row["text"]
    m = _ARTICLE.match(text)
    return text[m.end() :].lstrip() if m else text


def _tokens(text):
    s = re.sub(r"\s+", "", text.casefold())
    return {s[i : i + 2] for i in range(len(s) - 1)}


def _signal(old, new):
    left = "\n".join(body(x) for x in old)
    right = "\n".join(body(x) for x in new)
    out = []
    for label, pattern in RX:
        a, b = [pattern.findall(s) for s in (left, right)]
        if a != b:
            before = list((Counter(a) - Counter(b)).elements())
            after = list((Counter(b) - Counter(a)).elements())
            if not before and not after:
                before, after = a, b
            out.append(dict(label=label, before=before[:12], after=after[:12], hint=HINTS[label]))
    return out


def highlights(before, after):
    if len(before) * len(after) > 160_000:
        # Avoid quadratic matching on repeated long clauses.
        n = 0
        for a, b in zip(before, after):
            if a != b:
                break
            n += 1
        m = 0
        for a, b in zip(before[n:][::-1], after[n:][::-1]):
            if a != b:
                break
            m += 1
        return [
            [[s[:n], False], [s[n : len(s) - m], True], [s[len(s) - m :], False]] for s in [before, after]
        ]
    spans = [[], []]
    for tag, a, b, c, d in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if a != b:
            spans[0].append([before[a:b], tag != "equal"])
        if c != d:
            spans[1].append([after[c:d], tag != "equal"])
    return spans


def identifier(a, b):
    return digest(encode([a, b]))[:24]


def _category(old, new):
    if not old:
        return ONLY_NEW
    if not new:
        return ONLY_OLD
    if len(old) > 1 and len(new) > 1:
        return "重组"
    if len(old) > 1:
        return "合并"
    if len(new) > 1:
        return "拆分"
    a, b = old[0], new[0]
    if a["text"] == b["text"] and a["article"] == b["article"]:
        return "未改文"
    if body(a) == body(b) and a["article"] != b["article"]:
        return "条号变化"
    return "修订"


def _best(pairs, side):
    choices = defaultdict(list)
    for a, b, score in pairs:
        choices[(a, b)[side]].append((score, (b, a)[side]))
    return {k: sorted(options, reverse=True) for k, options in choices.items()}


def _unique(options):
    return len(options) == 1 or options[0][0] - options[1][0] >= 10


def _soft(left, right):
    # Inverted bigram index. A title or a clause number alone never determines a pairing.
    postings = defaultdict(list)
    terms = {}
    for key, r in right.items():
        grams = _tokens(body(r))
        terms[key] = grams
        for g in grams:
            postings[g].append(key)
    pairs = []
    for a, row in left.items():
        grams = _tokens(body(row))
        if len(grams) < 3:
            continue
        shared = Counter(k for g in grams for k in postings[g])
        for b, n in shared.items():
            if n < 3:
                continue
            match = 200 * n // (len(grams) + len(terms[b]))
            if match >= 32:
                pairs.append((a, b, match))
    return _best(pairs, 0), _best(pairs, 1)


def align(old, new, manual=()):
    result = []
    left = {r["id"]: r for r in old}
    right = {r["id"]: r for r in new}

    def group(aa, bb, method, score=0, options=None):
        a = [left.pop(i) for i in aa]
        b = [right.pop(i) for i in bb]
        kind = _category(a, b)
        signals = [] if kind in ("未改文", "条号变化") else _signal(a, b)
        important = bool(signals) or kind in (ONLY_OLD, ONLY_NEW, "拆分", "合并", "重组")
        result.append(
            dict(
                key=identifier(aa, bb),
                kind=kind,
                before=aa,
                after=bb,
                method=method,
                score=score,
                signals=signals,
                options=options or [],
                important=important,
            )
        )

    for rule in manual:
        group(
            rule["before"],
            rule["after"],
            rule.get("method", "人工核对"),
            rule.get("score", 0),
            rule.get("options"),
        )
    for keyer, label in (
        (lambda r: (r["article"], r["text"]), "条号与原文"),
        (lambda r: body(r), "正文一致"),
    ):
        a = Counter(map(keyer, left.values()))
        b = Counter(map(keyer, right.values()))
        lookup = {keyer(r): i for i, r in right.items()}
        for i, row in list(left.items()):
            key = keyer(row)
            if key and a[key] == 1 and b[key] == 1:
                group([i], [lookup[key]], label, 100)
    a, b = _soft(left, right)
    # Boilerplate may generate hundreds of similar candidates. Prefer the same
    # unique article only with strong support on both sides, never by number alone.
    old_articles = Counter(r["article"] for r in old)
    new_articles = Counter(r["article"] for r in new)
    article_map = {r["article"]: key for key, r in right.items() if r["article"]}
    for x, choices in a.items():
        article = left[x]["article"]
        y = article_map.get(article)
        if not y or old_articles[article] != 1 or new_articles[article] != 1 or y not in b:
            continue
        score = next((n for n, k in choices if k == y), 0)
        if score >= 65 and score >= max(choices[0][0], b[y][0][0]) - 2:
            group([x], [y], "同条号与正文", score)
    for x, choices in a.items():
        if x not in left:
            continue
        score, y = choices[0]
        same = left[x]["article"] and y in right and left[x]["article"] == right[y]["article"]
        if score < (45 if same else 62) or y not in right or b[y][0][1] != x:
            continue
        if _unique(choices) and _unique(b[y]):
            group([x], [y], "双向近似", score)
    remaining = set(left)
    for x in list(left):
        options = [{"id": y, "score": score} for score, y in a.get(x, []) if y in right][:4]
        group([x], [], "未配对", options=options)
    for y in list(right):
        options = [{"id": x, "score": score} for score, x in b.get(y, []) if x in remaining][:4]
        group([], [y], "未配对", options=options)
    pos = {r["id"]: r["ordinal"] for r in old + new}
    result.sort(key=lambda r: (pos[(r["after"] or r["before"])[0]], not r["after"]))
    return result

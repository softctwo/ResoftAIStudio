"""Blind first-pass mapping from source and target definitions only.

This output is a set of review hypotheses, never a mapping, a join condition or
a permission to run ETL. No prior assets, gold labels, mapping notes or examples.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
import math
import re

from . import (
    agent_discover as discover,
    agent_dimensions as dim,
    source_rank as rank,
    agent_fields,
    agent_source_scope,
    agent_priority,
)

LIMIT = 12
# Very frequent tokens cannot trigger fuzzy search across an entire data mart.
MAX_POSTINGS = 600
MAX_POOL = 1500
MAX_FIELD_TABLES = 80
MAX_CONTEXT_TABLES = 32
MAX_CONTEXT_PAIRS = 4096
REPORT = re.compile(
    r"^(?:(?:报告|报送|数据|统计|采集|基准)(?:日|日期)|报告期末日)$|^(?:asofdate|reportdate|datadate)$", re.I
)
BRACKETS = re.compile(r"[(（][^()（）]{1,20}[)）]")
NOT_TOPIC = re.compile(r"(?:明细信息|基本信息|信息|清单|资料|数据|表)+$")
CONFLICTS = (
    ("借方", "贷方"),
    ("收入", "支出"),
    ("流入", "流出"),
    ("转入", "转出"),
    ("买入", "卖出"),
    ("起始", "终止"),
    ("开户", "销户"),
    ("发放", "到期"),
    ("期初", "期末"),
    ("余额", "发生额"),
    ("姓名", "证件"),
    ("本金", "利息"),
    ("利率", "利息"),
    ("币种", "金额"),
    ("人民币", "外币"),
    ("付方", "收方"),
    ("贷款", "存款"),
    ("逾期", "正常"),
    ("本币", "原币"),
)


def grams(s):
    return frozenset(s[i : i + 2] for i in range(len(s) - 1))


def topic(text):
    return NOT_TOPIC.sub("", rank.SEPARATOR.sub("", rank.label(text)))


def plain(s):
    return dim.core(BRACKETS.sub("", rank.label(s)))


@dataclass(frozen=True)
class Term:
    word: str
    name: str
    core: str
    parts: frozenset
    unit: str
    concepts: frozenset
    leaf: str
    inferred: bool

    @classmethod
    def of(cls, c):
        word, name = rank.aliases(c["field"], c["name"])
        inferred = not name and dim.gloss(c["field"])
        core = plain(c["name"] or inferred or "")
        return cls(
            word,
            name,
            core,
            grams(core),
            discover.unit(c["field"], c["name"]),
            frozenset(dim.concepts(core)),
            dim.leaf(core),
            bool(inferred),
        )

    def tokens(self):
        if len(self.word) >= 2:
            yield "word", self.word
        if len(self.name) >= 2:
            yield "name", self.name
        if len(self.core) >= 2:
            yield "core", self.core
        for c in self.concepts:
            yield "concept", c
        for p in self.parts:
            yield "part", p


def affinity(a, b):
    """A bounded, explainable signal. Never treat a matching physical alias as proof."""
    code = bool(len(a.word) > 1 and a.word == b.word)
    if code and (a.inferred or b.inferred):
        return 96, "物理名或常用缩写一致"
    if a.name == b.name and len(a.name) > 1:
        return (110, "物理名与中文名一致") if code else (99, "中文名一致")
    if any(
        (x in a.name and y in b.name or y in a.name and x in b.name)
        and not (x in a.name and y in a.name or x in b.name and y in b.name)
        for x, y in CONFLICTS
    ):
        return 0, "方向、期间或业务量不同"
    if a.core == b.core and len(a.core) > 1:
        return (98 if code else 92), "去除括注或规范术语后一致"
    if (
        dim.DIRECTION.search(a.core)
        and dim.DIRECTION.search(b.core)
        and dim.DIRECTION.search(a.core)[0] != dim.DIRECTION.search(b.core)[0]
    ):
        return 0, "币种方向冲突"
    if a.concepts & b.concepts:
        return 76, "同类业务概念，核对限定条件"
    if a.leaf and b.leaf and a.leaf != b.leaf:
        return 0, "字段角色冲突"
    shared = len(a.parts & b.parts)
    if code:
        if a.core and b.core and not shared:
            return 61, "物理名相同，中文含义有差异"
        return 96, "物理名或常用缩写一致"
    if not shared:
        return 0, ""
    small, large = sorted((a.core, b.core), key=len)
    if len(small) >= 2 and small in large:
        return (65 if len(small) == 2 else 73) + int(15 * len(small) / len(large)), "业务名称含限定词"
    dice = 2 * shared / (len(a.parts) + len(b.parts))
    if shared >= 2 and dice >= 0.48:
        return 44 + round(40 * dice), "业务词组相近"
    return 0, ""


@dataclass(frozen=True)
class Match:
    score: int
    table: tuple[str, str]
    field: str
    why: str

    def ref(self):
        return [*self.table, self.field]


def order(m):
    return (-m.score, m.table, m.field)


def relation(goal, title):
    if not goal or not title:
        return 0
    if goal == title:
        return 5
    a, b = grams(goal), grams(title)
    if not a or not b:
        return 0
    return 4 * len(a & b) / (len(a) + len(b))


class Catalog:
    def __init__(self, columns):
        self.cols = {}
        self.labels = {}
        self.keys = defaultdict(set)
        self.postings = defaultdict(list)
        self.terms = {}
        self.archive = set()
        self.by_name = defaultdict(set)
        self.period = {}
        self.tables = defaultdict(list)
        self.by_suffix = defaultdict(set)
        self.relations = defaultdict(set)
        self._keys = {}
        for c in sorted(columns, key=lambda v: (v["system"], v["table"], v["field"])):
            key = (c["system"], c["table"])
            rid = (*key, c["field"])
            if not all(rid) or rid in self.cols:
                raise ValueError("源字段必须能以系统、表、列唯一定位")
            self.cols[rid] = c
            self.tables[key].append(rid)
            if c["label"] or key not in self.labels:
                self.labels[key] = c["label"]
            if c["key"] == "Y":
                self.keys[key].add(c["field"])
            if discover.ARCHIVE.search(c["label"] + " " + c["table"]):
                self.archive.add(key)
            self.by_name[topic(c["label"])].add(key)
            self.period[key] = dim.period(c["label"] or dim.gloss(key[1]))
            term = Term.of(c)
            self.terms[rid] = term
            for token in term.tokens():
                self.postings[token].append(rid)

        self.twins = agent_source_scope.same_definitions(self)
        for key, label in self.labels.items():
            if key in self.archive:
                continue
            t = topic(label)
            if len(t) >= 3:
                self.by_suffix[key[0], t[-3:]].add(key)
                if dim.RELATION.search(t):
                    self.relations[key[0], t[:3]].add(key)

    def join(self, main, side):
        if not self.keys.get(main) and not self.keys.get(side):
            return None
        for key in (main, side):
            if key not in self._keys:
                columns = [self.cols[k] for k in self.tables[key]]
                self._keys[key] = (columns, agent_fields.keyed(columns))
        left, li = self._keys[main]
        right, ri = self._keys[side]
        if self.keys.get(side) and agent_fields.relation(left, right, li, ri, "补充属性"):
            return "补充属性"
        if self.keys.get(main) and agent_fields.relation(left, right, li, ri, "明细汇总"):
            return "明细汇总"
        return None

    def search(self, term, table=None):
        # The postings are sorted by (system, table, column). After we have
        # independent evidence for a table, revisit common fields *in that
        # table* without letting dictionary order vote for the first N tables.
        pool = set()
        truncated = False
        for token in sorted(term.tokens(), key=lambda k: (k[0] == "part", len(self.postings.get(k, ())), k)):
            rows = self.postings.get(token, ())
            lo, hi = 0, len(rows)
            if table and rows:
                lo = bisect_left(rows, table, key=lambda x: x[:2])
                hi = bisect_right(rows, table, lo=lo, key=lambda x: x[:2])
            if hi - lo > (MAX_POSTINGS if token[0] == "part" else MAX_POOL):
                truncated = True
                continue
            batch = rows[lo:hi]
            if len(pool) + len(batch) > MAX_POOL and len(pool.union(batch)) > MAX_POOL:
                truncated = True
                continue
            pool.update(batch)
        matches = []
        for rid in sorted(pool):
            score, why = affinity(term, self.terms[rid])
            if score and (term.inferred or self.terms[rid].inferred) and term.word != self.terms[rid].word:
                if score < 78 or len(self.terms[rid].core) < 3:
                    continue
                score = min(84, score)
                why = "按物理名缩写推断，缺少中文定义"
            if score and rid[:2] not in self.archive:
                matches.append(Match(score, rid[:2], rid[2], why))
        matches.sort(key=order)
        if len(matches) > MAX_FIELD_TABLES:
            # Never split a tie on a lexicographic table/column boundary.
            cutoff = matches[MAX_FIELD_TABLES].score
            return [m for m in matches[:MAX_FIELD_TABLES] if m.score > cutoff], True
        return matches, truncated


@dataclass
class Profile:
    key: tuple[str, str]
    score: float
    topic: float
    hits: set[str]
    strong: set[str]
    keys: set[str]


@dataclass
class Plan:
    main: Profile
    reason: str
    side: tuple[str, str] | None = None
    role_field: str = ""
    owner: tuple[str, str] | None = None
    ledger_view: str = ""


def paired_roles(analysis):
    """Look for a relationship table containing the entity ID twice in different roles."""
    cat = analysis.catalog
    title = topic(analysis.target["label"])
    if not dim.RELATION.search(title) or not any(dim.ROLE_ID.search(t.core) for t in analysis.terms.values()):
        return []
    linked = defaultdict(list)
    for p in analysis.ranking:
        label = topic(cat.labels[p.key])
        if not dim.RELATION.search(label):
            continue
        owner = None
        for n in range(len(label) - 1, 2, -1):
            options = [
                key
                for key in cat.by_name.get(label[:n], ())
                if key[0] == p.key[0] and key in analysis.by_table
            ]
            if options:
                if len(options) == 1:
                    owner = options[0]
                break
        if not owner:
            continue
        entity_terms = {cat.terms[r].core for r in cat.tables[owner]}
        identifiers = {
            cat.terms[r].core for r in cat.tables[p.key] if dim.ID_SUFFIX.search(cat.terms[r].core)
        } & entity_terms
        if len(identifiers) > 12:
            continue
        partners = [
            r
            for r in cat.tables[p.key]
            if any(
                len(cat.terms[r].core) > len(term) >= 3 and cat.terms[r].core.endswith(term)
                for term in identifiers
            )
        ]
        if len(partners) == 1:
            linked[owner].append(
                Plan(p, "同一实体以不同角色关联，核对关系类别", role_field=partners[0][2], owner=owner)
            )
    intent = grams(dim.RELATION.sub("", title))
    valid = [
        g
        for g in linked.values()
        if len(g) >= 2 and any(intent & grams(dim.RELATION.sub("", topic(cat.labels[p.main.key]))) for p in g)
    ]
    return valid[0] if len(valid) == 1 else []


def children(analysis, main):
    """Branch only on independently named child tables sharing target attributes.

    A header may contain separate reference fields named after its sub-tables.
    Require two independent links and overlapping field coverage, not just a
    common table prefix.
    """
    cat = analysis.catalog
    root = topic(cat.labels[main.key])
    if not root:
        return []
    links = {}
    for rid in cat.tables[main.key]:
        role = topic(cat.cols[rid]["name"])
        if len(role) < 3:
            continue
        linked = [
            key
            for key in sorted(cat.by_suffix.get((main.key[0], role[-3:]), ()))
            if key != main.key
            and key in analysis.by_table
            and topic(cat.labels[key]).startswith(root)
            and topic(cat.labels[key]).endswith(role)
        ]
        if len(linked) == 1:
            links[linked[0]] = rid[2]
    if len(links) < 2 or not set.intersection(*(analysis.by_table[key].hits for key in links)):
        return []
    return [
        Plan(main, "主表分项分别指向同结构附表，核对分支条件", side=k, role_field=f)
        for k, f in sorted(links.items())
    ]


def ledger_variants(analysis):
    """An account snapshot and a debit/credit ledger can be two sources.

    Keep the hypotheses distinct: do not turn an account balance into a
    debit or credit amount, or a subject code into an account number.
    Neither disjoint scope nor a join can be proved from definitions.
    """
    target = {t.core for t in analysis.terms.values()}
    pair = {"借方余额", "贷方余额"}
    if not pair <= target or not any(re.search("科目(编号|号|编码|代码)$", t) for t in target):
        return []
    if not any(t.endswith(("账户编号", "账号")) for t in target):
        return []
    cat = analysis.catalog
    accounts, ledgers = [], []
    for p in analysis.ranking:
        if len(p.strong) < 2:
            continue
        names = {cat.terms[rid].core for rid in cat.tables[p.key]}
        if not any("币种" in s for s in names) or not any("科目" in s for s in names):
            continue
        if pair <= names and any("机构" in s for s in names):
            ledgers.append(p)
        elif "账户余额" in names and {"账户编号", "账号"} & names:
            accounts.append(p)
    if len(accounts) != 1 or len(ledgers) != 1 or accounts[0].key[0] == ledgers[0].key[0]:
        return []
    return [
        Plan(accounts[0], "账户余额口径，核实科目方向、借贷拆分与适用范围", ledger_view="account"),
        Plan(ledgers[0], "分科目借贷余额，核实账户粒度、覆盖范围及与账户余额的重叠", ledger_view="subject"),
    ]


class Analysis:
    def __init__(self, catalog, target):
        self.catalog = catalog
        self.target = target
        self.scope = agent_source_scope.Scope(catalog.twins, target)
        self.cols = {f["id"]: f for f in target["fields"]}
        self.terms = {i: Term.of(f) for i, f in self.cols.items()}
        self.matches = {}
        self.truncated = set()
        for i, term in self.terms.items():
            hits, cut = catalog.search(term)
            self.matches[i] = [m for m in hits if m.table not in self.scope.excluded]
            if cut:
                self.truncated.add(i)
        self.grains = {}
        self.supplements = {}
        self.ranking = self.profiles(self.matches)
        if self.truncated and self.ranking:
            self.ranking = self.context_profiles(self.ranking)
        self.by_table = {p.key: p for p in self.ranking}
        self.detail_only = self.event_details()
        self.ranking = [p for p in self.ranking if p.key not in self.detail_only]

    def event_details(self):
        """Exclude a finer event grain from row plans, leaving it available for review as a detail."""
        keys = {fid for fid, col in self.cols.items() if col["key"] == "Y"}
        if (
            not keys
            or dim.EVENT_TABLE.search(topic(self.target["label"]))
            or any(dim.EVENT_KEY.search(self.terms[i].core) for i in keys)
        ):
            return set()
        words = {self.terms[i].word for i in keys if self.terms[i].word}
        entity_keys = {i for i in keys if not REPORT.fullmatch(self.terms[i].core)}
        return {
            p.key
            for p in self.ranking
            if entity_keys & p.strong
            and dim.EVENT_TABLE.search(topic(self.catalog.labels[p.key]))
            and any(
                dim.EVENT_KEY.search(term.core) and term.word not in words
                for term in (self.catalog.terms[(*p.key, c)] for c in self.catalog.keys.get(p.key, ()))
            )
        }

    def context_tables(self, ranking):
        """Only recheck tables already supported by other fields or an exact title.

        Never split a tie at the budget boundary. A related-party sibling may
        share just a common owner key with the target. In that case require
        both the owner and a related table in the same system as evidence.
        """
        if not self.truncated:
            return set()
        limit = min(MAX_CONTEXT_TABLES, MAX_CONTEXT_PAIRS // len(self.truncated))
        if not limit:
            return set()
        top = ranking[:limit]
        if len(ranking) > limit:
            last = ranking[limit]
            cutoff = last.score, len(last.strong), len(last.hits)
            top = [p for p in top if (p.score, len(p.strong), len(p.hits)) > cutoff]
        tables = {p.key for p in top}
        if not dim.RELATION.search(topic(self.target["label"])):
            return tables
        catalog = self.catalog
        names = {key: topic(catalog.labels[key]) for key in tables}
        related = set()
        for key, title in names.items():
            if not dim.RELATION.search(title):
                continue
            family = catalog.relations.get((key[0], title[:3]), ())
            if len(family) > limit:
                continue
            owners = [
                label
                for t, label in names.items()
                if t[0] == key[0] and 3 <= len(label) < len(title) and title.startswith(label)
            ]
            if owners:
                owner = max(owners, key=len)
                related.update(
                    k
                    for k in family
                    if k not in self.scope.excluded and topic(catalog.labels[k]).startswith(owner)
                )
        expanded = tables | related
        return expanded if len(expanded) <= limit else tables

    def context_profiles(self, ranking):
        """Recover evidence for branch selection, without widening the cross-table column search."""
        tables = self.context_tables(ranking)
        if not tables:
            return ranking
        # A cutoff is not positive evidence. Fill in the coverage sets on
        # these fresh profiles, preserving the scores and order from global
        # retrieval. Relationship-only siblings must never win the ranking.
        known = {p.key: p for p in ranking}
        extras = {}
        for fid in self.truncated:
            missing = tables.difference(m.table for m in self.matches[fid])
            for key in sorted(missing):
                local, _ = self.catalog.search(self.terms[fid], table=key)
                if not local:
                    continue
                if key not in known:
                    similarity = relation(topic(self.target["label"]), topic(self.catalog.labels[key]))
                    extras[key] = known[key] = Profile(key, 0.0, similarity, set(), set(), set())
                profile = known[key]
                profile.hits.add(fid)
                if local[0].score >= 90:
                    profile.strong.add(fid)
                if local[0].score >= 75 and self.cols[fid]["key"] == "Y":
                    profile.keys.add(fid)
        return [*ranking, *(extras[key] for key in sorted(extras))]

    def profiles(self, evidence):
        topic_name = topic(self.target["label"])
        matrix = defaultdict(dict)
        weights = {}
        for key in sorted(self.catalog.by_name.get(topic_name, ())) if topic_name else ():
            if key not in self.catalog.archive and key not in self.scope.excluded:
                matrix[key] = {}
        for fid, matches in evidence.items():
            freq = len({m.table for m in matches if m.score >= 75})
            weights[fid] = 1 / math.sqrt(max(1, freq))
            if dim.GENERIC.fullmatch(self.terms[fid].core) or REPORT.fullmatch(self.terms[fid].name):
                weights[fid] *= 0.2
            for m in matches:
                matrix[m.table].setdefault(fid, m)
        result = []
        for key, cells in matrix.items():
            field_sum = math.fsum(weights[i] * (m.score / 95) ** 3 for i, m in cells.items())
            title = relation(topic_name, topic(self.catalog.labels[key]))
            strong = {i for i, m in cells.items() if m.score >= 90}
            keys = {i for i, m in cells.items() if self.cols[i]["key"] == "Y" and m.score >= 75}
            label = self.catalog.labels[key]
            score = field_sum + title + 0.22 * len(keys)
            if dim.SUBJECT.search(topic_name) and dim.SUBJECT.search(label):
                score += 2.8
            if "子查询" in label and not self.catalog.period[key]:
                score *= 0.74
            if self.catalog.period[key] and any(dim.period(self.terms[i].name) for i in cells):
                score += 1.65 if self.catalog.period[key] == "日" else 0.4
            result.append(Profile(key, score, title, set(cells), strong, keys))
        return sorted(result, key=lambda p: (-p.score, -len(p.strong), -len(p.hits), p.key))

    def select(self):
        if not self.ranking:
            return []
        best = self.ranking[0]
        chosen = [best]
        goal = topic(self.target["label"])
        for p in self.ranking[1:]:
            if len(chosen) >= min(LIMIT, 3200 // len(self.cols)):
                break
            shared = p.hits & best.hits
            if (
                p.score >= best.score * 0.38
                and len(shared) >= 2
                and len(p.strong) >= 2
                and len(shared) >= 0.45 * min(len(p.hits), len(best.hits))
                and dim.parallel(
                    best,
                    p,
                    topic(self.catalog.labels[best.key]),
                    topic(self.catalog.labels[p.key]),
                    shared,
                    goal,
                    self.terms,
                )
            ):
                chosen.append(p)
        return chosen

    def grain(self, main, side):
        key = (main, side)
        if key not in self.grains:
            self.grains[key] = self.catalog.join(main, side)
        return self.grains[key]

    def plans(self):
        mains = self.select()
        if not mains:
            return []
        limit = min(LIMIT, 3200 // len(self.cols))
        ledgers = ledger_variants(self)
        if ledgers:
            return ledgers[:limit]
        if len(mains) == 1 and mains[0].topic < 5:
            roles = paired_roles(self)
            if roles:
                return roles[:limit]
            split = children(self, mains[0])
            if split:
                return split[:limit]
        return [
            Plan(m, "同类并行来源，核对客群范围" if len(mains) > 1 else "按主题及字段覆盖选取") for m in mains
        ]

    def supports_supplement(self, main, side):
        """Do not join unrelated systems on common identifiers or report format words alone."""
        key = (main.key, side.key)
        if key not in self.supplements:
            label = self.catalog.labels[side.key]
            shared_keys = side.keys & main.keys & side.strong & main.strong
            self.supplements[key] = bool(
                "维度" in label
                or any(dim.distinctive(self.terms[k].core) for k in shared_keys)
                or (side.topic and dim.subject_overlap(topic(self.target["label"]), topic(label)))
                or self.grain(*key)
            )
        return self.supplements[key]

    def options(self, i, plan, other):
        main = plan.main
        term = self.terms[i]
        period = dim.period(term.name)
        candidates = self.matches[i][:]
        if i in self.truncated:
            local = {k for k in (main.key, plan.side, plan.owner) if k}
            candidates = [m for m in candidates if m.table not in local]
            for key in sorted(local):
                candidates.extend(self.catalog.search(term, table=key)[0])
        root = dim.core(topic(self.catalog.labels[main.key]))
        anchor = dim.ID_SUFFIX.sub("", term.core)
        typed = bool(
            plan.side and dim.ID_SUFFIX.search(term.core) and len(anchor) >= 2 and root.endswith(anchor)
        )
        if plan.role_field and (typed or plan.owner and dim.ROLE_ID.search(term.core)):
            candidates.insert(
                0, Match(80, main.key, plan.role_field, "按关联方角色或附表名称定位，需确认键值含义")
            )

        def weight(m):
            score = m.score
            if m.table == plan.side or m.table == plan.owner:
                score += 27
            if period and self.catalog.period.get(m.table):
                score += 34 if period == self.catalog.period[m.table] else -50
                if dim.family(m.table, main.key):
                    score += 14
            if m.table == main.key:
                return score + 39
            if m.table not in self.by_table:
                return score
            if self.by_table[m.table].topic > 0:
                score += 16
            if (
                dim.PEOPLE.search(term.name)
                and dim.PARTY.search(term.name)
                and "个人" in self.catalog.labels[m.table]
            ):
                score += 38
            return score + min(12, 2 * self.by_table[m.table].score)

        def eligible(m):
            if plan.ledger_view == "account" and term.core in ("借方余额", "贷方余额"):
                return m.table == main.key and self.catalog.terms[tuple(m.ref())].core == term.core
            if m.table in (main.key, plan.side, plan.owner):
                return True
            if plan.ledger_view and self.grain(main.key, m.table) != "补充属性":
                # A matching label cannot bridge account and general-ledger grains.
                return False
            if m.table in other or (
                dim.GENERIC.fullmatch(term.core) and not dim.SUBJECT.search(self.target["label"])
            ):
                return False
            if (
                self.catalog.period.get(m.table)
                and self.catalog.period.get(main.key)
                and period
                and period != self.catalog.period[m.table]
            ):
                return False
            label = self.catalog.labels[m.table]
            if not period and self.catalog.period[m.table]:
                return False
            if dim.PEOPLE.search(term.name) and "个人" in label and dim.PARTY.search(term.name):
                return True
            if m.table[0] != main.key[0] and not self.supports_supplement(main, self.by_table[m.table]):
                return False
            if not (
                self.by_table[m.table].topic
                or period
                or "维度" in label
                or (m.score >= 90 and self.grain(main.key, m.table))
                or self.by_table[m.table].keys & main.keys
                or dim.SUBJECT.search(self.target["label"])
                and ("存款" in label or "交易" in label)
            ):
                return False
            return m.score >= 75 or (m.score >= 65 and (self.by_table[m.table].topic or period))

        return sorted([m for m in candidates if eligible(m)], key=lambda m: (-weight(m), order(m)))[:5]

    def row(self, i, main, opts, force_source=False):
        goal = self.cols[i]
        term = self.terms[i]
        risks = []
        if not self.catalog.keys.get(main.key):
            risks.append("主表粒度未证实")
        if i in self.truncated:
            risks.append("同名候选过多，检索已截断")
        top = opts[0] if opts else None
        refs = []
        rule = ""
        why = "无充分依据，补充访谈"
        if (
            not force_source
            and (REPORT.fullmatch(term.name) or not term.name and REPORT.fullmatch(term.word))
            and (not top or top.table != main.key or top.score < 90)
        ):
            rule = "当期日期"
            why = "报告时点字段，核对批次参数"
            risks.append("确认会计日与报送时点")
        elif top:
            source = self.catalog.cols[tuple(top.ref())]
            why = top.why
            refs = [top.ref()]
            grain = self.grain(main.key, top.table) if top.table != main.key else None
            if top.table in self.detail_only:
                risks.append("流水或分期键不同，核对关联条件与重复记录")
                grain = "明细汇总"
            if top.table != main.key:
                risks.append(
                    {
                        "补充属性": "关联键候选，核对唯一性及生效日",
                        "明细汇总": "明细粒度，需确认金额汇总及防重",
                    }.get(grain, "跨表取值，关联键和基数待核")
                )
            if goal["key"] == "Y" and source["key"] != "Y":
                risks.append("源主键未确认")
            if len(opts) > 1 and opts[1].score >= top.score - 5:
                risks.append("存在相近候选")
            if top.score < 90:
                risks.append("中文口径待核")
            unit = self.catalog.terms[tuple(top.ref())].unit
            check = rank.type_check(goal["type"], source["type"])
            if check:
                risks.append(check)
            if goal["domain"] or source["domain"]:
                risks.append("核对码表版本")
            if grain == "明细汇总":
                rule = ""
            elif (
                term.unit == "元"
                and unit == "分"
                and term.core == self.catalog.terms[tuple(top.ref())].core
                and discover.family(goal) == "decimal"
                and discover.family(source) == "int"
            ):
                rule = "分转元"
                risks.append("核对单位及舍入")
            elif term.unit != unit or "冲突" in (term.unit, unit):
                risks.append("单位不一致或缺失")
            elif (
                top.score >= 90
                and discover.family(goal) == "date"
                and discover.family(source) == "text"
                and rank.dtype(source["type"]).size == 8
            ):
                rule = "日期转换"
                risks.append("核对八位日期格式")
            elif check in ("", "类型待确认") and top.score >= 65:
                rule = "直取"
            if not rule:
                risks.append("尚未确定加工规则")
        ambiguous = main.key in self.scope.unresolved or bool(top and top.table in self.scope.unresolved)
        if ambiguous:
            risks.append("同构来源，核实各系统是否重复出数、优先级与防重条件")
        return dict(
            refs=refs,
            kind=rule,
            value="",
            candidates=[m.ref() for m in opts],
            why=why,
            risks=risks,
            **({"ambiguous": True} if ambiguous else {}),
        )

    def draft(self):
        branches = []
        chosen = self.plans()
        keys = {k for p in chosen for k in (p.main.key, p.side) if k}
        for plan in chosen:
            m = plan.main
            rows = {i: self.row(i, m, self.options(i, plan, keys - {m.key, plan.side})) for i in self.cols}
            if plan.ledger_view:
                for i, r in rows.items():
                    term = self.terms[i].core
                    if r["refs"]:
                        continue
                    if term in ("借方余额", "贷方余额") and plan.ledger_view == "account":
                        r["why"] = "单列余额缺少借贷方向，需核实方向标志和负数处理"
                    if term.endswith(("账户编号", "账号")) and plan.ledger_view == "subject":
                        r["why"] = "科目余额缺账户标识，核实此路的报送粒度与编号规则"
            notice = self.scope.notice(m.key)
            reason = plan.reason
            if m.key in self.scope.explicit:
                reason += " · 目标标明了同构表所属系统，仍需核实出数范围"
            branches.append(
                dict(
                    main=list(m.key),
                    **(dict(scope=notice) if notice else {}),
                    side=list(plan.side or plan.owner or ()),
                    reason=reason,
                    rows=rows,
                    matched=len(m.hits),
                    strong=len(m.strong),
                )
            )
        for branch in branches:
            agent_priority.annotate(self.target, branch, self.catalog.cols)
        return dict(
            branches=branches,
            ranked=[
                dict(main=list(m.key), matched=len(m.hits), strong=len(m.strong)) for m in self.ranking[:12]
            ],
            truncated=len(self.truncated),
        )


def predict(doc):
    catalog = Catalog(doc["sources"])
    return {t["id"]: Analysis(catalog, t).draft() for t in doc["targets"]}

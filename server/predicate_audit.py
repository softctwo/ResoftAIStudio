"""Find executable counterexamples to changes in the interview's row-selection criteria.

For a fixed date, predicates are conjunctions of unary, case-sensitive text tests.
On each column, every non-literal text has the same truth value. NULL is separate.
Report dates can change the partition only when :date or :day8 coincides with a
literal. This lets us compare the accepted sets without a Cartesian enumeration.
"""

from __future__ import annotations
from collections import defaultdict
from contextlib import closing
import datetime as dt
import re
import sqlite3
from . import etl_runtime


class Filter:
    def __init__(self, raw, table):
        self.raw = raw
        self.table = table
        self.terms = defaultdict(list)
        self.names = {}
        self.period = False
        self.literals = set()

        def collect(field, operator, values):
            self.names.setdefault(field.casefold(), field)
            self.terms[field.casefold()].append((operator, values))
            for tag, v in values:
                if tag == "period":
                    self.period = True
                else:
                    self.literals.add(v)

        etl_runtime.predicate(raw, table, "2000-01-01", on_clause=collect)

    def express(self, k, day):
        return [
            (op, {v if tag == "text" else day if v == ":date" else day.replace("-", "") for tag, v in terms})
            for op, terms in self.terms.get(k, ())
        ]

    def execute(self, db, values, day):
        # Cross-check every suggested counterexample using the production SQL renderer.
        params = {}

        def column(field):
            key = field.casefold()
            n = "col" + str(len(params))
            params[n] = values[key]
            return ":" + n

        sql = etl_runtime.predicate(self.raw, self.table, day, render_field=column)[0]
        return bool(db.execute(f"SELECT CASE WHEN ({sql or '1'}) THEN 1 ELSE 0 END", params).fetchone()[0])


def accepted(terms, v):
    for op, choices in terms:
        if op in ("IS NULL", "IS NOT NULL"):
            if (v is None) != (op == "IS NULL"):
                return False
        elif v is None or ((v in choices) != (op in ("=", "IN"))):
            return False
    return True


def dates(a, b, day):
    yield day
    if not a.period and not b.period:
        return
    specials = set()
    for v in a.literals | b.literals:
        if re.fullmatch("[0-9]{8}", v):
            v = v[:4] + "-" + v[4:6] + "-" + v[6:]
        if re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}", v):
            try:
                specials.add(dt.date.fromisoformat(v).isoformat())
            except ValueError:
                pass
    if day in specials:
        d = dt.date.fromisoformat(day)
        delta = dt.timedelta(days=1 if d.year < 9998 else -1)
        while d.isoformat() in specials:
            d += delta
        yield d.isoformat()
    yield from sorted(specials - {day})


def _domain(left, right):
    literals = set().union(*(v for _, v in left + right))
    # The loader stores an empty source cell as SQL NULL. Empty text isn't reachable here.
    literals.discard("")
    other = "OTHER"
    while other in literals:
        other += "_"
    return [*sorted(literals), None, other], other


def _witness(keys, truth, want):
    # Pick a common value when possible, then flip just one coordinate unless
    # several coordinates necessarily differ. Never synthesize a business code.
    values = {}
    cut = None
    for k in keys:
        allowed = [v for v, flags in truth[k].items() if flags[want]]
        if not allowed:
            return None
        common = [v for v in allowed if truth[k][v][1 - want]]
        values[k] = common[0] if common else allowed[0]
        if len(allowed) != len(common) and (cut is None or not common):
            cut = k
    if cut is None:
        return None
    values[cut] = next(v for v, flags in truth[cut].items() if flags[want] and not flags[1 - want])
    return values


def audit(before, after, day):
    """Compare 'interview accepts' against 'design accepts' on the staged-text domain."""
    names = before.names | after.names
    keys = list(names)
    examples = {}
    possible = [False, False]
    omissions = []
    dead = []
    periods = 0
    with closing(sqlite3.connect(":memory:")) as db:
        for date in dates(before, after, day):
            periods += 1
            truth = {}
            others = {}
            for k in keys:
                x, y = before.express(k, date), after.express(k, date)
                domain, others[k] = _domain(x, y)
                truth[k] = {v: (accepted(x, v), accepted(y, v)) for v in domain}
            for i, label in enumerate(["漏纳入", "多纳入"]):
                blocked = [k for k in keys if not any(t[i] for t in truth[k].values())]
                if blocked:
                    if i == 1 and not dead:
                        dead = [names[k] for k in blocked]
                        omissions.append(date)
                    continue
                possible[i] = True
                if label in examples:
                    continue
                ex = _witness(keys, truth, i)
                if ex is None:
                    continue
                original = before.execute(db, ex, date)
                current = after.execute(db, ex, date)
                if (original, current) != (i == 0, i == 1):
                    raise ValueError("范围反例与实际筛选结果无法相互印证，请改为人工核对")
                examples[label] = dict(
                    kind=label,
                    day=date,
                    was=original,
                    now=current,
                    values=[
                        dict(
                            field=names[k],
                            value=v,
                            other=v == others[k],
                            decisive=truth[k][v][0] != truth[k][v][1],
                        )
                        for k, v in ex.items()
                    ],
                )
    state = (
        "增减并存"
        if len(examples) == 2
        else "范围扩大"
        if "多纳入" in examples
        else "范围缩小"
        if examples
        else "条件等价"
    )
    return dict(
        state=state,
        examples=list(examples.values()),
        possible=possible[1],
        baselinePossible=possible[0],
        emptyDate=omissions[0] if omissions else "",
        dead=dead,
        classes=periods,
    )

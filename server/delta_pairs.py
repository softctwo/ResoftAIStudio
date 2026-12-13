"""Distribution of exact baseline/current values inside one explicitly selected group and field."""

from __future__ import annotations

from . import batch_queries, wire_engine
from .standard_spec import digest
from .workbench import checked


def expressions(cfg, focus, table):
    if table != "results" or not focus or focus["kind"] == "rule":
        raise ValueError("请先选择有双侧证据的异常字段")
    index = focus["index"]
    group = focus["kind"]
    if group == "wire":
        index = next((i for n, _, i in wire_engine.spec(cfg) if n == index), None)
        if index is None:
            raise ValueError("此列没有可比的报文取值")
        if index == -1:
            return "l.raw", "r.raw"
        group, index = ("g", 0) if index == -2 else ("fields", index)
    if group not in ("g", "fields") or type(index) is not int or index < 0:
        raise ValueError("异常字段位置无效")
    return tuple(f"json_extract({s}.{group},'$[{index}]')" for s in ("l", "r"))


def aligned(source):
    # The outer group has already fixed a 1:1 match, and only eligible cells have a focus.
    return f""" FROM (SELECT m.member {source}) eligible
      CROSS JOIN results t ON t.rowid=eligible.member
      CROSS JOIN raw l ON l.side=0 AND l.line=t.ll AND l.k=t.k
      CROSS JOIN raw r ON r.side=1 AND r.line=t.rl AND r.k=t.k
    """


def cue(current, baseline):
    if not current.strip() or not baseline.strip():
        if not current.strip() and not baseline.strip():
            return "两侧为空或空白"
        return "本次为空或空白" if not current.strip() else "基准为空或空白"
    if current == baseline:
        return "原值相同，核对有效性和比较条件"
    if current.strip() == baseline.strip():
        return "首尾空白不同"
    if current.isascii() and baseline.isascii():
        if current.isdigit() and baseline.isdigit() and current.lstrip("0") == baseline.lstrip("0"):
            return "前导零不同"
        if current.upper() == baseline.upper():
            return "英文大小写不同"
    return "核对原始取值与转换约定"


def signature(pattern, focus, current, baseline):
    return digest([pattern["stamp"], focus, current, baseline])


def narrow(db, cfg, table, pattern, focus, source, args, pair):
    a, b = expressions(cfg, focus, table)
    if not isinstance(pair, dict):
        raise ValueError("请选择当前字段的取值组合")
    left, right = pair.get("left"), pair.get("right")
    checked(left, 2048)
    checked(right, 2048)
    # Never trim the comparison operands; the group includes literal wire and code differences.
    if pair.get("stamp") != signature(pattern, focus, left, right):
        raise ValueError("取值组合或所选字段已变化，请重新核对")
    db.execute("CREATE TEMP TABLE chosen(member INTEGER PRIMARY KEY)")
    db.execute(
        "INSERT INTO chosen SELECT eligible.member" + aligned(source) + f" WHERE {a}=? AND {b}=?",
        (*args, left, right),
    )
    return source + " AND m.member IN (SELECT member FROM chosen)"


def profile(db, cfg, table, pattern, focus, source, args, body):
    if body.get("pair") is not None:
        raise ValueError("查看分布前请取消单一取值筛选")
    size, offset = batch_queries.paging({"size": 12, **body})
    if size > 50:
        raise ValueError("每页最多 50 个取值组合")
    q = checked(body.get("q", ""), 120)
    relation = body.get("relation", "all")
    if relation not in ("all", "split", "merge", "missing"):
        raise ValueError("取值关系无效")
    a, b = expressions(cfg, focus, table)
    db.execute(
        f"CREATE TEMP TABLE pairs AS SELECT {a} AS current,{b} AS baseline,count(*) AS n"
        + aligned(source)
        + " GROUP BY 1,2",
        args,
    )
    db.executescript("""
       CREATE TEMP TABLE baselines(value TEXT PRIMARY KEY, variants INTEGER) WITHOUT ROWID;
       INSERT INTO baselines SELECT baseline,count(*) FROM pairs GROUP BY baseline;
       CREATE TEMP TABLE currents(value TEXT PRIMARY KEY, variants INTEGER) WITHOUT ROWID;
       INSERT INTO currents SELECT current,count(*) FROM pairs GROUP BY current;
    """)
    summary = dict(
        db.execute("""
       SELECT count(*) combinations, coalesce(sum(n),0) population,
          coalesce(sum(CASE WHEN current='' OR baseline='' THEN n ELSE 0 END),0) missing,
          (SELECT count(*) FROM baselines WHERE variants>1) splits,
          (SELECT count(*) FROM currents WHERE variants>1) merges,
          (SELECT count(*) FROM currents) currentKinds,
          (SELECT count(*) FROM baselines) baselineKinds FROM pairs
    """).fetchone()
    )
    if summary["population"] != db.execute("SELECT count(*) " + source, args).fetchone()[0]:
        raise ValueError("存在无法逐笔定位的取值，请核对原始业务键")
    condition = dict(
        all="1", split="h.variants>1", merge="c.variants>1", missing="(p.current='' OR p.baseline='')"
    )[relation]
    base = f""" FROM pairs p JOIN baselines h ON h.value=p.baseline
        JOIN currents c ON c.value=p.current WHERE {condition}"""
    query = []
    if q:
        base += " AND (instr(lower(p.current),lower(?))>0 OR instr(lower(p.baseline),lower(?))>0)"
        query = [q, q]
    amount, count = db.execute("SELECT coalesce(sum(n),0),count(*)" + base, query).fetchone()
    rows = db.execute(
        "SELECT p.current,p.baseline,p.n,h.variants,c.variants"
        + base
        + " ORDER BY p.n DESC,p.baseline,p.current LIMIT ? OFFSET ?",
        (*query, size, offset),
    )
    return dict(
        **summary,
        total=count,
        matched=amount,
        focus=focus,
        items=[
            dict(
                left=current,
                right=baseline,
                n=n,
                split=s,
                merge=m,
                hint=cue(current, baseline),
                stamp=signature(pattern, focus, current, baseline),
            )
            for current, baseline, n, s, m in rows
        ],
    )

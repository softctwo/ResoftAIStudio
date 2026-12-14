"""Post-prediction priority checks, using only declared metadata and the frozen draft.

A warning is a reason to ask, not permission to substitute a different source.
Only compare the first pick within one branch. Never cross branch boundaries.
"""

from collections import defaultdict
import re
import unicodedata


def key(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value).casefold())


def physical(table):
    return key(table).rsplit(".", 1)[-1].strip('"`[]')


def frequency(table, label):
    """Prefer a single explicit cadence. A suffix alone is only a naming clue."""
    words = [
        ("日", "每日|按日|逐日|日频|日度|日终|当天|当日|本日|日发生额"),
        ("月", "每月|按月|逐月|月频|月度|本月|当月|月发生额"),
        ("季", "每季|按季|逐季|季频|季度|本季|当季|季发生额"),
        ("半年", "半年度|每半年|按半年|上半年|下半年"),
        ("年", "每年|按年|逐年|年频|(?<!半)年度|本年|当年|年发生额"),
    ]
    found = [k for k, rx in words if re.search(rx, label)]
    if len(found) > 1:
        return "", False
    if found:
        return found[0], True
    suffix = physical(table).rsplit("_", 1)
    period = {"d": "日", "m": "月", "q": "季", "y": "年"}.get(suffix[-1], "") if len(suffix) > 1 else ""
    return period, False


def priority(target, branch, columns):
    """Return checks indexed by target field. No reference, score or answer is required."""
    info = {f["id"]: f for f in target["fields"]}
    groups = defaultdict(list)
    for fid, row in branch["rows"].items():
        if len(row["refs"]) == 1:
            ref = tuple(row["refs"][0])
            groups[ref].append(fid)
    checks = defaultdict(list)

    def add(fid, tag, ask):
        checks[fid].append(dict(tag=tag, ask=ask))

    goal = physical(target["table"])
    desired, explicit = frequency(target["table"], target["label"])
    for ref, fields in sorted(groups.items()):
        source = columns[ref]
        origin = physical(ref[1])
        if goal and origin == goal:
            for f in fields:
                add(
                    f,
                    "源目标同名",
                    "核对系统、库和模式，确认上游原表与目标分属不同层，排除循环取数。",
                )
        if desired and tuple(branch["main"]) == ref[:2]:
            freq, named = frequency(ref[1], source["label"])
            if freq and freq != desired and (explicit or named):
                note = "表名后缀仅为线索。" if not (explicit and named) else ""
                for f in fields:
                    add(
                        f,
                        "时间粒度",
                        f"目标疑似按{desired}、来源疑似按{freq}。{note}核实快照日期、汇总窗口和重跑口径。",
                    )
        # Evaluate each physical system/table/column once per branch. Keep
        # the one exact label as context, never as an accepted decision.
        if len(fields) < 2:
            continue
        labels = {i: key(info[i]["name"]) for i in fields}
        if len(set(labels.values())) == 1 and all(labels.values()):
            continue
        if len({(labels[i], key(info[i]["field"])) for i in fields}) < 2:
            continue
        cn = key(source["name"])
        exact = [i for i in fields if cn and labels[i] == cn]
        subjects = sorted({(info[i]["name"] or info[i]["field"])[:24] for i in fields})
        short = "、".join(subjects[:4]) + ("等" if len(subjects) > 4 else "")
        for f in fields:
            if exact == [f]:
                continue
            add(
                f,
                "一列多用",
                f"本分支 {len(fields)} 项共用该来源（{short}）。核实角色、适用范围和例外，抽一笔取值不同的样本。",
            )
    return dict(checks)


def annotate(target, branch, columns):
    """Annotate fresh candidates without rewriting their picks, rules or ranks."""
    for fid, items in priority(target, branch, columns).items():
        branch["rows"][fid]["checks"] = items


def questions(row):
    return " ".join(f"{c['tag']} · {c['ask']}" for c in row.get("checks", []))

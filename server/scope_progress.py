"""Use the event ledger for weekly cutoffs and live evidence for today's review queue."""

from __future__ import annotations
from collections import Counter
import datetime as dt
from . import report, scope_plan as plan, scope_store as store, scope_board


def events(db, project):
    """No customer names, unstructured explanations, task contents, or worksheet names enter this history."""

    def plans():
        for r in db.execute(
            "SELECT period,version FROM scope_plans WHERE project=? ORDER BY version", (project,)
        ):
            p = store.head(db, project, r["period"], r["version"])
            yield dict(
                period=r["period"],
                version=r["version"],
                created=p["created"],
                rows=[[row["id"], plan.basis(row), row["due"]] for row in p["rows"]],
            )

    records = []
    for entry in db.execute("SELECT * FROM scope_actions WHERE project=? ORDER BY seq", (project,)):
        r = store.unpack(entry)
        records.append(
            {k: r[k] for k in ("period", "report", "basis", "version", "action", "state", "created")}
        )
    return dict(plans=list(plans()), actions=records, sample=project == "huadong")


def _day(r):
    return dt.datetime.fromtimestamp(r["created"], report.CST).date()


def period(data, start, end):
    plans = {}
    edits = Counter()
    states = {}
    for p in data.get("plans", []):
        if _day(p) <= end:
            plans[p["period"]] = p
            if start <= _day(p):
                edits["发布清单"] += 1
    if not plans:
        return None
    for event in data.get("actions", []):
        current = plans.get(event["period"])
        if not current or _day(event) > end or event["version"] > current["version"]:
            continue
        states[event["period"], event["report"], event["basis"]] = event["state"]
        if start <= _day(event):
            edits[event["action"]] += 1
    totals = Counter()
    boundary = min(end, dt.datetime.now(report.CST).date()).isoformat()
    groups = []
    for day, item in sorted(plans.items(), reverse=True):
        marks = Counter()
        for key, basis, due in item["rows"]:
            state = states.get((day, key, basis), "待关联")
            marks["total"] += 1
            marks["signed"] += int(state == "已核验")
            marks["review"] += int(state == "待复核")
            marks["late"] += int(state != "已核验" and due < boundary)
        totals.update(marks)
        groups.append(dict(period=day, version=item["version"], **marks))
    return dict(sample=data.get("sample", False), changes=dict(edits), periods=groups, **totals)


def append(records, start, end, blocks, sections, stats):
    p = period(records, start, end)
    if not p:
        return
    stats["register"] = p
    if p["sample"]:
        blocks.append(("p", "项目含演练范围清单，未计入正式报表核验。"))
        return
    c = p["changes"]
    blocks.extend(
        [
            ("section", "报表实施范围"),
            (
                "p",
                f"期间发布范围清单 {c.get('发布清单', 0)} 版，提交 {c.get('提交核验', 0)} 次，核验通过 {c.get('复核通过', 0)} 次，退回 {c.get('退回补正', 0)} 次，重开 {c.get('重开核验', 0)} 次。按报表分别记录操作。",
            ),
            (
                "p",
                f"按期末各报告日最新清单，共 {p['total']} 张，已记录核验 {p.get('signed', 0)} 张。表中记录反映当时签认，交付前须重新核实证据是否仍有效。",
            ),
        ]
    )
    report._table_block(
        blocks,
        sections,
        "报表范围签认记录",
        ["报告日", "清单", "应交", "待复核", "记录已核验", "逾期未核验"],
        [
            [g["period"], "V" + str(g["version"]), g["total"], g["review"], g["signed"], g["late"]]
            for g in p["periods"][:12]
        ],
        [2130, 1190, 1150, 1510, 1770, 1830],
    )
    if len(p["periods"]) > 12:
        blocks.append(("p", "表中列出最近 12 个报告日，汇总含本项目截至期末的所有报告日。"))


def collect(db, project, q, inbox, today, limit, append):
    queue = []
    for period in store.plans(db, project):
        current = store.head(db, project, period["period"])
        if q and not any(
            q
            in " ".join(
                [period["period"], r["code"], r["title"], r["regime"], r["unit"], r["owner"], "报表范围"]
            ).lower()
            for r in current["rows"]
        ):
            continue
        board = scope_board.Board(db, project, current)
        for row in board.data.values():
            if (
                q
                and q
                not in " ".join(
                    [
                        period["period"],
                        row["code"],
                        row["title"],
                        row["regime"],
                        row["unit"],
                        row["owner"],
                        "报表范围",
                    ]
                ).lower()
            ):
                continue
            if inbox and not row["late"] and row["state"] not in ("待复核", "已退回", "受阻", "待重核"):
                continue
            due = bool(row["late"] or row["state"] in ("待重核", "受阻"))
            rank = 0 if due else 1 if row["state"] in ("待复核", "已退回") else 4
            queue.append((rank, row["due"], period["period"], row, current["created"]))
    for rank, _, day, r, created in sorted(queue, key=lambda v: v[:3])[:limit]:
        append(
            "register",
            day + ":" + r["id"],
            r["code"] + " · " + r["title"],
            f"{day} · {r['unit']} · {r['owner']} · 计划 {r['due']} · {r['state']}",
            "已逾期" if r["late"] else r["state"],
            max(r["updated"], created),
            rank,
        )


def advise(result, db, project):
    from .assistant_evidence import record, section, decision

    dates = store.plans(db, project)
    if not dates:
        result["summary"] = "本项目未发布报表范围清单，无法计算覆盖率。"
        result["actions"].append(
            decision(
                "register",
                title="建立报表范围",
                label="范围清单",
                fact="没有报告期清单",
                action="选定报告日，逐表确认机构、适用环节和负责人。",
            )
        )
        return
    day = dates[0]["period"]
    board = scope_board.Board(db, project, store.head(db, project, day))
    result["registerDigest"] = board.digest()
    s = board.totals()
    n = s["summary"]
    gap = n["tasks"] - n["done"]
    signed = n.get("已核验", 0)
    result["summary"] = (
        ("演练 · " if project == "huadong" else "")
        + f"最新报告日 {day}，{n['total']} 张报表与接口，{signed} 张已核验。{n['tasks']} 个适用环节中，{gap} 个仍缺有效依据。"
    )
    result["note"] = (
        "每行按制度、编号和机构口径定位。先处理已过期的依据、受阻和逾期项目。环节齐备不代表完成独立复核。工作台可切换其他报告日。"
    )
    result["metrics"] = [
        dict(label=k, value=v)
        for k, v in [
            ("未核验逾期", n["late"]),
            ("待重核", n.get("待重核", 0)),
            ("待复核", n.get("待复核", 0)),
            ("已核验", signed),
        ]
    ]
    pending = [r for r in board.data.values() if r["state"] != "已核验"]
    seen = sorted(pending, key=lambda r: (not r["late"], r["state"] != "待重核", r["due"], r["code"]))
    leads = []
    for row in seen[:20]:
        missing = [plan.STAGES[k] for k, c in row["cells"].items() if c["state"] not in ("已关联", "已说明")]
        leads.append(
            record(
                "register",
                day + ":" + row["id"],
                row["code"] + " · " + row["title"],
                row["state"],
                f"{row['unit']} · {row['owner']} · {row['due']}",
                "待核 " + "、".join(missing) if missing else "核对经办和签认情况",
                "高" if row["late"] else "中",
            )
        )
    result["sections"].append(section("待办报表", leads, len(pending)))
    for k, v in sorted(
        s["stages"].items(), key=lambda item: item[1].get("done", 0) - item[1].get("total", 0)
    ):
        amount = v.get("total", 0) - v.get("done", 0)
        if amount:
            result["actions"].append(
                decision(
                    "register",
                    day + ":" + k,
                    title="核实" + plan.STAGES[k],
                    fact=f"缺口 {amount} / {v['total']} 张，其中待重核 {v.get('待重核', 0)} 张",
                    n=amount,
                    label=plan.STAGES[k],
                    action="逐张核实本期范围、来源版本及阻断原因，先处理上游依据。",
                    rank=0 if v.get("待重核") else 1,
                )
            )
    result["actions"].append(
        decision(
            "register",
            day,
            title="查看范围清单",
            label="范围清单",
            fact=f"{signed}/{n['total']} 张已核验",
            n=len(pending),
            action="逐项展开，落实复核并校验关联材料。",
            rank=2,
        )
    )

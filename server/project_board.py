"""Fast, non-evidentiary project snapshots. Never infer a client's acceptance from a finished job."""

from __future__ import annotations

from . import schedule, requirements


def indicators(db, project):
    today = requirements.today()
    return dict(
        db.execute(
            """WITH tickets AS (
          SELECT json_extract(content,'$.priority') priority,json_extract(content,'$.owner') owner,
                 json_extract(content,'$.due') due,json_extract(content,'$.category') category
          FROM cases WHERE project=? AND (json_extract(content,'$.status')!='已关闭' OR ifnull(json_extract(content,'$.closure.kind'),'')=''))
          SELECT count(*) AS pending,count(*) FILTER(WHERE priority='高') AS high,
          count(*) FILTER(WHERE category='产品问题') AS product,count(*) FILTER(WHERE category='数据问题') AS data,
          count(*) FILTER(WHERE due!='' AND due<?) AS overdue,count(*) FILTER(WHERE owner IN ('','待分派')) AS unassigned
          FROM tickets""",
            (project, today),
        ).fetchone()
    )


def portfolio(db, person):
    result = []
    for project, name in db.execute("SELECT id,name FROM projects ORDER BY rowid"):
        if person and "read" not in person.rights(project):
            continue
        plan = schedule.latest(db, project)
        assessment = schedule.assess(plan)
        upcoming = sorted(
            [x for x in assessment.pop("items") if x["open"]], key=lambda x: (x["due"], x["id"])
        )
        next_step = {k: upcoming[0][k] for k in ("label", "owner", "due", "status")} if upcoming else None
        result.append(
            dict(
                id=project,
                name=name,
                planned=plan["version"],
                next=next_step,
                plan=assessment,
                issues=indicators(db, project),
            )
        )
    return result


def _hot(db, project, today):
    rows = db.execute(
        """WITH open AS (
              SELECT id,updated,json_extract(content,'$.title') title,json_extract(content,'$.priority') priority,
                     json_extract(content,'$.due') due,json_extract(content,'$.owner') owner,json_extract(content,'$.category') category,
                     json_extract(content,'$.status') AS status
              FROM cases WHERE project=? AND (json_extract(content,'$.status')!='已关闭' OR ifnull(json_extract(content,'$.closure.kind'),'')=''))
              SELECT * FROM open ORDER BY priority='高' DESC,due!='' AND due<? DESC,priority='中' DESC,
                    due='',due,updated DESC,id LIMIT 6""",
        (project, today),
    )
    return [dict(x) | dict(late=bool(x["due"] and x["due"] < today)) for x in rows]


def _series(db, project):
    items = {}
    for r in db.execute(
        """WITH latest AS (
        SELECT id, state,revision,json_extract(config,'$.plan.kind') kind,json_extract(config,'$.demo') demo,
             json_extract(summary,'$.issues') issues, json_extract(summary,'$.rows') amount,
             json_extract(summary,'$.unchecked') skipped,json_extract(summary,'$.coverage.covered') covered,
             json_extract(summary,'$.coverage.priorRows') before_rows,
             row_number() over(partition by family order by revision desc) AS pos
        FROM quality_runs WHERE project=? AND state NOT IN ('cancelled','failed'))
        SELECT * FROM latest WHERE pos=1""",
        (project,),
    ):
        stage = "test" if r["kind"] == "test" else "compliance"
        s = items.setdefault(stage, dict(runs=0, rows=0, issues=0, needs=0, active=0, matrix=0, sample=0))
        s["runs"] += 1
        s["rows"] += r["amount"] or 0
        s["issues"] += r["issues"] or 0
        s["matrix"] += int(r["kind"] == "cross")
        s["sample"] += int(bool(r["demo"]))
        s["active"] += int(r["state"] != "ready")
        if r["issues"] or r["skipped"] or (r["before_rows"] and not r["covered"]):
            s["needs"] += 1
    return items


def activity(db, project, today):
    """Use latest non-cancelled results of a series. Individual tasks remain accessible in the task center."""
    result = {}

    def one(sql):
        return db.execute(sql, (project,)).fetchone()

    def put(k, summary, signal, *, flag=False, active=False):
        result[k] = dict(text=summary, label=signal, tone="watch" if flag else "live" if active else "ok")

    traces = one("""SELECT count(*) n,count(*) FILTER (WHERE state NOT IN ('不适用','已验收')) pending
                  FROM trace_items WHERE project=?""")
    fields = one("""SELECT count(*) n,coalesce(sum(json_extract(summary,'$.fields')),0) f
               FROM customer_versions v WHERE project=? AND version=(
               SELECT max(version) FROM customer_versions p WHERE p.project=v.project AND p.system_key=v.system_key)""")
    if traces["n"] or fields["n"]:
        text = []
        if traces["n"]:
            text.append(f"监管要求 {traces['n']} 项")
        if fields["n"]:
            text.append(f"客户字典 {fields['n']} 套 · {fields['f']:,} 字段")
        put(
            "policy",
            " · ".join(text),
            f"{traces['pending']} 项待办" if traces["pending"] else "已登记",
            flag=bool(traces["pending"]),
        )
    book = one("SELECT max(version) version FROM mapping_books WHERE project=?")["version"]
    forms = one(
        "SELECT count(*) AS n, count(*) FILTER(WHERE ended=0) AS pending FROM interviews WHERE project=?"
    )
    extracts = one("""SELECT count(*) n,count(*) FILTER(WHERE state='blocked') AS pending,
               count(*) FILTER(WHERE state IN ('queued','running','stopping')) AS active,
               count(*) FILTER(WHERE state='ready' AND json_extract(config,'$.version')!=(
                 SELECT max(version) FROM mapping_books b WHERE b.project=x.project)) old FROM
               (SELECT *,row_number() OVER(PARTITION BY json_extract(config,'$.family') ORDER BY rowid DESC) AS pos
               FROM extract_runs WHERE project=? AND state NOT IN ('failed','cancelled')) x WHERE pos=1""")
    if book or forms["n"] or extracts["n"]:
        text = [f"工作簿 V{book}"]
        if forms["n"]:
            text.append(f"访谈 {forms['n']} 批")
        if extracts["n"]:
            text.append(f"联调 {extracts['n']} 组")
        needs = extracts["pending"] + forms["pending"] + extracts["old"]
        signal = f"{needs} 项待办" if needs else "联调中" if extracts["active"] else "已归档"
        put("etl", " · ".join(text), signal, flag=bool(needs), active=bool(extracts["active"]))
    for k, s in _series(db, project).items():
        summary = f"{s['runs']} 组 · {s['rows']:,} 行 · {s['issues']:,} 次异常"
        if s["sample"]:
            summary += f" · 演练 {s['sample']} 组"
        put(
            k,
            summary,
            f"{s['needs']} 组待查" if s["needs"] else "执行中" if s["active"] else "已执行",
            flag=bool(s["needs"]),
            active=bool(s["active"]),
        )
    batches = one("""SELECT count(*) n,count(*) FILTER(WHERE review!='{}') signed,
             coalesce(sum(json_extract(summary,'$.diff')),0) diff,count(*) FILTER(WHERE state!='ready') active
             FROM (SELECT *,row_number() over(partition by family order by revision desc) pos
             FROM batch_runs WHERE project=? AND state NOT IN ('cancelled','failed')) WHERE pos=1""")
    if batches["n"]:
        left = batches["n"] - batches["signed"]
        put(
            "compare",
            f"{batches['n']} 批 · {batches['diff']:,} 项差异 · {batches['signed']} 批签收",
            "核对中" if batches["active"] else f"{left} 批待签" if left else "已有签收",
            flag=bool(left),
            active=bool(batches["active"]),
        )
    handovers = one("""WITH states AS (SELECT (SELECT state FROM dossier_events e WHERE e.record=d.id
                AND state NOT IN ('导出底稿','导出摘要','登记回执') ORDER BY seq DESC LIMIT 1) AS state,
                (SELECT decision FROM dossier_receipts r WHERE r.record=d.id) AS receipt
                FROM dossier_records d WHERE project=?)
                SELECT count(*) n,count(*) FILTER(WHERE state='待复核') pending,count(receipt) receipts FROM states""")
    if handovers["n"]:
        put(
            "delivery",
            f"交接单 {handovers['n']} 份 · 客户回执 {handovers['receipts']} 份",
            f"{handovers['pending']} 待复核" if handovers["pending"] else "已登记",
            flag=bool(handovers["pending"]),
        )
    jobs = one("""SELECT count(*) n,count(*) FILTER(WHERE mode='ssh' AND state='released') receipts,
               count(*) FILTER(WHERE state IN ('waiting','blocked','rejected','interrupted','uncertain','expired')) pending,
               count(*) FILTER(WHERE state IN ('checking','deploying')) active
               FROM (SELECT mode,state,row_number() over(partition by target,mode order by rowid desc) pos FROM release_jobs
               WHERE project=?) WHERE pos=1""")
    if jobs["n"]:
        put(
            "release",
            f"{jobs['n']} 个目标 · {jobs['receipts']} 份远程健康回执",
            f"{jobs['pending']} 待核实" if jobs["pending"] else "变更中" if jobs["active"] else "已有记录",
            flag=bool(jobs["pending"]),
            active=bool(jobs["active"]),
        )
    # An interview, preparation pack or rule draft starts work even before
    # the first generic agent task exists. Do not turn these counts into completion.
    from . import brief_progress, implementation_queue

    for kind, stage, label, page in (
        ("brief", "etl", "提纲", "需求访谈"),
        ("meeting", "etl", "访谈设计", "需求访谈"),
        ("rulebook", "compliance", "规则集", "质量规则"),
        ("delta", "compare", "差异调查", "差异调查"),
        ("ledger", "compare", "补录台账", "补录台账"),
    ):
        if kind == "brief":
            row = db.execute(
                f"""WITH heads AS ({brief_progress.HEADS}) SELECT count(*) n,sum(demo) samples FROM heads""",
                dict(project=project),
            ).fetchone()
        else:
            row = one("SELECT count(*) n,sum(demo) samples FROM (" + implementation_queue.QUERIES[kind] + ")")
        if not row["n"]:
            continue
        clue = f"{label} {row['n']}" + (f"（含演练 {row['samples']}）" if row["samples"] else "")
        if stage in result:
            result[stage]["text"] += " · " + clue
        else:
            put(stage, clue, "已登记", active=True)
            result[stage]["page"] = page
    return result


def board(db, project):
    today = requirements.today()
    plan = schedule.latest(db, project)
    return dict(
        today=today,
        plan=plan,
        metrics=schedule.assess(plan, today),
        issues=indicators(db, project),
        priority=_hot(db, project, today),
        activity=activity(db, project, today),
    )

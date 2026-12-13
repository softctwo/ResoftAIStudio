"""Find project records without returning raw evidence, document bodies or task payloads."""

import datetime as dt
import json
from .operations import _require_project
from .workbench import NAMES, checked
from .report import CST

MAX_ITEMS = 40


def _find(db, project, q, person, inbox, *, cap=MAX_ITEMS):
    items = []
    today = dt.datetime.now(CST).date().isoformat()
    limit = cap if q or inbox else 6

    def append(kind, key, title, meta, action, updated, rank=4, **extra):
        items.append(
            dict(
                kind=kind, id=key, title=title, meta=meta, action=action, updated=updated, rank=rank, **extra
            )
        )

    # Only explicit responsibility, a rejection or a pending review should add inbox work.
    if inbox or q:
        from . import schedule, implementation_queue, govern_progress, scope_progress, brief_progress

        implementation_queue.collect(db, project, q, inbox, today, limit, append)
        govern_progress.collect(db, project, q, inbox, today, limit, append)
        scope_progress.collect(db, project, q, inbox, today, limit, append)
        brief_progress.collect(db, project, q, inbox, today, limit, append)

        plan = schedule.latest(db, project)
        for item in schedule.assess(plan, today)["items"]:
            stuck = item["status"] == "受阻"
            if inbox and not (item["late"] or item["soon"] or stuck):
                continue
            if (
                q
                and q
                not in " ".join(item[k] for k in ("label", "owner", "status", "criterion", "note")).lower()
            ):
                continue
            append(
                "schedule",
                item["id"],
                item["label"] + " · " + item["criterion"],
                f"计划 V{plan['version']} · {item['owner'] or '待分派'} · {item['due']}",
                "已逾期"
                if item["late"]
                else "受阻"
                if stuck
                else "即将到期"
                if item["soon"]
                else item["status"],
                plan["created"],
                0 if item["late"] or stuck else 2,
            )
        for r in db.execute(
            """SELECT * FROM (
             SELECT d.id,d.title,d.actor,d.number,d.stage,d.created,(SELECT state FROM dossier_events e
             WHERE record=d.id AND state NOT IN ('导出底稿','导出摘要','登记回执') ORDER BY seq DESC LIMIT 1) AS state
             FROM dossier_records d WHERE project=?)
             WHERE (NOT ? OR state='待复核') AND (?='' OR instr(lower(title||' '||actor||' '||stage||' '||id),?)>0)
             ORDER BY created DESC,number DESC LIMIT ?""",
            (project, inbox, q, q, limit),
        ):
            append(
                "dossier",
                r["id"],
                r["title"],
                f"交接单 {r['number']} · {r['stage']} · {r['actor']}",
                r["state"],
                r["created"],
                1 if r["state"] == "待复核" else 4,
            )
        for r in db.execute(
            """SELECT * FROM interviews WHERE project=? AND (NOT ? OR ended=0)
              AND (?='' OR instr(lower(id||' '||title||' '||owner||' '||scenes),?)>0)
              ORDER BY (ended=0 AND due!='' AND due<?) DESC, created DESC LIMIT ?""",
            (project, inbox, q, q, today, limit),
        ):
            late = bool(not r["ended"] and r["due"] and r["due"] < today)
            append(
                "interview",
                r["id"],
                r["title"],
                "工作簿 V"
                + str(r["base"])
                + " · "
                + r["owner"]
                + " · "
                + ("已结束" if r["ended"] else r["due"] or "待结"),
                "已逾期" if late else "查看访谈",
                r["created"],
                0 if late else 2,
            )
        for row in db.execute(
            """WITH scoped AS (
         SELECT i.id,i.updated,i.state,i.asset,a.version,json_extract(i.data,'$.title') title,
         json_extract(i.data,'$.owner') owner,json_extract(i.data,'$.due') due,json_extract(i.clause,'$.id') number
         FROM trace_items i JOIN catalog_assets a ON a.id=i.asset WHERE i.project=?
        ) SELECT * FROM scoped WHERE (NOT ? OR state IN ('待验收','已退回') OR
         (state IN ('实施中','待研判') AND owner!='')) AND
         (?='' OR instr(lower(number||' '||title||' '||owner||' '||id),?)>0)
         ORDER BY (due!='' AND due<?) DESC,updated DESC LIMIT ?""",
            (project, inbox, q, q, today, limit),
        ):
            late = bool(row["state"] not in ("已验收", "不适用") and row["due"] and row["due"] < today)
            append(
                "requirement",
                row["id"],
                row["number"] + " · " + row["title"],
                "发文 V" + str(row["version"]) + " · " + row["state"] + " · " + (row["owner"] or "待分派"),
                "已逾期" if late else "追踪要求",
                row["updated"],
                0 if late else 2,
                term=row["asset"],
            )
    if q or inbox:
        from .diagnosis import _all, _head

        found = 0
        for source in _all(db, project):
            current = _head(source)
            state = "待更新" if current["stale"] else current["stage"]
            if inbox and state not in ("待复核", "已退回", "待更新"):
                continue
            if (
                q
                and q not in " ".join(current[k] for k in ("title", "id", "owner", "theme", "layer")).lower()
            ):
                continue
            late = state != "已复核" and current["due"] and current["due"] < today
            append(
                "diagnosis",
                current["id"],
                current["title"],
                f"{current['theme']} · {current['owner']} · {current['count']} 条问题 · V{current['version']}",
                state,
                current["created"],
                0 if late or state == "待更新" else 2,
            )
            found += 1
            if found == limit:
                break
    # Keep operational queries independent of full text hidden in evidence and task payloads.
    for row in db.execute(
        """WITH scoped AS (
       SELECT c.id,coalesce(i.label||' '||k.external,'') tracker,json_extract(content,'$.title') title,json_extract(content,'$.status') status,
       coalesce(json_extract(content,'$.due'),'') due,json_extract(content,'$.owner') owner,
       json_extract(content,'$.priority') priority, json_extract(content,'$.category') category,updated
       FROM cases c LEFT JOIN issue_keys k ON c.id=k.ticket AND c.project=k.project
       LEFT JOIN issue_imports i ON i.id=k.last_import AND i.project=c.project WHERE c.project=?)
       SELECT * FROM scoped
       WHERE (NOT ? OR status!='已关闭') AND (?='' OR instr(lower(title||' '||owner||' '||category||' '||tracker),?)>0
       OR lower(id)=? OR (? AND instr(lower(id),?)>0) OR lower(substr(id,1,8)||substr(id,33))=?)
       ORDER BY (status!='已关闭' AND due!='' AND due<=?) DESC,
       (status!='已关闭' AND priority='高') DESC,updated DESC LIMIT ?""",
        (project, inbox, q, q, q, len(q) >= 8, q, q, today, limit),
    ):
        active = row["status"] != "已关闭"
        urgent = active and row["due"] and row["due"] <= today
        action = ("已逾期" if row["due"] < today else "今日到期") if urgent else row["status"]
        priority = 0 if urgent else 1 if active and row["priority"] == "高" else 4
        meta = " · ".join(
            x
            for x in [row["tracker"], row["category"], row["priority"] + "优先级", row["owner"], row["due"]]
            if x
        )
        append("case", row["id"], row["title"], meta, action, row["updated"], priority)
    for row in db.execute(
        """SELECT id,title,kind,status,filename,created FROM tasks WHERE project=?
       AND (NOT ? OR status IN ('waiting','failed')) AND (?='' OR instr(lower(title||' '||id||' '||filename),?)>0)
       ORDER BY created DESC,rowid DESC LIMIT ?""",
        (project, inbox, q, q, limit),
    ):
        action = dict(done="已完成", running="执行中", waiting="待确认", failed="未通过")[row["status"]]
        append(
            "task",
            row["id"],
            row["title"],
            NAMES[row["kind"]] + (" · " + row["filename"] if row["filename"] else ""),
            action,
            row["created"],
            1 if row["status"] == "failed" else 3,
            agent=row["kind"],
        )
    for r in db.execute(
        """SELECT id,revision,created,state,review!='{}' signed,json_extract(config,'$.name') name,
         json_extract(config,'$.date') dt, json_extract(config,'$.scheme') scheme
         FROM batch_runs b WHERE project=? AND (NOT ? OR (review='{}' AND state IN ('ready','failed')
         AND NOT EXISTS (SELECT 1 FROM batch_runs n WHERE n.family=b.family AND n.revision>b.revision AND n.state!='cancelled')))
         AND (?='' OR instr(lower(json_extract(config,'$.name')||' '||json_extract(config,'$.date')||' '||id||' '||family),?)>0)
         ORDER BY created DESC,rowid DESC LIMIT ?""",
        (project, inbox, q, q, limit),
    ):
        action = dict(
            ready="已复核" if r["signed"] else "待复核",
            queued="排队中",
            running="执行中",
            failed="执行失败",
            cancelled="已停止",
            stopping="停止中",
        )
        append(
            "batch",
            r["id"],
            r["name"] + " · V" + str(r["revision"]),
            r["scheme"] + " · " + r["dt"],
            action.get(r["state"], "查看"),
            r["created"],
            1 if r["state"] == "failed" else 2,
        )
    if inbox:
        if person is None or "publish" in person.rights(project):
            for r in db.execute(
                """SELECT id,author,created,json_extract(content,'$.title') title,json_extract(content,'$.kind') kind
               FROM knowledge_inbox WHERE project=? AND state='待复核' AND creator<>?
               AND (?='' OR instr(lower(json_extract(content,'$.title')||' '||author),?)>0)
               ORDER BY created LIMIT ?""",
                (project, person.id if person else "", q, q, limit),
            ):
                append(
                    "review",
                    r["id"],
                    r["title"],
                    r["kind"] + " · " + r["author"],
                    "共享复核",
                    r["created"],
                    2,
                )
        from . import product_round

        for r, action in product_round.waiting(db, project, q, limit):
            append(
                "product",
                r["id"],
                r["title"],
                "产品版本 · " + r["rel"],
                action,
                r["updated"],
                1 if r["state"] else 2,
            )
    else:
        for r in db.execute(
            """SELECT id,updated,version,json_extract(content,'$.kind') kind,json_extract(content,'$.title') title,
              json_extract(content,'$.area') area,json_extract(content,'$.status') status FROM knowledge
              WHERE ?='' OR instr(lower(title||' '||area||' '||id||' '||json_extract(content,'$.solution')||' '||json_extract(content,'$.release')),?)>0
              ORDER BY updated DESC,rowid DESC LIMIT ?""",
            (q, q, limit),
        ):
            append(
                "product" if r["kind"] == "产品需求" else "knowledge",
                r["id"],
                r["title"],
                r["area"] + " · V" + str(r["version"]),
                r["status"],
                r["updated"],
            )
        if q:
            for r in db.execute(
                """SELECT a.id,a.system,a.version,a.created,f.table_name,f.field,f.name
                   FROM customer_versions a JOIN customer_fields f ON a.id=f.asset
                   WHERE a.project=? AND f.status!='移除'
                   AND a.version=(SELECT max(n.version) FROM customer_versions n WHERE n.project=a.project AND n.system_key=a.system_key)
                   AND instr(lower(f.address||' '||f.name||' '||f.table_label),?)>0
                   ORDER BY a.created DESC,f.address LIMIT ?""",
                (project, q, limit),
            ):
                field = r["table_name"] + "." + r["field"]
                append(
                    "customer",
                    r["id"],
                    field,
                    r["name"] + " · " + r["system"] + " V" + str(r["version"]),
                    "客户元数据",
                    r["created"],
                    term=field,
                )
            for r in db.execute(
                """SELECT DISTINCT a.id,a.created,a.kind,a.version,f.name,f.field,f.table_name
                FROM catalog_assets a JOIN catalog_fields f ON a.id=f.asset WHERE a.project=?
                AND instr(lower(f.table_name||'.'||f.field||' '||f.name),?)>0
                ORDER BY a.created DESC,a.version DESC LIMIT ?""",
                (project, q, limit),
            ):
                field = ".".join(x for x in [r["table_name"], r["field"]] if x)
                append(
                    "field",
                    r["id"],
                    field,
                    r["name"]
                    + " · "
                    + ("映射" if r["kind"] == "mapping" else "字典")
                    + " V"
                    + str(r["version"]),
                    "字段定义",
                    r["created"],
                    term=field,
                )
    if inbox and person and "publish" in person.rights(project):
        for row in db.execute(
            """SELECT id,title,version,created,author FROM standard_editions
          WHERE project=? AND state='待复核' AND member<>?
          AND instr(lower(code||' '||title||' '||author),?)>0 ORDER BY created LIMIT ?""",
            (project, person.id, q, limit),
        ):
            append(
                "standardReview",
                row["id"],
                row["title"],
                f"接口 V{row['version']} · {row['author']}",
                "待复核",
                row["created"],
                2,
            )
    if q or inbox:
        for row in db.execute(
            """WITH used AS (
                  SELECT v.series,max(v.version) adopted FROM standard_uses u JOIN standard_editions v ON u.edition=v.id
                  WHERE u.project=? GROUP BY v.series
           ) SELECT id,code,title,version,reviewed,adopted FROM (
           SELECT s.id,s.code,s.title,s.version,s.reviewed,used.adopted,
             row_number() OVER (PARTITION BY s.series ORDER BY s.version DESC) slot
           FROM standard_editions s LEFT JOIN used ON used.series=s.series
           WHERE s.state='已发布' AND (s.project=? OR s.space='*')
        ) WHERE slot=1 AND instr(lower(code||' '||title),?)>0 AND (?=0 OR adopted<version)
        ORDER BY reviewed DESC LIMIT ?""",
            (project, project, q, inbox, limit),
        ):
            prior = row["adopted"]
            update = prior and prior < row["version"]
            append(
                "standard",
                row["id"],
                row["title"],
                row["code"] + " · V" + str(row["version"]) + (" · 已采纳 V" + str(prior) if prior else ""),
                "标准有更新" if update else "接口定义",
                row["reviewed"],
                3,
            )
    if q and not inbox:
        for row in db.execute(
            """SELECT id,created,summary FROM pg_receipts
        WHERE project=? AND instr(lower(id||' '||json_extract(summary,'$.scene')||' '||json_extract(summary,'$.target')
          ||' '||json_extract(summary,'$.date')||' '||'PostgreSQL 工程回执'),?)>0 ORDER BY created DESC LIMIT ?""",
            (project, q, limit),
        ):
            x = json.loads(row["summary"])
            append(
                "pg",
                row["id"],
                x["target"],
                f"{x['scene']} · {x['date']} · {x['status']}",
                "工程回执",
                row["created"],
            )
    if inbox:
        return sorted(items, key=lambda r: (r["rank"], -r["updated"]))
    return sorted(items, key=lambda r: (not (q and q in r["title"].lower()), -r["updated"]))


def handle(service, body, person=None):
    project = checked(body.get("project"), 50)
    op = checked(body.get("op"), 10)
    q = checked(body.get("q", ""), 100).lower().removeprefix("req-")
    if op not in ("inbox", "search", "badge", "desk"):
        raise ValueError("请选择待办或搜索范围")
    with service.db() as db:
        db.execute("BEGIN")
        _require_project(db, project)
        if op == "desk":
            from . import delivery_queue

            today = dt.datetime.now(CST).date().isoformat()
            items = _find(db, project, q, person, True, cap=MAX_ITEMS + 1)
            return delivery_queue.snapshot(db, project, items, q, today, MAX_ITEMS)
        if op == "badge":
            if db.execute(
                """SELECT 1 FROM cases WHERE project=? AND json_extract(content,'$.status')!='已关闭' LIMIT 1""",
                (project,),
            ).fetchone():
                return dict(active=True)
            return dict(active=bool(_find(db, project, "", person, True)))
        items = _find(db, project, q, person, op == "inbox")
        return dict(items=items, limit=MAX_ITEMS if q or op == "inbox" else 6)

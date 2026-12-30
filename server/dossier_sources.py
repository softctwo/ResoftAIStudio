"""Build a project-scoped release list. Keys follow a series, fingerprints follow its exact revision."""

from __future__ import annotations

import hashlib
import json

from . import (
    book_reviews,
    batch_filing,
    batches,
    diagnosis,
    extracts,
    materials,
    meta_lineage,
    quality_evidence,
    requirements,
    trace_proof,
    releases,
    implementation_sources,
    interview_form,
    issue_closure,
    release_proof,
)

TYPES = {
    "scope": "报表范围核验",
    "policy": "监管要求",
    "dictionary": "客户字典",
    "interview": "业务访谈",
    "meeting": "需求访谈",
    "mapping": "取数设计",
    "rulebook": "质量规则",
    "extract": "源表联调",
    "pg": "取数工程回执",
    "test": "数据测试",
    "compliance": "合规校验",
    "cross": "跨表勾稽",
    "batch": "报送比对",
    "delta": "差异调查",
    "ledger": "补录台账",
    "diagnosis": "归因复盘",
    "release": "部署回执",
    "report": "项目文档",
}
HEADS = {"batch": "batch_runs", "quality": "quality_runs", "extract": "extract_runs"}
NEXT = {
    "关联的批次问题尚未关闭": "关联的批次问题尚未关闭。请到「交付批次」完成复测并关闭问题单。",
    "没有通过联调的结果文件": "没有通过联调的结果文件。请到「ETL 开发 → 源表联调」换源复测并通过后再纳入交接。",
    "没有有效输出行": "没有有效输出行。请到「ETL 开发 → 源表联调」检查源表和过滤条件后重新联调。",
    "联调复测覆盖不足": "联调复测覆盖不足。请到「ETL 开发 → 源表联调」补齐复测范围。",
    "工作簿已更新，请重新联调": "工作簿已更新，请重新联调。请到「ETL 开发 → 源表联调」按当前工作簿再跑一次。",
}
FORMAL_RECEIPT = (
    "请到「应用部署」完成 SSH 发布并取得健康回执，或完成工程包发布并取得工程包回执"
)


def _qa_page(kind):
    if kind in ("compliance", "cross"):
        return "合规校验"
    if kind == "extract":
        return "ETL 开发 → 源表联调"
    if kind == "batch":
        return "交付批次"
    return "数据测试"


def _where(notes, kind="test"):
    page = _qa_page(kind)
    guided = []
    for note in notes:
        if note == "尚未复核":
            if kind == "extract":
                guided.append("尚未复核。请回到「ETL 开发 → 源表联调」，在结果通过后点「确认复测」。")
            elif kind in ("compliance", "cross"):
                guided.append("尚未复核。请回到「合规校验」，在结果通过后点「确认复测」。")
            else:
                guided.append("尚未复核。请回到「数据测试」，在结果通过后点「确认复测」。")
        elif note == "关联的测试问题尚未关闭":
            guided.append(f"关联的测试问题尚未关闭。请到「{page}」确认复测，再到「问题台账」关闭问题单。")
        elif note == "无有效检查":
            guided.append(f"无有效检查。请到「{page}」核对规则后重新执行。")
        elif note in NEXT:
            guided.append(NEXT[note])
        elif note.startswith("仍有 ") and "需关联通过的复测" in note:
            guided.append(note + f"。请到「{page}」发起复测。")
        else:
            guided.append(note)
    return guided


def _release_gap(mode, state, resolution=""):
    if mode == "local":
        if state != "verified":
            return "本地沙箱尚未验证完成。请到「应用部署」查看发布状态并重新发布。"
        return (
            "本地沙箱已验证，还不是正式部署回执。"
            + FORMAL_RECEIPT
            + "；试用交接可只选已闭环的联调和测试成果，或改用内部移交。"
        )
    if mode == "drill":
        if state != "drilled":
            return "离线演练尚未完成。请到「应用部署」重新运行演练。"
        return (
            "离线演练已完成，还不是正式部署回执。"
            + FORMAL_RECEIPT
            + "；试用交接可只选已闭环的联调和测试成果，或改用内部移交。"
        )
    if mode == "package":
        return "缺少工程包回执。请到「应用部署」完成工程包预检、确认并切换版本。"
    if mode == "ssh" and state == "uncertain" and not resolution:
        return "远程状态待核实。请到「应用部署」登记核实结论，再重新预检并确认发布。"
    return "缺少远程健康回执。请到「应用部署」完成 SSH 预检、确认并等待健康回执。"


def signature(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _entry(
    kind,
    series,
    key,
    title,
    version,
    summary,
    stamp,
    *,
    raw,
    blocks=(),
    warnings=(),
    sample=False,
    drill=False,
):
    return dict(
        kind=kind,
        key=kind + ":" + str(series),
        id=str(key),
        title=title,
        revision=str(version),
        summary=summary,
        updated=stamp,
        blocks=list(blocks),
        warnings=list(warnings),
        sample=bool(sample),
        drill=bool(drill),
        digest=signature(raw),
    )


def ledger(db, project):
    """Even a partial delivery must disclose residual counts. No ticket narrative in the customer view."""
    total = 0
    opened = []
    high = 0
    h = hashlib.sha256()
    for r in db.execute(
        """SELECT id,version,updated,content FROM cases WHERE project=? ORDER BY id""", (project,)
    ):
        total += 1
        h.update(signature(list(r)).encode("ascii"))
        data = json.loads(r["content"])
        if issue_closure.settled_in(db, r["id"], data):
            continue
        high += int(data.get("priority") == "高")
        opened.append(
            dict(
                id=r["id"],
                version=r["version"],
                **{k: data.get(k, "") for k in ("category", "priority", "title", "owner", "due", "status")},
            )
        )
    opened.sort(key=lambda r: (r["priority"] != "高", not r["due"], r["due"], r["id"]))
    return dict(
        total=total,
        open=len(opened),
        high=high,
        unassigned=sum(not x["owner"] for x in opened),
        digest=h.hexdigest(),
    ), opened


def _requirements(db, project, proof):
    for doc in db.execute(
        """SELECT id,title,version,digest,created FROM catalog_assets WHERE project=? AND kind='policy'
                  ORDER BY version DESC""",
        (project,),
    ):
        matrix = requirements.matrix(db, project, doc["id"], proof)
        c = matrix["summary"]
        pending = c["total"] - c["accepted"] - c["excluded"]
        blocks = []
        if not c["total"]:
            blocks.append("没有已登记的监管要求")
        if pending:
            blocks.append(
                f"{pending} 项未完成，其中 {c['stale']} 项待重验。请到「法规与需求 → 要求追踪」完成验收或不适用。"
            )
        frozen = [(v["id"], v["version"], v["state"], v["blocked"]) for v in matrix["items"]]
        yield _entry(
            "policy",
            doc["id"],
            doc["id"],
            doc["title"],
            "V" + str(doc["version"]),
            f"{c['total']} 项 · 已验收 {c['accepted']} · 不适用 {c['excluded']}",
            max([i["updated"] for i in matrix["items"]] + [doc["created"]]),
            raw=[doc["digest"], frozen],
            blocks=blocks,
        )


def _design(db, project, proof, *, only_dictionary=False):
    for r in db.execute(
        """SELECT * FROM customer_versions v WHERE project=? AND
      version=(SELECT max(version) FROM customer_versions x WHERE x.project=v.project AND x.system_key=v.system_key)
      ORDER BY created DESC,system_key""",
        (project,),
    ):
        s = json.loads(r["summary"])
        yield _entry(
            "dictionary",
            signature(r["system_key"])[:24],
            r["id"],
            r["system"],
            "V" + str(r["version"]),
            f"{s['tables']:,} 张表 · {s['fields']:,} 个字段",
            r["created"],
            raw=[r["id"], r["digest"], s],
        )
    if only_dictionary:
        return
    for r in db.execute(
        """SELECT i.*, (SELECT count(*) FROM interview_changes WHERE form=i.id) adopted,
                   (SELECT max(created) FROM interview_status WHERE form=i.id) latest
                   FROM interviews i WHERE project=? ORDER BY created DESC,id""",
        (project,),
    ):
        events = [
            list(x)
            for x in db.execute("SELECT * FROM interview_status WHERE form=? ORDER BY rowid", (r["id"],))
        ]
        yield _entry(
            "interview",
            r["id"],
            r["id"],
            r["title"],
            "V" + str(r["base"]),
            f"{r['owner']} · {r['amount']} 行 · 采纳 {r['adopted']} 次",
            max(r["created"], r["latest"] or 0),
            raw=[dict(r), events],
            blocks=[] if r["ended"] else ["访谈尚未结束"],
        )
    if not proof.version:
        return
    r = db.execute(
        "SELECT created,name,data FROM mapping_books WHERE project=? AND version=?", (project, proof.version)
    ).fetchone()
    b = proof.book
    blocks = []
    warnings = []
    if b:
        scenes = interview_form.overview(b)
        usable = 0
        for i in scenes:
            try:
                usable += int(b.scene(i["id"]).info["ready"])
            except ValueError:
                pass
        summary = f"{len(b.tables)} 张表 · 可联调 {usable}/{len(scenes)} 个场景 · {sum(x['links'] for x in scenes)} 条取数"
        if not scenes or usable < len(scenes) or b.issues:
            blocks.append("存在取数缺口或结构错误。请到「ETL 开发」核对未就绪场景并完成联调预检。")
        if b.pending:
            warnings.append(
                f"工作簿仍有 {b.pending} 个访谈问题未结。"
                "请到「ETL 开发」打开工作表「访谈问题」，更新状态并保存工作簿。"
            )
    else:
        summary = "非标准工作簿"
        blocks.append("请确认工作簿版本及前六个工作表")
    if reason := book_reviews.blocker(db, project, proof.version):
        blocks.append(reason)
    yield _entry(
        "mapping",
        "head",
        proof.version,
        r["name"],
        "V" + str(proof.version),
        summary,
        r["created"],
        raw=hashlib.sha256(r["data"]).hexdigest(),
        blocks=blocks,
        warnings=warnings,
    )


def _runs(db, project, source, proof, *, with_period=False):
    expr = "json_extract(config,'$.family')" if source == "extract" else "family"
    table = HEADS[source]
    for r in db.execute(
        f"""SELECT * FROM (SELECT *,row_number() OVER(PARTITION BY {expr} ORDER BY rowid DESC) AS position
      FROM {table} WHERE project=? AND state NOT IN ('cancelled','failed'))
      WHERE position=1 ORDER BY created DESC,id""",
        (project,),
    ):
        cfg = json.loads(r["config"])
        result = json.loads(r["summary"])
        key = r["id"]
        verified = r["state"] == "ready"
        notes = [] if verified else [r["step"] or "尚未取得有效结果"]
        warnings = []
        sample = cfg.get("demo", False)
        date = ""
        if source == "extract":
            group = cfg["family"]
            version = cfg["round"]
            name = cfg["name"]
            kind = "extract"
            date = cfg["date"]
            summary = f"{cfg['scene']} · 工作簿 V{cfg['version']} · {result.get('rows', 0):,} 行 · {result.get('issues', 0):,} 项异常"
            if cfg["version"] != proof.version:
                notes.append("工作簿已更新，请重新联调")
            if result.get("issues") or not r["output"]:
                notes.append("没有通过联调的结果文件")
            if verified and not result.get("rows"):
                notes.append("没有有效输出行")
            if result.get("comparison", {}).get("covered") is False:
                notes.append("联调复测覆盖不足")
            if db.execute(
                """SELECT 1 FROM extract_hits h JOIN cases c ON c.id=h.ticket WHERE h.run=? AND c.project=?
                      AND json_extract(c.content,'$.status')!='已关闭' LIMIT 1""",
                (key, project),
            ).fetchone():
                notes.append("关联的联调问题尚未关闭。请到「ETL 开发 → 源表联调」打开「复测变化」，确认复测后关闭。")
        elif source == "batch":
            group = r["family"]
            version = r["revision"]
            name = cfg["name"]
            kind = "batch"
            date = cfg["date"]
            sample = r["demo"]
            decision = json.loads(r["review"]).get("decision", "待签收")
            summary = (
                f"{batch_filing.caption(cfg)} · {result.get('total', 0):,} 项 · "
                f"{result.get('diff', 0):,} 项差异 · {decision}"
            )
            if decision == "附说明签收":
                warnings.append("有签收例外，须确认剩余风险")
            if result.get("failures"):
                notes.append("附加规则仍有违规")
            if cfg.get("sameSource"):
                warnings.append("两侧材料内容相同，须说明独立取数依据")
            if db.execute(
                """SELECT 1 FROM batch_hits h JOIN cases c ON c.id=h.ticket WHERE h.run=? AND c.project=?
                      AND json_extract(c.content,'$.status')!='已关闭' LIMIT 1""",
                (key, project),
            ).fetchone():
                notes.append("关联的批次问题尚未关闭")
        else:
            group = r["family"]
            version = r["revision"]
            name = cfg["plan"]["name"]
            kind = cfg["plan"]["kind"]
            date = cfg["plan"].get("date", "")
            checks = result.get("checks", result.get("evaluated", 0))
            summary = (
                f"{result.get('rows', 0):,} 行 · {checks:,} 次检查 · 异常 {result.get('issues', 0):,} 项"
            )
            bounds = result.get("population")
            if bounds:
                date = bounds["day"] or date
                summary += f" · 原材料 {bounds['total']:,} 行 · 范围外 {bounds['outside']:,} 行"
                if not bounds["day"]:
                    summary += " · 未逐行核对报告日"
                if any(g["missing"] for g in bounds["groups"]):
                    summary += " · 有允许未覆盖的代码"
            if result.get("issues") or result.get("unchecked"):
                notes.append(
                    f"规则存在异常或未执行。请到「{_qa_page(kind)}」用修复样本复测，异常清零后再确认复测。"
                )
            if verified and not checks:
                notes.append("无有效检查")
            if kind == "cross":
                from . import cross_edition

                regime = cross_edition.status(db, project, key, cfg)
                if regime["state"] in ("未绑定", "待复核", "示例"):
                    notes.append(regime["message"])
                review = db.execute(
                    "SELECT catalog,version,version_date,source,title,actor,note,created FROM cross_edition_reviews WHERE run=?",
                    (key,),
                ).fetchone()
        if verified:
            try:
                notes.extend(proof.one("batch" if kind == "batch" else "task", key)["issues"])
            except ValueError as exc:
                notes.append(str(exc))
        raw = [key, r["sha"], r["state"], r["config"], r["summary"], r["review"] if kind == "batch" else ""]
        if kind == "cross":
            raw.append(
                dict(
                    state=regime["state"],
                    current=regime["current"],
                    review=dict(review) if review else None,
                )
            )
        if source == "quality":
            from . import quality_cases

            gov = quality_cases.governed(db, project, group)
            if gov:
                raw.append(gov)
                summary += (
                    f" · 整改 {gov['total'] - gov['pending']}/{gov['total']} 组已核验"
                    if gov["run"] == key
                    else " · 分组待同步"
                )
        item = _entry(
            kind,
            group,
            key,
            name,
            "第 " + str(version) + " 轮",
            (date + " · " if date else "") + summary,
            r["completed"] or r["created"],
            raw=raw,
            blocks=dict.fromkeys(_where(notes, kind)),
            warnings=warnings,
            sample=sample,
        )
        if with_period:
            item["date"] = (cfg.get("book") or {}).get("day") or date
            if source == "extract":
                item.update(scene=cfg["scene"], target=cfg["target"])
            if source == "batch" and cfg.get("grid"):
                grid = cfg["grid"]
                item.update(code=grid["report"], org=grid["org"])
                item["summary"] = grid["report"] + " · " + grid["org"] + " · " + item["summary"]
            if source == "quality" and cfg.get("book"):
                item.update(edition=cfg["book"]["id"])
        yield item


def _package_sample(db, project, row):
    if row["mode"] != "package":
        return row["mode"] != "ssh"
    item = db.execute(
        "SELECT sample FROM package_artifacts WHERE project=? AND version=?",
        (project, row["version"]),
    ).fetchone()
    return True if item is None else bool(item["sample"])


def _closing(db, project):
    for r in db.execute(
        """SELECT * FROM (SELECT *,row_number() over(partition by target,mode order by rowid desc) AS n
           FROM release_jobs WHERE project=?) WHERE n=1 ORDER BY created DESC,id""",
        (project,),
    ):
        success = r["state"] == "released" and r["mode"] in ("ssh", "package")
        label = releases.LABELS.get(r["state"], r["state"])
        blocks = []
        if not success:
            blocks.append(_release_gap(r["mode"], r["state"], r["resolution"]))
        elif r["mode"] == "ssh":
            try:
                if not release_proof.verify(db, r):
                    blocks.append("发布未绑定可复核的验证成果。请到「应用部署」核对发布依据。")
            except ValueError:
                blocks.append("发布依据已变化，需重新核实。请到「应用部署」重新预检并确认。")
        yield _entry(
            "release",
            signature([r["mode"], r["target"]])[:24],
            r["id"],
            r["target"],
            r["version"],
            r["action"] + " · " + label,
            r["updated"],
            raw=dict(r),
            blocks=blocks,
            sample=_package_sample(db, project, r),
            drill=r["mode"] == "drill",
        )
    db.create_function("report_fingerprint", 1, lambda s: hashlib.sha256(s.encode()).hexdigest())
    for r in db.execute(
        """SELECT id,kind,title,created,status,reviewed,filename,report_fingerprint(result) FROM tasks
                      WHERE project=? AND kind IN ('delivery','weekly') AND status='done' AND has_word=1
                      ORDER BY created DESC,id""",
        (project,),
    ):
        yield _entry(
            "report",
            r["id"],
            r["id"],
            r["title"],
            "Word",
            "项目周报" if r["kind"] == "weekly" else "实施交付文档",
            r["created"],
            raw=list(r),
        )


def _pg_returns(db, project, proof, *, with_period=False):
    # A replacement for the same reporting date, input mode and scene invalidates an old handover.
    rows = db.execute(
        """SELECT * FROM (SELECT *,row_number() OVER (
          PARTITION BY json_extract(summary,'$.date'),json_extract(summary,'$.scene'),json_extract(summary,'$.sourceMode')
          ORDER BY created DESC,rowid DESC) AS slot
          FROM pg_receipts WHERE project=?) WHERE slot=1""",
        (project,),
    )
    current = None
    for row in rows:
        x = json.loads(row["summary"])
        if current is None:
            current = meta_lineage.editions(db, project, proof.book) if proof.book else []
        cohort = signature([x["date"], x["scene"], x["sourceMode"]])
        mode = "文件" if x["sourceMode"] == "files" else "授权视图"
        blocks = []
        warnings = []
        if x["state"] == "blocked":
            blocks.append("异常拦截，需提供新的通过回执")
        if x["status"] == "同源不符":
            blocks.append("本地结果与外部回执有差异")
        if x["status"] == "仅核对附件":
            warnings.append("缺少同源联调核对，复核时请确认外部执行依据")
        if (
            proof.version != x["version"]
            or not proof.book
            or proof.book.digest != json.loads(row["receipt"])["workbook"]
        ):
            blocks.append("工作簿已更新，请按当前版本重新执行")
        if x["metadata"] != current:
            blocks.append("客户字典已更新，请核对映射基线")
        entry = _entry(
            "pg",
            cohort,
            row["id"],
            f"{x['name'] or x['scene']} · {x['date']} · {mode}",
            "V" + str(x["version"]),
            f"{x['scene']} · 结果 {x['projected']:,} 行 · {x['items']:,} 项异常 · {x['status']}",
            row["created"],
            raw=[dict(row), current, proof.version],
            blocks=blocks,
            warnings=warnings,
            sample=x["demo"],
        )
        if with_period:
            entry.update(date=x["date"], scene=x["scene"])
        yield entry


def inventory(db, project, selected=None):
    p = trace_proof.Proof(db, project)
    groups = {k.split(":", 1)[0] for k in selected} if selected is not None else set(TYPES)

    def members():
        if "scope" in groups:
            from . import scope_board

            yield from scope_board.inventory(db, project, selected)
        if "policy" in groups:
            yield from _requirements(db, project, p)
        if groups & {"dictionary", "interview", "mapping"}:
            yield from _design(db, project, p)
        for kind in ["extract", "quality", "batch"]:
            if kind in groups or kind == "quality" and groups & {"test", "compliance", "cross"}:
                yield from _runs(db, project, kind, p)
        if groups & implementation_sources.KINDS:
            yield from implementation_sources.records(db, project, groups, p.version)
        if "pg" in groups:
            yield from _pg_returns(db, project, p)
        if "diagnosis" in groups:
            for row in diagnosis._all(db, project):
                h = diagnosis._head(row)
                ok = h["stage"] == "已复核" and not h["stale"]
                yield _entry(
                    "diagnosis",
                    h["id"],
                    h["id"],
                    h["title"],
                    "V" + str(h["version"]),
                    f"{h['count']} 项关联问题 · {h['stage']}",
                    h["created"],
                    raw=dict(row),
                    blocks=[] if ok else ["归因待复核或问题记录已有变化"],
                )
        if groups & {"release", "report"}:
            yield from _closing(db, project)

    return {x["key"]: x for x in members() if selected is None or x["key"] in selected}


def check_files(service, db, project, items):
    """Hash complete inputs and evidence on submission, signature and customer export."""
    checked = set()
    for item in items:
        kind = item["kind"]
        key = item["id"]
        if kind == "scope":
            from . import scope_board

            scope_board.verify_item(service, db, project, item)
            continue
        if kind in implementation_sources.KINDS:
            implementation_sources.verify(service, db, project, item, checked)
            continue
        if kind not in {"batch", "test", "cross", "compliance", "extract", "dictionary", "release", "pg"}:
            continue
        if kind == "release":
            if not item["blocks"]:
                release_proof.verify(db, releases._get(db, project, key), service)
            continue
        if kind not in ("dictionary", "pg"):
            group = kind if kind in HEADS else "quality"
            row = db.execute(
                f"SELECT * FROM {HEADS[group]} WHERE project=? AND id=?", (project, key)
            ).fetchone()
            if row["state"] in ("ready", "blocked"):
                if kind == "batch":
                    batches.verify_result(service, project, row)
                elif kind == "extract":
                    with extracts.evidence(service, project, row):
                        pass
                else:
                    quality_evidence.path_for(service, row)
        inputs = list(
            db.execute(
                """SELECT m.id FROM material_uses u JOIN materials m ON m.id=u.material
                            WHERE u.run=? AND m.project=?""",
                (key, project),
            )
        )
        if not inputs:
            raise ValueError("缺少所选成果的材料索引")
        for src in inputs:
            if src[0] not in checked:
                materials.verify(service, project, materials.get(db, project, src[0]))
                checked.add(src[0])
    return len(checked)

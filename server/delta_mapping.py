"""Trace a tested output column to a specific project workbook, decision and interview paragraph.

A name match only proposes a correspondence. Saved evidence always pins the selected edition,
the edition compared at the time and a human explanation of how the tested file was produced.
"""

from __future__ import annotations

from collections import defaultdict, Counter
import unicodedata

from . import etl_design, mapping_store, meetings, meta_lineage, standard_spec as spec
from .reconciliation import required
from .workbench import checked

OPS = {"mapIndex", "mapCheck", "mapApply", "mapDetach"}
MAX = 24


def norm(s):
    return unicodedata.normalize("NFKC", s).strip().casefold()


def topics(facts):
    run = facts["run"]
    rows = facts["items"]
    from .delta_fields import investigate

    changes = Counter(field for r in rows for field in investigate(r))
    result = []
    used = set()

    def add(kind, index, pair, count):
        left = pair["left"]
        if not left or (left, pair["right"]) in used:
            return
        used.add((left, pair["right"]))
        result.append(dict(id=kind + str(index + 1), kind=kind, left=left, right=pair["right"], count=count))

    add(
        "金额",
        0,
        run["value"],
        sum(
            r["delta"] not in (None, "", "0") or run["value"]["left"] in r.get("qualityFields", [])
            for r in rows
        ),
    )
    for i, pair in enumerate(run["attributes"]):
        if changes[pair["left"]]:
            add("字段", i, pair, changes[pair["left"]])
    for i, pair in enumerate(run["fields"]):
        add("业务键" if run["grain"] == "明细" else "分组", i, pair, 0)
    for i, pair in enumerate(run["groups"]):
        add("分组", i, pair, changes[pair["left"]])
    return result


class Project:
    def __init__(self, db, project, facts):
        self.db = db
        self.project = project
        self.facts = facts
        self.cols = topics(facts)
        self.versions = mapping_store.versions(db, project)
        self.latest = self.versions[0]["version"] if self.versions else 0
        self.books = {}

    def book(self, v):
        if type(v) is not int or v < 1 or v > self.latest:
            raise ValueError("请选择本项目已保存的 Mapping 版本")
        if v not in self.books:
            version, raw = meta_lineage.load(self.db, self.project, v)
            self.books[v] = etl_design.Workbook(raw, version, self.facts["run"]["date"])
        return self.books[v]

    def menu(self, body):
        common = dict(
            versions=self.versions,
            topics=self.cols,
            limit=MAX,
            scenes=[],
            targets=[],
            fit={},
            latest=self.latest,
        )
        if not self.latest:
            return common
        v = body.get("version") or self.latest
        if type(v) is not int or v <= 0 or v > self.latest:
            raise ValueError("选择的 Mapping 版本不存在")
        try:
            book = self.book(v)
        except ValueError as exc:
            return dict(common, version=v, incompatible=str(exc)[:200])
        preferences = {t["id"]: [] for t in self.cols}
        all_fields = {}
        plans = []
        for scene, (line, s) in book.scenes.items():
            tbl = s[1]
            table = book.tables.get(tbl, ["", "", ""])
            if tbl not in all_fields:
                all_fields[tbl] = catalog(book, tbl)
            targets, lookup = all_fields[tbl]
            matches = {}
            for col in self.cols:
                found = link(col, lookup)
                if found:
                    matches[col["id"]] = found
                    if not found["manual"]:
                        preferences[col["id"]].append(scene)
            # Rank by implicated attributes first. A shared key alone should not dominate.
            hits = sum(
                1
                for col in self.cols
                if col["id"] in matches and col["count"] and not matches[col["id"]]["manual"]
            )
            precise = sum(not m["manual"] for m in matches.values())
            plans.append(
                dict(
                    id=scene,
                    line=line,
                    table=table[1],
                    label=table[2],
                    name=s[2],
                    hits=hits,
                    precise=precise,
                    possible=len(matches),
                    size=len(targets),
                    omitted=len(book.fields.get(tbl, {})) - len(targets),
                    duplicate=sum(len(lookup["physical", norm(w["field"])]) > 1 for w in targets),
                )
            )
        plans.sort(key=lambda s: (-s["hits"], -s["precise"], -s["possible"], s["line"]))
        if not plans:
            return dict(common, version=v, incompatible="该工作簿没有取数场景")
        scene = body.get("scene") or plans[0]["id"]
        if not isinstance(scene, str) or scene not in book.scenes:
            raise ValueError("选择的取数场景不存在")
        _, s = book.scenes[scene]
        targets, lookup = all_fields[s[1]]
        fit = {}
        for col in self.cols:
            item = link(col, lookup)
            if item:
                fit[col["id"]] = dict(item, scenes=len(preferences[col["id"]]))
        return dict(common, version=v, scenes=plans, scene=scene, targets=targets, fit=fit)


def catalog(book, tbl):
    index = defaultdict(set)
    targets = []
    title = book.tables.get(tbl, ["", ""])[1]
    for id, (line, t) in book.fields.get(tbl, {}).items():
        if book.invalid.get((1, (id,))) or not id or not t[2]:
            continue
        targets.append(dict(id=id, field=t[2], label=t[3], line=line, key=t[5] == "Y"))
        for category, value in [("physical", t[2]), ("physical", title + "." + t[2]), ("label", t[3])]:
            if value:
                index[category, norm(value)].add(id)
    return targets, index


def link(col, lookup):
    def choose(key, value):
        return lookup.get((key, norm(value)), set())

    a, b = choose("physical", col["left"]), choose("physical", col["right"])
    if a and b and a != b:
        return dict(target="", reason="两侧列名分别命中不同目标", manual=True)
    for candidates, reason, manual in [
        (a, "本次列与目标物理名相同", False),
        (b, "仅基准物理名相同", True),
        (choose("label", col["left"]), "本次列与中文名相同", True),
        (choose("label", col["right"]), "基准列与中文名相同", True),
    ]:
        if len(candidates) > 1:
            return dict(target="", reason="同一场景有多个同名目标", manual=True)
        if candidates:
            return dict(target=next(iter(candidates)), reason=reason, manual=manual)


def short(s, n=320):
    return s if len(s) <= n else s[:n] + "…"


def address(table, column):
    return ".".join(s for s in [table, column] if s)


def source_systems(book, scene):
    # A backup field may belong to a different vendor. The row's system only identifies its primary.
    declared = defaultdict(set)
    for _, r in book.links.get(scene, []):
        if r[2] and r[3]:
            declared[r[3].casefold()].add(r[2])
    if not hasattr(book, "lineage_catalog"):
        candidates = defaultdict(set)
        for src in book.sources.values():
            if src[0] and src[1]:
                candidates[src[1].casefold()].add(src[0])
        book.lineage_catalog = candidates
    for _, r in book.links.get(scene, []):
        key = r[8].casefold()
        if key and not declared[key]:
            declared[key].update(book.lineage_catalog.get(key, ()))
    return declared


def definition(book, scene, target):
    if scene not in book.scenes or book.invalid.get((2, (scene,))):
        return None
    line, s = book.scenes[scene]
    table = book.tables.get(s[1])
    record = book.fields.get(s[1], {}).get(target)
    if not table or not record or book.invalid.get((0, (s[1],))) or book.invalid.get((1, (target,))):
        return None
    fieldrow, t = record
    matches = [(n, v) for n, v in book.links.get(scene, []) if v[1] == target]
    if len(matches) != 1 or not t[2]:
        return None
    row, v = matches[0]
    definitions = []
    systems = source_systems(book, scene)

    def single(tab):
        values = systems.get(tab.casefold(), set())
        return next(iter(values)) if len(values) == 1 else ""

    related_system = single(v[8]) if v[8] else ""
    main = v[3]
    if v[8] and v[3].casefold() == v[8].casefold():
        # An explicit join row can project the related table directly.
        inferred = book.scene(scene).plan
        main = inferred.names[inferred.base] if inferred else ""
    left = [c.strip() for c in v[10].split(",") if c.strip()]
    right = [c.strip() for c in v[11].split(",") if c.strip()]
    refs = [(v[2], v[3], v[4]), (related_system, v[8], v[9])]
    refs.extend((single(main), main, col) for col in left)
    refs.extend((related_system, v[8], col) for col in right)
    for system, tab, col in refs:
        if not tab or not col:
            continue
        key = tuple(u.casefold() for u in (system, tab, col))
        definitions.append([key, book.sources.get(key), bool(book.invalid.get((4, key)))])
    codes = book.codes.get(v[7], {}) if v[7] else {}
    # Physical workbook row numbers are for review only, never field identities.
    parts = {
        "目标定义": [table[:3], t[:8]],
        "取数场景": s[:3],
        "过滤条件": s[3],
        "源系统与字段": v[2:5],
        "加工规则": v[5:7],
        "代码转换": [v[7], codes, bool(book.invalid.get((5, (v[7],))))],
        "关联或备选": [*v[8:12], related_system],
        "源字段定义": definitions,
    }
    item = dict(
        id=target,
        field=t[2],
        label=t[3],
        dataType=t[4],
        key=t[5] == "Y",
        required=t[6] == "Y",
        domain=short(t[7]),
        table=table[1],
        tableName=table[2],
        line=fieldrow,
        row=row,
        source=address(v[3], v[4]),
        system=v[2],
        rule=v[5],
        constant=short(v[6]),
        related=address(v[8], v[9]),
        relatedSystem=related_system,
        join=[", ".join(address(main, c) for c in left), ", ".join(address(v[8], c) for c in right)]
        if left or right
        else [],
        dictionary=v[7],
        codeCount=len(codes),
        codes=[[short(x, 80), short(y, 80)] for x, y in list(codes.items())[:10]],
        sourceName=definitions[0][1][3] if definitions and definitions[0][1] else "",
        sourceType=definitions[0][1][4] if definitions and definitions[0][1] else "",
        memo=short(v[12]),
        originalSheet=short(v[13]),
        originalRow=short(v[14]),
        fingerprint=spec.digest(parts),
    )
    if scene in book.combinations:
        from . import compose_replay

        compose_replay.signals(book, scene, target, item, parts, v)
    return item, parts


def compare(current, other):
    """Explain the dimensions that changed without conflating documentation with processing."""
    if not other:
        return ["目标缺失或取数不唯一"]
    return [k for k in dict.fromkeys([*current, *other[1]]) if other[1].get(k) != current.get(k)]


def interview(p, version, scene):
    row = p.db.execute(
        """SELECT * FROM meeting_revisions WHERE project=? AND scene=? AND version<=?
           AND state='已入版' ORDER BY version DESC LIMIT 1""",
        (p.project, scene, version),
    ).fetchone()
    if not row:
        return None, {}
    packet = meetings.unpack(row)
    a, plan = packet["analysis"], packet["plan"]
    if packet["impact"]["scene"] != scene:
        raise ValueError("访谈入版的取数场景与记录不符")
    by_id = {v["id"]: v for v in packet["impact"]["decisions"]}
    details = {}
    for item in plan["picks"]:
        code = item["id"]
        if code not in by_id:
            continue
        excerpts = []
        for n in item["refs"]:
            if type(n) is not int or not 1 <= n <= len(a["lines"]):
                raise ValueError("访谈引文无法定位，请核对原始访谈")
            excerpts.append(dict(index=n, text=short(a["lines"][n - 1], 600)))
        details[code] = dict(
            action=item["action"],
            ack=item["ack"],
            note=short(item["note"]),
            quotes=excerpts,
            risks=by_id[code]["risks"][:8],
        )
    h = {k: row[k] for k in ("id", "title", "version", "revision", "owner", "day", "actor", "digest")}
    h.update(topics={k: short(v, 480) for k, v in plan["topics"].items()}, decision=short(row["note"]))
    return h, details


def returns(p, version, scene, table, ids):
    """Look up approved questionnaire entries by stable scene and field identity, not row numbers."""
    from . import interview_form, standards

    tokens = {interview_form.digest([3, (table, scene, f)])[:24]: f for f in ids}
    out = {}
    for row in p.db.execute(
        """SELECT c.id,c.version,c.note,c.title,c.actor,c.details,i.title AS original,i.owner
           FROM interview_changes c JOIN interviews i ON i.project=c.project AND i.id=c.form
           WHERE c.project=? AND c.version<=? ORDER BY c.version DESC LIMIT 30""",
        (p.project, version),
    ):
        packet = standards.unpack(row["details"])
        for change in packet["items"]:
            code = tokens.pop(change["id"], None)
            if code:
                out[code] = dict(
                    id=row["id"],
                    version=row["version"],
                    title=row["original"],
                    owner=row["owner"],
                    note=short(row["note"]),
                    actor=row["actor"],
                    changed=[dict(name=d["field"], new=short(d["after"])) for d in change["changes"]],
                )
        if not tokens:
            break
    return out


def questions(col, record, decision, delta, pending):
    checks = []

    def add(who, how):
        checks.append(dict(team=who, step=how))

    if pending or (decision and decision["action"] == "待追问"):
        add("业务确认", "补齐未决口径，登记确认岗位并引用答复原文，再送审本字段。")
    elif not decision or not decision["quotes"]:
        add("需求分析", "确认当前取数依据，补充业务访谈原文或书面回函的可追溯位置。")
    elif decision["differences"]:
        add(
            "需求分析",
            "对照最近入版访谈后变化的 " + "、".join(decision["differences"]) + "，核对变更单、会签和生效日。",
        )
    if delta:
        add("版本管理", "核对实际运行作业的发布单与 Mapping 版本，使用相同业务键复验变更前后的结果。")
    if record.get("formula"):
        add("数据实施", "按各路试算核实金额单位、方向、分组粒度、选外处理及重复流水，逐路核查版本变化。")
    if not record["source"] and not record["rule"]:
        add("数据实施", "补齐物理来源与加工逻辑，确认有无需要新建补录台账的要素。")
    if record["join"]:
        add("数据实施", "检查关联键组合和时点，逐笔核实未命中、一对多和重复扩行。")
    if record["related"] and record["rule"] == "优先级":
        add("数据实施", "分别核实主值为空、空串、零和有值时的取数次序，保留备选来源原值。")
    if record["dictionary"]:
        add("数据治理", "对照源代码、目标代码及使用期，核对未覆盖代码、失效码和前导零。")
    if col["kind"] == "金额" or "转元" in record["rule"] or "元转" in record["rule"]:
        add("数据实施", "抽同一笔凭据，逐步核实源计量单位、加工换算、报送单位与舍入位数。")
    elif record["key"] or col["kind"] in ("业务键", "分组"):
        add("数据治理", "核实业务键组成、分组口径、机构与币种，保留原始编号并查重复记录。")
    elif record["rule"] in ("去空格", "转大写"):
        add("数据实施", "分别复验大小写、前后空白及空值，核实转换前后编码是否仍有业务区别。")
    else:
        add("测试验证", "用同键、同日的源值与临界样例重放该字段，分别核对加工输出和报文原值。")
    return checks


def parse(p, config):
    if not isinstance(config, dict):
        raise ValueError("请选择待查版本和待核字段")
    version = config.get("version")
    book = p.book(version)
    scene = required(config.get("scene"), 200, "请选择已核实的取数场景")
    if scene not in book.scenes:
        raise ValueError("该工作簿没有选定的取数场景")
    rows = config.get("links")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX:
        raise ValueError(f"请逐一选择 1 至 {MAX} 个报送字段")
    indexed = {c["id"]: c for c in p.cols}
    used = set()
    pairs = []
    selected = set()
    for item in rows:
        if not isinstance(item, dict):
            raise ValueError("请按报送列逐项选择")
        topic = checked(item.get("topic"), 50)
        fid = checked(item.get("target"), 200)
        if topic not in indexed or not fid or topic in selected or fid in used:
            raise ValueError("请按报送列与取数目标逐一对应，不能重复")
        pairs.append(dict(topic=topic, target=fid))
        used.add(fid)
        selected.add(topic)
    return version, scene, pairs


def analyze(p, config, against):
    version, scene, links = parse(p, config)
    if type(against) is not int or against < version or against > p.latest:
        raise ValueError("请核对比较所用 Mapping 版本")
    book = p.book(version)
    line, s = book.scenes[scene]
    meeting, statements = interview(p, version, scene)
    questionnaire = returns(p, version, scene, s[1], [x["target"] for x in links])
    layout = book.scene(scene)
    try:
        newer = p.book(against)
    except ValueError:
        newer = None
    decisions = p.book(meeting["version"]) if meeting else None
    _, lookup = catalog(book, s[1])
    by_topic = {c["id"]: c for c in p.cols}
    items = []
    key_count = 0
    drift = 0
    for pair in links:
        col = by_topic[pair["topic"]]
        target = pair["target"]
        planned = definition(book, scene, target)
        if planned is None:
            raise ValueError(col["left"] + " · 目标字段或取数行缺失、不唯一，请先核对 Mapping")
        mapping, core = planned
        automatic = link(col, lookup)
        physical = automatic and automatic["target"] == target and not automatic["manual"]
        suggested = automatic and automatic["target"] == target
        manner = automatic["reason"] if suggested else "人工指定对应关系"
        newer_def = definition(newer, scene, target) if newer else None
        different = compare(core, newer_def) if newer else ["新版本不是标准工作簿"]
        opening = book.interview_blocks.get(etl_design.interview_question(scene, target))
        quote = statements.get(target)
        if quote:
            quote = quote | dict(differences=compare(core, definition(decisions, scene, target)))
        todo = questions(col, mapping, quote, different, opening)
        if not physical:
            todo.insert(
                0,
                dict(
                    team="需求分析",
                    step="报文列名与目标物理名未唯一对应，按接口定义及发布记录复核列序与别名。",
                ),
            )
        changed = []
        if different and newer_def:
            for key in different:
                fields = {
                    "目标定义": ["table", "field", "label", "dataType", "domain", "key", "required"],
                    "取数场景": [],
                    "源系统与字段": ["system", "source"],
                    "过滤条件": ["filter"],
                    "加工规则": ["rule", "constant"],
                    "字段组成": ["formula"],
                    "来源约束": ["constraints"],
                    "代码转换": ["dictionary", "codeCount"],
                    "关联或备选": ["related", "relatedSystem", "join"],
                    "源字段定义": ["sourceName", "sourceType"],
                }[key]
                for field in fields:
                    v1, v2 = (
                        (core[key], newer_def[1][key])
                        if field == "filter"
                        else (mapping.get(field, ""), newer_def[0].get(field, ""))
                    )
                    if v1 != v2:
                        changed.append(dict(field=field, old=short(display(v1)), new=short(display(v2))))
            if "代码转换" in different:
                old_codes = core["代码转换"][1]
                new_codes = newer_def[1]["代码转换"][1]
                updated = sorted(
                    k for k in old_codes.keys() | new_codes.keys() if old_codes.get(k) != new_codes.get(k)
                )
                for n, k in enumerate(updated[:8], 1):
                    changed.append(
                        dict(
                            field=f"码值{n} · " + short(k, 40),
                            old=short(old_codes.get(k, "未设置")),
                            new=short(new_codes.get(k, "未设置")),
                        )
                    )
                if len(updated) > 8:
                    changed.append(dict(field="代码变化", old=f"共 {len(updated)} 处", new="仅列出前八处"))
        items.append(
            dict(
                column=col,
                mapping=mapping,
                match=manner,
                manual=not physical,
                decision=quote,
                reply=questionnaire.get(target),
                pending=bool(opening),
                differences=different,
                changed=changed,
                checks=todo,
            )
        )
        key_count += bool(
            quote
            and quote["quotes"]
            and quote["ack"]
            and quote["action"] != "待追问"
            and not quote["differences"]
            and not opening
        )
        drift += bool(different)
    answer = dict(
        config=dict(version=version, scene=scene, links=links, against=against),
        digest=book.digest,
        name=book.name,
        scene=s[2],
        sceneRow=line,
        owner=s[4],
        predicate=s[3],
        meeting=meeting,
        items=items,
        matched=key_count,
        changed=drift,
        ready=layout.info["ready"],
        reason=layout.info["reason"],
        warnings=layout.info["warnings"],
        reasonCount=layout.info["errors"],
        againstDigest=newer.digest if newer else "",
    )
    if len(spec.dump(answer).encode()) > 2_000_000:
        raise ValueError("本次反查依据过大，请减少一次引用的字段")
    return answer | dict(stamp=spec.digest([p.facts["stamp"], answer]))


def display(v):
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, list):
        return " = ".join(v)
    return str(v)


def bind(project, result, basis):
    basis = required(basis, 300, "请记录核对运行版本与字段对应关系的依据")
    if len(basis) < 5 or not basis.isprintable():
        raise ValueError("版本依据请使用至少五字的单行说明")
    return result["config"] | dict(stamp=spec.digest([project, result["stamp"], basis]), basis=basis)


def validate(db, project, facts, saved):
    if not isinstance(saved, dict):
        raise ValueError("请重新反查取数依据")
    active = Project(db, project, facts)
    result = analyze(active, saved, saved.get("against"))
    form = bind(project, result, saved.get("basis"))
    if form["stamp"] != saved.get("stamp"):
        raise ValueError("版本、口径或引用的访谈记录已变化，请重新反查")
    return result | dict(basis=form["basis"]), form


def annotate(proof, data):
    if data["changed"]:
        proof["alerts"].append(
            f"本次引用与 V{data['config']['against']} 有 {data['changed']} 个取数定义差异，请核对实际生效的作业。"
        )
    if not data["ready"]:
        proof["alerts"].append("所引版本的结构预检未通过。请核实实际作业和未决取数，不据此认定原因。")
    if data["matched"] < len(data["items"]):
        proof["alerts"].append("部分取数缺少一致的已入版访谈引文，请核对书面回函与历史变更依据。")
    extra = {}
    for item in data["items"]:
        if item["differences"]:
            extra["日期或版本差异"] = "取数定义有变动，核实批次实际引用版本与变更生效日期"
        if item["manual"] or item["mapping"]["join"]:
            extra["身份与维度映射"] = "部分列按别名指定或经关联取数，抽查同一业务身份是否正确配对"
        if item["mapping"]["rule"] or item["mapping"]["dictionary"]:
            extra["系统加工逻辑"] = "核对 Mapping 约定的转换、默认值和空值处理与实际程序是否一致"
    for name, reason in extra.items():
        entry = next((s for s in proof["suggestions"] if s["name"] == name), None)
        if entry:
            entry["reasons"].append(reason)
        else:
            proof["suggestions"].append(dict(name=name, reasons=[reason]))


def handle(service, db, project, facts, body, proof):
    from . import delta_review

    op = body["op"]
    if op == "mapApply" and "replayRef" in proof["form"]:
        raise ValueError("请先解除回放依据")
    if op == "mapDetach":
        return proof
    p = Project(db, project, facts)
    if op == "mapIndex":
        return p.menu(body)
    cfg = body.get("config")
    against = cfg.get("against", p.latest) if isinstance(cfg, dict) else p.latest
    result = analyze(p, cfg, against)
    token = spec.digest([result["stamp"], proof["digest"]])
    if op == "mapCheck":
        return result | dict(token=token)
    if body.get("confirmed") is not True or token != body.get("token"):
        raise ValueError("请重新查看取数依据、对照版本和引用范围，再确认关联")
    locked = bind(project, result, body.get("basis"))
    return delta_review.inspect(
        service, db, project, facts, proof["form"] | dict(mappingRef=locked), prior_alert=proof["high"]
    )


def latest_changes(db, project, facts, proof):
    """Show subsequent edits without rewriting the reviewed workbook pin or report digest."""
    trace = proof.get("mapTrace")
    if not trace:
        return None
    anchor = trace["config"]
    v = db.execute("SELECT max(version) FROM mapping_books WHERE project=?", (project,)).fetchone()[0]
    if v is None or v <= anchor["against"]:
        return None
    result = dict(version=v, against=anchor["against"], fields=[], warning="")
    try:
        _, raw = meta_lineage.load(db, project, v)
        current = etl_design.Workbook(raw, v, facts["run"]["date"])
    except ValueError:
        result["warning"] = "新工作簿无法按标准结构反查，请核对源文件。"
        return result
    for row in trace["items"]:
        original = row["mapping"]
        now = definition(current, anchor["scene"], original["id"])
        if now and now[0]["fingerprint"] == original["fingerprint"]:
            continue
        intended = now[0] if now else None

        def summary(r):
            if not r:
                return "缺少唯一取数定义"
            return (
                short(" · ".join(v for v in [r["system"], r["source"], r["rule"], r["dictionary"]] if v))
                or "无明确来源"
            )

        result["fields"].append(
            dict(column=row["column"]["left"], prior=summary(original), current=summary(intended))
        )
    return result

"""Compare separate statements about a target. Never apply or propagate an interview answer."""

from __future__ import annotations

from collections import Counter, defaultdict
import re

from . import (
    brief_alignment,
    brief_inventory,
    brief_names,
    brief_questions,
    local_model,
    meeting_notes,
    standard_spec,
)
from .workbench import checked

PAGE = 40
MAX_EXPORTED = 6000
MANUAL = "提到调整"
LEDGER = "提到台账"
DRIFT = "加工与原版不同"
SOURCE = "提到其他来源"
MIXED = "加工说法不同"
CLONE = "答复相同但配置不同"
NEED = "需补证"
UNCLEAR = "表述待核"
PARALLEL = "同场多份提纲"
STALE = "版本待衔接"
EMPTY = "未答复"
NONE = "未建提纲"
OTHER = "已收答复"
HINTS = {
    MANUAL: "分别核实调整前后、原始明细、原因、审批和回执。提到调整不能证明调整已发生或出于何种动机。",
    LEDGER: "核实系统是否缺数。若依赖台账，确认责任人、业务键、补录范围、复核与源端补齐后的退出安排。",
    DRIFT: "对照旧版和答复中的加工方法，请业务给出一组相同的输入与独立预期，核实变更原因和起始日。",
    SOURCE: "核实原取数字段和答复中提到的表列各自用途，区分主来源、关联字段、历史来源和排除项。",
    MIXED: "核对这些场景的记录粒度、来源、单位和生效时间。请给出同一笔业务事实在各系统中的原值和应报值。",
    CLONE: "逐场核对答复能否覆盖不同来源、加工作法和默认值，不要用一份答复替代其他场景的证据。",
    NEED: "按原答复中的待补事项补充证据，核实后在对应提纲另存答复。",
    UNCLEAR: "保留例外、否定和未决条件，明确最终结论、适用范围和反例后再确定加工方式。",
    PARALLEL: "同一场景有多份独立提纲。请分别核实适用部门、填写日期和依据，不自动选用最近一份。",
    STALE: "先在原提纲核对新版工作簿或来源字典。旧答复不参与当前加工口径比较。",
    EMPTY: "按原题向责任岗位核实取数，补齐答复、答复人、日期和依据编号。",
    NONE: "从访谈统筹安排独立提纲。未建提纲也可能已单独访谈，请先核实现场记录。",
    OTHER: "核实业务证据和独立样例后再整理为访谈。未发现上述提示不能证明口径无误。",
}
QUALIFIED = re.compile(
    r"(?<![a-zA-Z0-9_.])([a-zA-Z_][\w$]{0,63})[.]([a-zA-Z_][a-zA-Z0-9_$]{0,63})(?![a-zA-Z0-9_.$])", re.ASCII
)
KNOWN = {key for key, _ in meeting_notes.RULES}


def interpret(position, answer):
    flags = []
    text = answer["answer"]
    op, multiple = meeting_notes.operation(text)
    if "台账" in text or "台帐" in text or meeting_notes.MANUAL.search(text):
        flags.append(LEDGER)
    if meeting_notes.ADJUST.search(text):
        flags.append(MANUAL)
    if not answer["resolved"]:
        flags.append(NEED)
    if (
        multiple
        or meeting_notes.detail(text)
        or re.search("不(?:是|按|同意|能|需|再|可|得|采用)|暂缓|例外|未决定|非直取", text)
    ):
        if MANUAL not in flags and LEDGER not in flags:
            flags.append(UNCLEAR)
    # A statement about manual handling or a tentative option is never evidence
    # of an unconditional transformation. Preserve the quote for human review.
    if flags:
        op = ""
    mentions = list(dict.fromkeys(a + "." + b for a, b in QUALIFIED.findall(text)))
    _, table, field = position["source"]
    if (
        mentions
        and table
        and field
        and (table + "." + field).casefold() not in {v.casefold() for v in mentions}
    ):
        flags.append(SOURCE)
    if op and position["rule"] in KNOWN and op != position["rule"]:
        flags.append(DRIFT)
    return op, mentions, flags


def packets(db, data, items):
    indexed = defaultdict(list)
    fingerprints = []
    for row, p in items:
        sid = p["source"]["scene"]
        if sid not in data.scenes:
            continue
        scene = data.scenes[sid]
        _, change = brief_alignment.latest(db, data.project, p["source"])
        stale = change["stale"] or row["tab"] != scene["table"]
        cards = {c["fieldId"]: c for c in p["cards"] if c["kind"] == brief_questions.FIELD}
        indexed[sid].append((row, p["answers"], cards, stale))
        fingerprints.append((row["id"], row["digest"], change, stale))
    return indexed, standard_spec.digest([data.stamp, sorted(fingerprints)])


def position_rows(data, pos, items):
    sid = pos["scene"]
    scene = data.scenes[sid]
    base = dict(
        scene=sid,
        title=scene["scene"],
        table=scene["table"],
        fieldId=pos["id"],
        line=pos["line"],
        mapping=pos["mapping"],
        source=pos["source"],
        rule=pos["rule"],
        defaulted=pos["defaulted"],
    )
    present = []
    obsolete = []
    for row, answers, cards, stale in items:
        c = cards.get(pos["id"])
        record = dict(
            id=row["id"],
            revision=row["revision"],
            version=row["version"],
            digest=row["digest"],
            brief=row["brief"],
            name=row["title"],
            day=row["day"],
            meeting=row["meeting"],
            hold="已转访谈" if row["meeting"] else "核名待复核" if row["kind"] == brief_names.PENDING else "",
        )
        if stale or not c or c["field"] != pos["field"] or c["row"] != pos["line"]:
            # A reused ID in an older workbook need not mean the same field. Never
            # attach that answer to the new field or include it in a consensus.
            obsolete.append(
                base | dict(packet=record, state=STALE, key="", flags=[STALE], action="", mentions=[])
            )
            continue
        key = c["keyId"]
        value = answers.get(key)
        op, mentions, flags = interpret(pos, value) if value else ("", [], [EMPTY])
        present.append(
            base
            | dict(
                packet=record,
                key=key,
                question=c["question"],
                role=c["role"],
                sample=c["sample"],
                state=value["status"] if value else EMPTY,
                answer=value,
                flags=flags,
                action=op,
                mentions=mentions,
            )
        )
    if len(present) > 1:
        for item in present:
            item["flags"].append(PARALLEL)
    if not present and not obsolete:
        return [base | dict(state=NONE, key="", flags=[NONE], action="", mentions=[])]
    return present + obsolete


def review(data, tid, indexed):
    rows = []
    by_text = defaultdict(set)
    answered = 0
    active = 0
    for pos in data.fields[tid]:
        group = position_rows(data, pos, indexed[pos["scene"]])
        if any(r.get("answer") for r in group):
            answered += 1
        present = [r for r in group if r.get("key")]
        if present and all(r["answer"] and r["answer"]["resolved"] for r in present):
            active += 1
        for r in group:
            if r.get("answer") and r["answer"]["resolved"]:
                by_text[r["answer"]["answer"].strip()].add((tuple(pos["source"]), pos["_config"]))
        rows.extend(group)
    tags = {flag for r in rows for flag in r["flags"]}
    operations = sorted({r["action"] for r in rows if r["action"]})
    if len(operations) > 1:
        tags.add(MIXED)
    if any(len(configs) > 1 for configs in by_text.values()):
        tags.add(CLONE)
    if not tags:
        tags.add(OTHER)
    flags = [k for k in HINTS if k in tags]
    t = data.topics[tid]
    return dict(
        id=tid,
        name=t["name"],
        field=t["field"],
        count=t["count"],
        flags=flags,
        actions=operations,
        replies=answered,
        resolved=active,
        entries=len(rows),
        scenes=[p["scene"] for p in data.fields[tid]],
    ), rows


def lead(counts, model):
    options = [flag for flag in HINTS if counts[flag] and flag != OTHER]
    if not options:
        return None
    chosen = options[0]
    mode = "按现场核实优先级"
    if model and len(options) > 1:
        try:
            selected = local_model._generate(
                "从已有的访谈复查分类中选择最需要优先核实的一项。先关注调整风险、数据缺口和取数口径。",
                {"议题数": {flag: counts[flag] for flag in options}},
                {"focus": {"type": "string", "enum": options}},
                48,
            ).get("focus")
            if selected not in options:
                raise ValueError
            chosen = selected
            mode = local_model.status()["model"] + " · 仅传分类计数"
        except (ValueError, KeyError, AttributeError, TypeError):
            mode = "本机模型未给出有效分类，按现场核实优先级"
    return dict(flag=chosen, mode=mode, count=counts[chosen])


def workbook(data, indexed, token, body):
    from . import brief_inventory_sheet as sheets, mapping_excel, standards

    ids = body.get("topics")
    if (
        not isinstance(ids, list)
        or not ids
        or any(not isinstance(k, str) or k not in data.topics for k in ids)
        or len(ids) != len(set(ids))
    ):
        raise ValueError("请重新选择已有且不重复的核对议题")
    audit = [
        ["项目内部 · 访谈答复核对", "依据"],
        ["工作簿版本", data.version],
        ["工作簿摘要", data.book.digest],
        ["访谈盘点摘要", data.stamp],
        ["本轮核对摘要", token],
        ["议题数", len(ids)],
        ["范围", "当前项目标准工作簿的目标字段，逐场保留提纲与答复版本。旧版只列提纲，不引用旧答复。"],
        ["用途", "差异标记只用于安排访谈，现场确定的答复须回原题登记。底稿不回写答复或映射。"],
        ["保管", "内含业务口径、原文和人员资料，请仅在授权范围使用。"],
    ]
    header = [
        "议题",
        "物理字段",
        "业务名称",
        "场景 ID",
        "取数场景",
        "目标表",
        "字段 ID",
        "目标字段行",
        "字段映射行",
        "原来源系统",
        "原来源表",
        "原来源列",
        "原加工",
        "原有默认值",
        "提纲主题",
        "题号",
        "状态",
        "岗位",
        "答复原文",
        "答复人",
        "答复日",
        "依据编号",
        "识别的加工",
        "提及表列",
        "本题提示",
        "提纲修订",
        "引用工作簿",
        "提纲版本 ID",
        "提纲 SHA-256",
        "已转访谈 ID",
    ]
    evidence = [header]
    index = [
        [
            "议题",
            "物理字段",
            "业务名称",
            "字段位置",
            "有答复位置",
            "已答复位置",
            "核查分类",
            "优先追问",
            "现场记录",
            "负责人",
            "处理依据",
        ]
    ]
    for ix, tid in enumerate(ids, 1):
        topic, rows = review(data, tid, indexed)
        if len(evidence) + len(rows) > MAX_EXPORTED + 1:
            raise ValueError(f"本次底稿超过 {MAX_EXPORTED:,} 行，请按场景或议题分批筛选")
        link = f"R{ix:04d}"
        index.append(
            [
                link,
                topic["field"],
                topic["name"],
                topic["count"],
                topic["replies"],
                topic["resolved"],
                "、".join(topic["flags"]),
                HINTS[topic["flags"][0]],
                "",
                "",
                "",
            ]
        )
        for item in rows:
            p = item.get("packet") or {}
            ans = item.get("answer") or {}
            evidence.append(
                [
                    link,
                    topic["field"],
                    topic["name"],
                    item["scene"],
                    item["title"],
                    item["table"],
                    item["fieldId"],
                    item["line"],
                    item["mapping"] or "",
                    *item["source"],
                    item["rule"],
                    "是" if item["defaulted"] else "否",
                    p.get("name", ""),
                    item["key"],
                    item["state"],
                    item.get("role", ""),
                    *[ans.get(k, "") for k in ("answer", "author", "day", "basis")],
                    item["action"],
                    "、".join(item["mentions"]),
                    "、".join(item["flags"]),
                    *[p.get(k, "") for k in ("revision", "version", "id", "digest", "meeting")],
                ]
            )
    files = [
        sheets.sheet("核对说明", audit, [29, 84], "B2"),
        sheets.sheet("议题清单", index, [12, 24, 24, 12, 16, 16, 40, 65, 32, 16, 25], "D2"),
        sheets.sheet(
            "逐项依据",
            evidence,
            [
                12,
                24,
                24,
                18,
                24,
                22,
                14,
                14,
                14,
                21,
                25,
                25,
                25,
                14,
                30,
                12,
                16,
                18,
                60,
                18,
                18,
                32,
                22,
                36,
                40,
                14,
                15,
                36,
                70,
                36,
            ],
            "E2",
        ),
    ]
    return standards.download(
        mapping_excel.write_workbook(list(sheets.tabs(files))), f"interview-check-V{data.version}-{token[:8]}"
    )


def handle(db, project, body):
    latest = []
    data = brief_inventory.survey(db, project, packets=latest)
    if (body["op"] != "briefReplyBoard" or "stamp" in body) and checked(body.get("stamp"), 64) != data.stamp:
        raise ValueError("工作簿、提纲或访谈已有变化，请重新盘点")
    indexed, token = packets(db, data, latest)
    op = body["op"]
    if op == "briefReplyBoard":
        topics = [review(data, tid, indexed)[0] for tid in data.topics]
        ordering = {k: i for i, k in enumerate(HINTS)}
        topics.sort(key=lambda t: (ordering[t["flags"][0]], -t["replies"], -t["count"], t["name"], t["id"]))
        counts = Counter(f for t in topics for f in t["flags"])
        stats = dict(
            fields=sum(t["count"] for t in topics),
            replies=sum(t["replies"] for t in topics),
            resolved=sum(t["resolved"] for t in topics),
            topics=len(topics),
            entries=sum(t["entries"] for t in topics),
            shared=sum(t["count"] > 1 for t in topics),
        )
        return dict(
            token=token,
            version=data.version,
            stamp=data.stamp,
            topics=topics,
            stats=stats,
            counts=dict(counts),
            lead=lead(counts, body.get("model") is True),
            hints=HINTS,
            maxRows=MAX_EXPORTED,
        )
    if checked(body.get("token"), 64) != token:
        raise ValueError("工作簿、答复或来源字典已变化，请刷新后重新核实")
    if op == "briefReplySheet":
        return workbook(data, indexed, token, body)
    tid = checked(body.get("topic"), 24)
    if tid not in data.topics:
        raise ValueError("请先选择核查议题")
    topic, rows = review(data, tid, indexed)
    start = body.get("offset", 0)
    if type(start) is not int or not 0 <= start < len(rows):
        raise ValueError("答复位置无效，请重新选择")
    return dict(token=token, topic=topic, entries=rows[start : start + PAGE], total=len(rows), offset=start)

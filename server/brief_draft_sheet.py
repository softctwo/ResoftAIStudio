"""Internal handoff checklist from a verified multi-outline preview. Not an answer sheet."""

from __future__ import annotations
from . import handover, mapping_excel, standards


def download(plan, ready, ids):
    intro = [
        ["用途", "项目内核对提纲原话、字段和取数候选。不可作答复表回收，未写入 Mapping。"],
        ["使用范围", "合成练习" if plan["demo"] else "项目提纲"],
        ["工作簿", f"V{plan['version']}" if plan["version"] else "尚无已保存版本"],
        ["本页核对摘要", plan["token"]],
        ["已选场次", len(ids)],
        ["候选待核", "草稿建议且引用了本题的答复段。来源、单位和边界仍需逐项确认。"],
        ["核实其他原话", "草稿建议来自既有纪要或其他题。不可据此认定本题已答。"],
        ["待追问", "答复未给足依据、与现行配置有差别、可能答错行或有其他风险。"],
        ["疑似错位", "仅据目标含义、候选列释义及操作识别，须核对原题及业务样本。"],
        ["原话", "只收录已答复的提纲内容，保留整理后的段号。需补证的正文不入表。"],
    ]
    rollup, questions, fields, evidence = [], [], [], []
    for seq, k in enumerate(ids, 1):
        r, p, packet, d = ready[k]
        c = d["counts"]
        if b := packet["brief"].get("binding"):
            by_key = {field["key"]: field for field in d["rows"]}
            for e in d["evidence"]:
                m = by_key[e["key"]]
                selected = e.get("asset") == b["asset"] and e.get("table") == b["table"]
                evidence.append(
                    [
                        seq,
                        e["key"],
                        m["field"],
                        m["label"],
                        m["line"],
                        e["address"],
                        "拟用主表" if selected else "另表待核" if "table" in e else "未找到",
                        e.get("system", ""),
                        e.get("version", ""),
                        e.get("table", ""),
                        e.get("field", ""),
                        e.get("name", ""),
                        e.get("type", ""),
                        e.get("nullable", ""),
                        e.get("isKey", ""),
                        e.get("line", ""),
                        "、".join(e["warnings"]),
                        m["before"],
                        m["state"],
                        b["digest"] if selected else "",
                    ]
                )
        rollup.append(
            [
                seq,
                r["title"],
                r["tab"],
                p["scene"],
                r["day"],
                p["source"]["owner"],
                r["revision"],
                r["total"],
                r["resolved"],
                r["answered"] - r["resolved"],
                r["total"] - r["answered"],
                d["source"] or "未指定主来源",
                c["fields"],
                c["grounded"],
                c["other"],
                c["follow"],
                c["misplaced"],
                "、".join(d["risk"]),
                k,
                r["digest"],
                d["stamp"],
            ]
        )
        refs = {v["key"]: v for v in d["refs"]}
        for card in p["cards"]:
            key = card["keyId"]
            answer = p["answers"].get(key, {})
            ref = refs.get(key, {})
            questions.append(
                [
                    seq,
                    key,
                    card["kind"],
                    card["role"],
                    card["label"],
                    card["question"],
                    answer.get("status", "未答"),
                    answer.get("author", ""),
                    answer.get("day", ""),
                    answer.get("basis", ""),
                    ref.get("line", ""),
                    answer.get("answer", "") if ref else "",
                    ref.get("text", ""),
                ]
            )
        for f in d["rows"]:
            fields.append(
                [
                    seq,
                    f["key"],
                    f["row"],
                    f["id"],
                    f["field"],
                    f["label"],
                    f["status"],
                    f["state"],
                    "核实" if f["misplaced"] else "",
                    f["prior"],
                    f["column"],
                    f["rule"],
                    f["action"],
                    "、".join(f"P{n}" for n in f["refs"]),
                    f["text"],
                    f["note"],
                    "、".join(f["flags"]),
                ]
            )
    sheets = [
        handover._sheet("使用说明", ["项目", "说明"], intro, [26, 97]),
        handover._sheet(
            "场次清单",
            [
                "序号",
                "提纲",
                "目标表",
                "取数场景",
                "访谈日",
                "业务确认人",
                "版本",
                "题数",
                "已答",
                "需补证",
                "未答",
                "主来源",
                "字段数",
                "候选待核",
                "核实其他原话",
                "待追问",
                "疑似错位",
                "风险",
                "提纲版本标识",
                "提纲摘要",
                "整理依据",
            ],
            rollup,
            [9, 40, 26, 26, 15, 16, 10] + [11] * 4 + [28, 12, 14, 18, 11, 13, 48, 39, 72, 72],
        ),
        handover._sheet(
            "逐题答复",
            [
                "序号",
                "题号",
                "类型",
                "岗位",
                "对象",
                "原题",
                "答复状态",
                "答复人",
                "日期",
                "依据编号",
                "段号",
                "答复原文",
                "整理后原话",
            ],
            questions,
            [9, 11, 16, 17, 29, 52, 13, 16, 14, 23, 10, 56, 56],
        ),
        handover._sheet(
            "字段取数核实",
            [
                "序号",
                "题号",
                "字段行",
                "字段 ID",
                "目标字段",
                "业务名称",
                "答复状态",
                "整理结果",
                "错位提示",
                "原配置",
                "提及来源列",
                "提及加工",
                "草稿建议",
                "引用段",
                "本题整理原话",
                "待核事项",
                "风险提示",
            ],
            fields,
            [9, 10, 12, 19, 25, 27, 13, 20, 12, 36, 31, 19, 15, 19, 57, 64, 36],
        ),
    ]
    if evidence:
        sheets.append(
            handover._sheet(
                "答复对源",
                [
                    "序号",
                    "题号",
                    "目标字段",
                    "业务名称",
                    "答复段",
                    "引用地址（规范化）",
                    "拟用范围",
                    "系统",
                    "字典版本",
                    "物理表",
                    "源字段",
                    "业务含义",
                    "类型",
                    "可空",
                    "主键",
                    "字典行",
                    "待核事项",
                    "对源前",
                    "对源后",
                    "拟用字典摘要",
                ],
                evidence,
                [9, 11, 26, 28, 10, 42, 16, 24, 13, 29, 26, 32, 23, 10, 10, 12, 40, 20, 20, 70],
            )
        )
    return standards.download(
        mapping_excel.write_workbook(sheets), "RegPilot-Interview-Review-" + plan["token"][:10]
    )

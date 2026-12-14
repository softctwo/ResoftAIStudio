"""Project-private, inert-text Excel audit. Match every input row, including abstentions."""

from __future__ import annotations
from collections import Counter

from server import agent_followup as followup, agent_priority, mapping_excel
from . import benchmark as lab, expansion, worksheets

NAMES = {
    "baseline": "原版首选",
    "agent": "元数据初稿",
    "peer": "本机模型复核",
    "full_model": "整库独立模型",
    "excluded": "去掉本表独有来源",
    "physical": "去掉源中文名",
    "regular": "去掉标注子查询的表",
    **{k: f"扩库 +{v} 个合成字段" for k, v in expansion.LEVELS.items()},
}
PART = {"all": "全部有标签", "dev": "开发", "holdout": "留出", "unlabeled": "无可用对照"}
GROUP = {"single": "单场景", "multi": "多场景"}


def tab(title, head, rows, widths, freeze="B2"):
    head = head.split()
    if any(len(r) != len(head) for r in rows):
        raise ValueError(title + " 字段数不一致")
    return dict(
        name=title,
        headerRow=1,
        freeze=freeze,
        widths=widths,
        rows=[head, *[["" if s is None else str(s) for s in row] for row in rows]],
    )


def ratio(num, den):
    return f"{num / den:.1%}  ({num}/{den})" if den else "—"


def metrics(data):
    rows = []
    for part in ("holdout", "all", "dev"):
        for scene in lab.SCENES:
            for method, items in data.items():
                key = part + "_" + scene
                if key not in items:
                    continue
                s = Counter(items[key])

                def r(k, d):
                    return ratio(s[k], s[d])

                rows.append(
                    [
                        PART[part],
                        GROUP[scene],
                        NAMES[method],
                        s["tables"],
                        r("direct_hit", "direct"),
                        r("strict_hit", "strict"),
                        r("whole_hit", "whole"),
                        r("src_hit", "ref_source"),
                        r("computed_hit", "computed"),
                        r("direct_top3", "direct"),
                        r("direct_available", "direct"),
                        r("direct_hit", "direct_available"),
                        r("explicit_hit", "explicit"),
                        r("strict_hit", "penalty_den"),
                        r("strict_hit", "precision_den"),
                        r("strict_output", "strict"),
                        s["unanswered"],
                        s["wrong"],
                        f"{s['pred']} / {s['groups']}",
                        s["missing"],
                        s["extra"],
                        s["extra_fields"],
                        r("matched", "anchored"),
                        r("strict_hit", "present"),
                        s["present"],
                        s["rows"] - s["present"],
                        s["excluded"],
                        f"{s['strict_macro']:.1%}" if s["strict_macro"] is not None else "—",
                        f"{s['direct_macro']:.1%}" if s["direct_macro"] is not None else "—",
                        s["direct_tables"],
                        s["strict_tables"],
                        s["relaxed"],
                    ]
                )
    return tab(
        "分组准确率",
        "样本 场景 预测器 表数 直取来源 严格一致 整组一致 可核来源 复杂加工仅来源 直取前三 字典覆盖直取 有来源时直取 无隐含别名直取 多猜惩罚后一致 已给取法命中率 取法作答率 未作答 答错 分支预测/原数 漏分支 多分支 多分支字段 物理表配对 可证实下限 原有内容 原空白 原有内容未计严格分 严格表均值 直取表均值 有直取表数 有严格表数 原版放宽表数",
        rows,
        [16, 13, 23, 9, *([24] * 13)],
        "E2",
    )


def gains(data):
    rows = []
    for name in ("agent", "peer", "full_model", *expansion.LEVELS):
        for key, s in data.get(name, {}).items():
            part, scene = key.split("_")
            for k, label in (("direct", "直取来源"), ("strict", "严格一致"), ("source", "可核来源")):
                p = Counter(s["paired"])
                won, lost, both, neither = [p[k + "_" + m] for m in ("gained", "lost", "both", "neither")]
                total = won + lost + both + neither
                rows.append(
                    [
                        PART[part],
                        GROUP[scene],
                        label,
                        NAMES[s["paired_to"]],
                        NAMES[name],
                        ratio(lost + both, total),
                        ratio(won + both, total),
                        won,
                        lost,
                        both,
                        neither,
                        won - lost,
                        f"{(won - lost) * 100 / total:+.1f}" if total else "—",
                    ]
                )
    return tab(
        "逐项增减",
        "样本 场景 口径 对照版本 本次版本 对照命中 本次命中 纠正 退步 均命中 均未中 净增 净增百分点",
        rows,
        [16, 12, 17, 20, 20, 24, 24],
        "D2",
    )


def overview(profile, seal):
    p = profile
    rows = [
        [
            "先看什么",
            "先看“分组准确率”留出样本，再按“逐表结果”核对表间差异。开发样本参与过调优。全部有标签是复盘口径。",
        ],
        [
            "输入范围",
            f"{p['files']} 份文件，{p['sheets']} 张原始页签，{p['targets']} 张目标表，{p['definitions']} 个字段定义，{p['groups']} 个场景。",
        ],
        [
            "目标分组",
            "、".join(f"{PART[k]} {v} 表" for k, v in p["partition"].items())
            + "。同一目标的字段与场景整组保留，单场景、多场景分别按目标标识摘要固定留出约三分之一。",
        ],
        [
            "源字典",
            f"{p['mode']}。{p['systems']} 个系统，{p['tables']} 表，{p['columns']} 列。含中文名 {p['labels']} 列，有类型 {p['types']} 列，有键声明 {p['pk']} 列。",
        ],
        [
            "覆盖限制",
            f"有 {p['exclusive']} 个源字段只在一张目标表中出现。去独有试验逐表撤去本表提供的来源记录并重建字典。全量候选含参考答案中出现过的字段，准确率可能高估实际项目效果。"
            if p["exclusive"] is not None
            else "完整性以提供的字典为准。无候选的明确答案仍计入分母。",
        ],
        [
            "对象性质",
            f"其中 {p['subqueries']} 个来源对象的中文名含“子查询”。单独测算撤去这些对象的结果。未标注为子查询也不能据此证明实体表存在。",
        ],
        [
            "来源构成",
            "场景数按原 Mapping 的取数分组确定。另按整张目标表中可明确定位的来源统计单表、同系统多表及跨系统。未写完整的别名可能低估真实来源数。",
        ],
        [
            "预测边界",
            "隔离进程只收到源和目标定义，未收到原场景数量、过滤、取法、访谈、历史经验和答案。保存预测并校验指纹后才计分。",
        ],
        [
            "原版首选",
            "原版未选主表时放宽为排名最高的有效候选。使用推荐项或首候选，不代填缺失的加工规则。源端类型缺失时，原版可能只返回列名。比较选列能力请看直取来源。",
        ],
        [
            "元数据初稿",
            "先按表主题、字段覆盖和粒度提出场景，再按业务角色、时间维度、跨表关系排序。直取仅是待确认假设，不等于可执行 ETL。",
        ],
        [
            "本机模型",
            seal["model"]
            + "。同一组预测分支上按候选编号独立复核，每批最多 7 列，不参与分支生成。模型意见不回填正式 Mapping。"
            if "peer" in seal["outputs"]
            else "未运行本机复核。",
        ],
        [
            "整库独立模型",
            seal["model"]
            + "。每张目标表独立分析，全部源表和字段都在上下文中。先由模型选择主表、附表和分支，再逐分支选列。没有给模型候选清单、得分或参考场景数。"
            if "full_model" in seal["outputs"]
            else "未运行独立模型试验。",
        ],
        [
            "场景配对",
            "单场景仅用首分支。多场景按主表覆盖的原场景数、表出现次数、附表对应依次一对一配对。最后按顺序破同分。配对不看命中列，漏场景仍计错。",
        ],
        [
            "直取来源",
            "原件明确直取且物理来源可识别的字段。系统、表、列归一化后均相同才算对。前三候选命中不算首选命中。",
        ],
        ["可核来源", "含复杂加工在内，要求可解析且没有冲突的全部来源集合完全一致。这项不评判 SQL 语义。"],
        [
            "严格一致",
            "可判定行要求来源、取法类别、常量值全部一致。空白不是置空，无候选不是命中。未写清、别名冲突、复杂加工及仅写部门不计严格分，仍全部列出。",
        ],
        [
            "整组一致",
            "同一目标字段在全部场景都有可判定答案时，按完整取法多重集合核对，不接受少猜或多猜。未验证场景过滤条件、关联基数和 SQL 等价性。",
        ],
        [
            "分母",
            "已给取法命中率含多出分支上的已答项。多猜惩罚在严格分母上加多出分支的全部字段。可证实下限分母是所有有内容行。表均值对有对应分母的表等权。",
        ],
        [
            "异常处理",
            "显式表名配短前缀但无别名声明时按唯一物理表暂计，另报去掉隐含别名的直取结果。只见短别名、长限定符冲突或多表归属不明的行进入待核。",
        ],
        [
            "复核原则",
            "原 Mapping 是历史参考，未经本轮独立验收。请依据制度、实际数据和访谈复核。不得将猜测、历史调整、缺数或硬编码直接带入报送。",
        ],
        [
            "优先复核",
            "仅用初稿和元数据，按分支标记一列多用、源目标同名和疑似跨频。提示用于安排核实顺序，不推定错误，也不改变原始计分。无答案表的场景数仅沿用原有模板。",
        ],
        [
            "复核覆盖",
            "提示行按预测分支和目标字段去重。统计表限有对照目标，含多出分支。可判已答仅含已配对、原取法明确且初稿已给取法的行。不符覆盖为其中提示内不符占全部不符的比例。",
        ],
        [
            "多场景矩阵",
            "横向展开有对照的多场景表。各路可判定时，按取法、物理来源、参数的顺序归类差异。整组对照核对全部分支，多出分支见完整候选初稿。",
        ],
        [
            "口径访谈",
            "评分后按目标物理字段、中文名和原取法汇总常量及置空。合并提问，逐表逐场景核实答案。缺少字段编号或中文名时不跨表归并。",
        ],
        [
            "口径适用明细",
            "先按访谈编号筛选，再确认每条记录的取值范围、依据和例外。只收集明确置空或常量，空白、复杂加工、访谈备注均不算置空。",
        ],
        ["保密", "仅限项目内核对，含物理表名、来源记录和原始加工说明，禁止公开上传。"],
        ["输入指纹", seal["input"]],
    ]
    if expansion.LEVELS.keys() & seal["outputs"].keys():
        rows.insert(
            4,
            [
                "合成扩库",
                "在原字典上分别叠加 12 个合成业务系统的 180、900、4500 个字段。syn_ 开头的试验系统仅用作干扰。没有改变原目标和答案。对照为未扩库的元数据初稿。",
            ],
        )
        rows.insert(
            5,
            [
                "扩库变化",
                "只看原表有内容的行。逐行比较分支是否覆盖、主表和首选取法。合成误选按实际首选来源计，单纯分支编号变化不计。新增覆盖仍可能选错。多余分支另见分组准确率。",
            ],
        )
    return tab("评测口径", "项目 说明", rows, [22, 102])


def location(refs):
    return "\n".join(" / ".join(row) for row in refs)


def verdict(x):
    if not x["score"]:
        return "未计分"
    return "命中" if x["exact"] else "不符" if x["pred"].get("kind") else "未答"


def change(old, new):
    if not new["score"]:
        return "未计分"
    k = "hit" if new["ref"]["kind"] == "直取" else "exact"
    if old[k] and new[k]:
        return "均命中"
    if new[k]:
        return "纠正"
    if old[k]:
        return "退步"
    return "均未中"


def details(gold, parts, results):
    tables = []
    audit = []
    pending = []
    scenes = []
    priority = {"退步": 0, "均未中": 1, "未计分": 2, "均命中": 3, "纠正": 4}
    main = results["agent"]
    ordered = sorted(
        main,
        key=lambda k: (
            {"holdout": 0, "dev": 1, "unlabeled": 2}[parts[k]],
            main[k]["group"],
            gold[k]["title"],
            k,
        ),
    )
    for code in ordered:
        a = gold[code]
        item = main[code]
        before = results["baseline"][code]
        s = item["stats"]
        old = before["stats"]

        def stat(k, d):
            return ratio(s[k], s[d])

        prefix = [PART[parts[code]], GROUP[item["group"]], a["title"], a["table"]]
        tables.append(
            [
                *prefix,
                s["groups"],
                s["pred"],
                s["matched"],
                s["present"],
                s["strict"],
                ratio(old["direct_hit"], old["direct"]),
                stat("direct_hit", "direct"),
                stat("strict_hit", "strict"),
                stat("whole_hit", "whole"),
                stat("src_hit", "ref_source"),
                stat("direct_top3", "direct"),
                s["excluded"],
                s["direct_hit"] - old["direct_hit"],
                stat("strict_hit", "present"),
                code,
            ]
        )
        inputs = {k: v[code]["audit"] for k, v in results.items() if code in v}
        gaps = followup.coverage(a, item["audit"])
        for group in a["groups"]:
            gap = gaps[group["index"]]
            xx = [x for x in item["audit"] if x["group"] == group["index"]]
            src = lab.scoring.sources(group)
            b = xx[0]
            scenes.append(
                [
                    *prefix,
                    b["group"],
                    b["branch"] or "漏场景",
                    " / ".join(b["main"]),
                    "命中" if b["anchor"] else "无主表证据" if b["branch"] else "未预测",
                    "有" if group["filter"] else "无",
                    "\n".join(" / ".join(k) + " × " + str(v) for k, v in src.most_common()),
                    ratio(sum(r["exact"] for r in xx), sum(r["score"] for r in xx)),
                    gap["kind"],
                    gap["direct"],
                    gap["uncertain"],
                    gap["owner"],
                    gap["ask"],
                    "",
                    "",
                ]
            )
        for pos, x in enumerate(item["audit"]):
            r = x["ref"]
            f = a["fields"][x["fid"]]
            p = x["pred"]
            base = inputs["baseline"][pos]
            ai = inputs["peer"][pos] if "peer" in inputs else None
            independent = inputs["full_model"][pos] if "full_model" in inputs else None
            drop = inputs["excluded"][pos] if "excluded" in inputs else None
            mask = inputs["physical"][pos] if "physical" in inputs else None
            regular = inputs["regular"][pos] if "regular" in inputs else None
            refs = location(r["refs"])
            kind = p.get("kind", "")
            delta = change(base, x)
            fields = [*prefix, x["group"], f["field"], f["name"]]
            audit.append(
                [
                    *fields,
                    x["branch"] or "漏场景",
                    verdict(x),
                    x["error"],
                    delta,
                    refs,
                    r["kind"],
                    r["value"],
                    location(p.get("refs", [])),
                    kind or "待访谈",
                    ("命中" if x["hit"] else "未中") if x["source"] else "—",
                    location(p.get("candidates", [])[:3]),
                    p.get("why", ""),
                    "、".join(p.get("risks", [])),
                    r["status"],
                    "是" if r.get("implicitAlias") else "否",
                    location(base["pred"].get("refs", [])),
                    base["pred"].get("kind", ""),
                    location(ai["pred"].get("refs", [])) if ai else "",
                    ai["pred"].get("kind", "") if ai else "",
                    verdict(ai) if ai else "",
                    ("在字典" if drop["available"] else "缺来源") if drop and x["source"] else "",
                    verdict(drop) if drop else "",
                    verdict(mask) if mask else "",
                    r["sheet"],
                    r["line"] or "",
                    *r["rawSource"],
                    r["rule"],
                    code,
                    x["fid"],
                    verdict(regular) if regular else "",
                    ("是" if regular["available"] else "否") if regular and x["source"] else "",
                    independent["branch"] or "漏分支" if independent else "",
                    " / ".join(independent["main"]) if independent else "",
                    location(independent["pred"].get("refs", [])) if independent else "",
                    independent["pred"].get("kind", "") if independent else "",
                    verdict(independent) if independent else "",
                    independent["error"] if independent else "",
                ]
            )
            if r["present"] and (not x["exact"] or r.get("implicitAlias")):
                owner, ask = followup.next_step(x)
                pending.append(
                    [
                        priority[delta],
                        *fields,
                        x["error"] if not x["exact"] else "隐含别名",
                        delta,
                        owner,
                        ask,
                        refs,
                        location(p.get("refs", [])),
                        r["rule"],
                        r["line"] or "",
                        "",
                        "",
                    ]
                )
    pending.sort(key=lambda r: (r[0], r[1] != "留出", r[3], r[5], r[-3] or 0))
    return [
        tab(
            "逐表结果",
            "样本 场景 目标表 物理名 原场景 预测场景 配对主表 有内容 可严格判分 旧版直取 本版直取 严格一致 整组一致 可核来源 直取前三 其他待核 直取净增 可证实下限 表标识",
            tables,
            [14, 11, 29, 26, *([12] * 5), *([24] * 6)],
            "D2",
        ),
        tab(
            "场景配对",
            "样本 类型 目标表 物理名 原场景 预测分支 预测主表 主表依据 原有过滤 原来源表及引用次数 严格一致 范围判断 直取项 归属待核 建议负责人 需核实的范围 结论 依据",
            scenes,
            [14, 11, 29, 26, 10, 12, 35, 17, 10, 46, 22, 25, 12, 12, 18, 58, 32, 32],
            "D2",
        ),
        tab(
            "逐字段对照",
            "样本 类型 目标表 物理名 原场景 目标字段 中文名 预测分支 严格对照 诊断 直取比来源其余比取法 原来源 原取法 原参数 新来源 新取法 可核来源 候选前3 初判依据 风险 原状态 隐含别名 旧版来源 旧版取法 本机来源 本机取法 本机严格 去独有后覆盖 去独有严格 去中文严格 原页签 原行号 原系统 原表原文 原列原文 原逻辑原文 目标表标识 字段标识 去子查询严格 去子查询后覆盖 整库模型分支 整库模型主表 整库模型来源 整库模型取法 整库模型严格 整库模型诊断",
            audit,
            [
                13,
                12,
                28,
                20,
                9,
                20,
                24,
                10,
                11,
                20,
                18,
                38,
                16,
                14,
                38,
                16,
                14,
                38,
                28,
                38,
                18,
                13,
                36,
                15,
                36,
                16,
                16,
                15,
                15,
                15,
                25,
                12,
                18,
                32,
                32,
                55,
                22,
                22,
                17,
                32,
                38,
                17,
                17,
                28,
            ],
            "D2",
        ),
        tab(
            "专家复核",
            "样本 类型 目标表 物理名 原场景 目标字段 中文名 问题 变化 建议核实人 待确认事项 原来源 预测来源 原业务逻辑 原行号 复核结论 依据及责任人",
            [r[1:] for r in pending],
            [14, 11, 28, 20, 10, 20, 24, 20, 13, 18, 52, 36, 36, 44, 10, 36, 30],
            "D2",
        ),
    ]


def issues(measures):
    rows = []
    for key, data in measures["agent"].items():
        part, scene = key.split("_")
        for prefix, label in (("reason:", "全部有内容"), ("n:", "可严格判分")):
            for entry, n in sorted(data.items()):
                if entry.startswith(prefix):
                    k = entry[len(prefix) :]
                    total = data["present" if prefix == "reason:" else "strict"]
                    rows.append(
                        [
                            PART[part],
                            GROUP[scene],
                            label,
                            k,
                            n,
                            total,
                            ratio(n, total),
                            ratio(data.get("hit:" + k, 0), n) if prefix == "n:" else "",
                        ]
                    )
    return tab(
        "错误与取法分布",
        "样本 场景 分母 诊断或取法 数量 分母项数 占比 该取法严格一致",
        rows,
        [15, 12, 19, 28, 10, 12, 24, 24],
        "C2",
    )


def source_shapes(gold, results):
    """Scenario count and number of resolved source objects are different axes."""
    items = []
    for part in ("holdout", "all", "dev"):
        buckets = {}
        for code, item in results["agent"].items():
            if item["split"] not in lab.PARTS or (part != "all" and part != item["split"]):
                continue
            sources = {k for group in gold[code]["groups"] for k in lab.scoring.sources(group)}
            systems = {k[0] for k in sources}
            kind = (
                "未能定位来源"
                if not sources
                else "跨系统"
                if len(systems) > 1
                else "同系统多表"
                if len(sources) > 1
                else "单表"
            )
            key = (item["group"], kind)
            old, new = buckets.setdefault(key, (Counter(), Counter()))
            old.update(results["baseline"][code]["stats"])
            new.update(item["stats"])
        for (group, kind), (a, b) in sorted(buckets.items()):
            items.append(
                [
                    PART[part],
                    GROUP[group],
                    kind,
                    b["tables"],
                    b["groups"],
                    ratio(a["direct_hit"], a["direct"]),
                    ratio(b["direct_hit"], b["direct"]),
                    ratio(b["strict_hit"], b["strict"]),
                    ratio(b["whole_hit"], b["whole"]),
                    b["missing"],
                    b["extra"],
                    b["excluded"],
                ]
            )
    return tab(
        "按来源构成",
        "样本 场景 可定位来源构成 目标表数 原场景数 原版直取 初稿直取 严格一致 整组一致 漏分支 多分支 未计分",
        items,
        [14, 12, 23, 12, 12, 23, 23, 23, 23, 11, 11, 11],
        "D2",
    )


def draft(gold, split, predictions):
    rows = []
    for code, v in sorted(predictions.items(), key=lambda z: gold[z[0]]["title"]):
        a = gold[code]
        for n, b in enumerate(v["branches"] or [{}], 1):
            for fid, t in a["fields"].items():
                p = b.get("rows", {}).get(fid, {})
                rows.append(
                    [
                        a["title"],
                        a["table"],
                        PART[split[code]],
                        n if b else "无主表",
                        " / ".join(b.get("main", [])),
                        " / ".join(b.get("side", [])),
                        t["field"],
                        t["name"],
                        location(p.get("refs", [])),
                        p.get("kind") or "待访谈",
                        p.get("why", ""),
                        "、".join(p.get("risks", [])),
                        location(p.get("candidates", [])[:3]),
                    ]
                )
    return tab(
        "完整候选初稿",
        "目标表 物理名 样本 预测分支 主表 附表 目标字段 中文名 建议来源 取法假设 依据 风险 前三候选",
        rows,
        [28, 23, 15, 11, 30, 30, 22, 24, 40, 16, 30, 42, 44],
        "C2",
    )


def priorities(gold, split, results, predictions, measures):
    rows = []
    counts = []
    for part in ("holdout", "dev", "all"):
        for scene in lab.SCENES:
            s = Counter(measures["agent"].get(part + "_" + scene, {}))
            if not s["tables"]:
                continue
            counts.append(
                [
                    PART[part],
                    GROUP[scene],
                    s["priority_total"],
                    s["priority_rules"],
                    s["strict_output"],
                    s["priority_answered"],
                    s["wrong"],
                    s["priority_wrong"],
                    ratio(s["priority_answered"], s["strict_output"]),
                    ratio(s["priority_wrong"], s["wrong"]),
                    s["priority_answered"] - s["priority_wrong"],
                    s["wrong"] - s["priority_wrong"],
                ]
            )
    for code in sorted(
        predictions, key=lambda c: (split[c] == "unlabeled", split[c] != "holdout", gold[c]["title"], c)
    ):
        t = gold[code]
        paired = {(x["branch"], x["fid"]): x for x in results["agent"][code]["audit"] if x["branch"]}
        for j, branch in enumerate(predictions[code]["branches"], 1):
            for fid, p in branch["rows"].items():
                if not p.get("checks"):
                    continue
                field = t["fields"][fid]
                x = paired.get((j, fid))
                verdict = (
                    "无可用对照"
                    if split[code] == "unlabeled"
                    else (
                        "多出分支"
                        if not x
                        else "未计严格分"
                        if not x["score"]
                        else "未答"
                        if not p["kind"]
                        else "一致"
                        if x["exact"]
                        else "不符"
                    )
                )
                rows.append(
                    [
                        PART[split[code]],
                        GROUP[results["agent"][code]["group"]],
                        t["title"],
                        t["table"],
                        j,
                        field["name"],
                        field["field"],
                        "、".join(i["tag"] for i in p["checks"]),
                        location(p["refs"]),
                        p["kind"] or "待访谈",
                        agent_priority.questions(p),
                        "",
                        "",
                        "",
                        verdict,
                        x["group"] if x else "",
                        x["ref"]["sheet"] if x else "",
                        x["ref"]["line"] if x else "",
                        code,
                        fid,
                    ]
                )
    return [
        tab(
            "复核覆盖",
            "样本 场景 全部提示行 提示且有取法 可判已答 提示内可判已答 已答不符 提示内不符 已答复核占比 不符覆盖 提示内一致 未提示不符",
            counts,
            [16, 13, 15, 15, 14, 19, 13, 14, 22, 22, 15, 15],
            "C2",
        ),
        tab(
            "优先复核",
            "样本 类型 目标表 物理名 预测分支 中文名 目标字段 提示 建议来源 取法假设 待核实问题 责任人 依据 结论 与原表核对 原场景 原页签 原行号 目标表标识 字段标识",
            rows,
            [15, 12, 26, 23, 12, 24, 22, 18, 38, 14, 58, 16, 34, 26, 16, 12, 26, 12, 22, 22],
            "D2",
        ),
    ]


def render(out, results, measures):
    profile = lab.load(out, "profile")
    seal = lab.load(out, "sealed")
    gold = lab.load(out, "gold")
    split = lab.load(out, "partition")
    predictions = lab.load(out, "agent")["results"]
    # Unlabeled targets belong to the working lists, never to the metric population.
    working = results.copy()
    if set(seal["parts"]) == set(lab.PARTS):
        for mode in ("agent", "baseline"):
            guesses = predictions if mode == "agent" else lab.load(out, mode)["results"]
            unseen = lab.scoring.collect(gold, split, guesses, ("unlabeled",))
            working[mode] = {**results[mode], **unseen}
    sheets = [
        overview(profile, seal),
        metrics(measures),
        gains(measures),
        issues(measures),
        source_shapes(gold, results),
        *(tab(*v) for v in worksheets.expansion_sheets(gold, results, measures, PART, GROUP)),
        *details(gold, split, working),
        *priorities(gold, split, working, predictions, measures),
        *(tab(*item) for item in worksheets.review_sheets(gold, results["agent"], predictions, PART)),
        draft(gold, split, predictions),
    ]
    check = []
    for title, files in [
        ("输入", lab.load(out, "inputs")),
        ("预测", seal["outputs"]),
        ("代码", seal["source"]),
        ("原始文件", lab.load(out, "origins")),
    ]:
        check.extend([[title, f, h] for f, h in files.items()])
    if (out / "reexport.json").exists():
        manifest = lab.load(out, "reexport")
        if manifest["sealed"] != lab.sha(out / "sealed.json") or manifest["source"] != lab.provenance():
            raise ValueError("重制报表的程序或封存指纹不一致")
        sheets[0]["rows"].insert(
            1,
            [
                "本次生成",
                "使用原始封存预测重新核对，未再次调用 Agent 或模型。预测代码与本次制表代码见复现指纹。",
            ],
        )
        check.append(["原封存", "sealed.json", manifest["sealed"]])
        check.extend([["本次制表", k, h] for k, h in manifest["source"].items()])
    if seal.get("model"):
        check.append(["本机模型", seal["model"], seal.get("weights", "")])
    sheets.append(tab("复现指纹", "类型 文件 SHA256", check, [15, 58, 76]))
    return mapping_excel.write_workbook(sheets)

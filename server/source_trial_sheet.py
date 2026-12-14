"""Confine field-review workpapers to the project. An interview answer cannot approve a Mapping."""

from __future__ import annotations

from . import mapping_excel, standards
from .meeting_export import sheet


def questions(g, c):
    return [
        ("业务口径", f"请说明{g['label']}包含哪些组成部分，取哪个时点，是否有扣减或计息规则。"),
        ("原列含义", f"原列 {g['source']} 在{g['name']}中反映什么金额，单位和空值含义是什么？"),
        ("候选含义", f"字典列 {c['field']}（{c['name']}）能否按{g['rule']}加工，哪些情况下会失真？"),
        ("适用范围", f"哪些业务类型适用该口径，{g['where'] or '全部主表记录'} 能否完整区分？"),
        (
            "反例与复测",
            "请分别提供一笔应有差异和一笔应保持相符的独立凭证，标明来源、币种、金额单位及例外条件。",
        ),
        ("处理意见", "填写一项：采用候选、保留原列、分场景处理、仍待核实。此处仅记录访谈意见。"),
    ]


def export(facts, options, g, c, r):
    counts = r["counts"]
    batch = facts["run"]
    scope = [
        [
            "内部核实",
            "合成演练，不得对外使用" if options["demo"] else "仅限项目内授权人员。含业务键和金额，勿转发。",
        ],
        ["报送日", options["date"]],
        ["送测与调查", f"{batch['name']} · R{batch['revision']} · 共 {len(facts['items'])} 个调查项"],
        ["联调场景", g["scene"] + " · " + g["name"]],
        ["建议补访岗位", g["owner"]],
        [
            "原位置",
            f"Mapping V{options['version']} · 字段映射第 {g['line']} 行 · {g['target']}（{g['label']}）",
        ],
        ["主表", g["system"] + " / " + g["table"]],
        ["现取字段", g["source"]],
        ["备选字段", f"{c['field']} · {c['name']} · {c['type']} · 源字段目录第 {c['line']} 行"],
        [
            "不变条件",
            f"{g['rule']} · {g['where'] or '全部主表记录'} · 输出单位 {options['unit']} · 比对容差 {options['tolerance']} 元",
        ],
        ["试算依据", r["basis"]],
        [
            "全场景",
            f"产出 {counts['total']}，过滤 {r['excluded']}，金额变动 {counts['changed']}，仅原文变化 {counts['formatOnly']}",
        ],
        [
            "独立底稿",
            f"核实 {counts['verified']}，消除偏离 {counts['fixed']}，保持相符 {counts['held']}，新增偏离 {counts['regressed']}，仍有偏离 {counts['still']}",
        ],
        [
            "其他影响",
            f"场景内选外 {counts['outside']}，其中金额变动 {counts['outsideChanged']}。选中项缺证变动 {counts['unverifiedChanged']}。",
        ],
        [
            "其他调查项",
            f"另有 {len(facts['items']) - len(g['rows'])} 项未进入本场景。"
            + "、".join(f"{k} {n}" for k, n in options["skipped"].items()),
        ],
        ["核实方向", r["advice"]],
        [
            "使用边界",
            "金额按币种折至元，偏离 = 加工金额 − 独立复算。文件不同不能证明业务来源独立。不得以本次试算直接变更 Mapping、认定责任或替换报送。",
        ],
        [
            "填写方式",
            "只填写「补访答复」的答复、凭据位置、答复人。需提供可供复核的业务资料，建议从不展示试算结论的访谈开始。",
        ],
    ]
    rows = [
        [
            x["ref"],
            " / ".join(x["key"]),
            x["currency"],
            str(x["line"]),
            str(x["origin"]),
            x["raw"] or "",
            x["current"],
            x["trial"],
            x["movement"],
            x["expected"] if not x["reason"] else "",
            x["priorGap"] or "",
            x["trialGap"] or "",
            x["status"],
            x["reason"] or x["receipt"],
        ]
        for x in r["rows"]
    ]
    pins = [
        ["调查范围", facts["stamp"], batch["date"]],
        ["原送测", options["source"], options["name"]],
        ["联调证据", g["sha"], g["scene"]],
        ["工作簿", options["digest"], "V" + str(options["version"])],
        *[
            ["源材料", v["sha"], v["name"] + " · " + v["key"] + " · " + (v["source"]["sheet"] or "文本表")]
            for v in r["bindings"]
        ],
        ["依据组合", options["token"], "调查与已匹配底稿"],
        ["试算记录", r["stamp"], "只读沙箱，业务意见须另行确认"],
    ]
    tabs = [
        sheet("补访范围", ["核实项目", "原始依据与边界"], scope, [23, 100]),
        sheet(
            "补访答复",
            ["事项", "核实内容", "业务答复", "凭据位置", "答复人", "核实标识"],
            [[k, q, "", "", "", r["stamp"]] for k, q in questions(g, c)],
            [18, 65, 55, 36, 18, 20],
            "C2",
        ),
        sheet(
            "逐笔试算",
            [
                "核查编号",
                "业务键",
                "币种",
                "送测行",
                "主表行",
                "候选原值",
                "本次",
                "试算",
                "变动",
                "独立复算",
                "原偏离",
                "试算偏离",
                "状态",
                "凭据或限制",
            ],
            rows,
            [23, 36, 10, 11, 11, 19, 18, 18, 18, 18, 18, 18, 15, 54],
            "C2",
        ),
        sheet("原件索引", ["项目", "SHA-256", "位置或说明"], pins, [20, 72, 59]),
    ]
    return standards.download(mapping_excel.write_workbook(tabs), "RegPilot-Field-Review-" + r["stamp"][:12])

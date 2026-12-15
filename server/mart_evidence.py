"""Verifiable, transient receipts for the displayed branch of a query.

The query audit keeps its existing scope, counts and digest only. The client
already holds the displayed cells. Bind those cells and their provenance to
the current sandbox process and operator. No literal prompt, SQL statement,
access token or connection settings go into a receipt or workbook.
"""

from datetime import datetime, timedelta, timezone
import hmac
import json
import secrets

from . import dbx_connector as cx, mapping_excel, mart_recheck, standards
from .meeting_export import sheet

_KEY = secrets.token_bytes(32)
_ERROR = "问数结果与当前沙箱、项目或操作人不符，请重新查询"
_MAX_STEPS = 10  # root + four follow-ups + four group splits + detail
_NULL = "〈数据库 NULL〉"
_EMPTY = "〈空字符串〉"
_TZ = timezone(timedelta(hours=8))


def _tag(project, who, facts, headers, rows):
    value = cx.digest([project, who, facts, headers, rows])
    return hmac.digest(_KEY, value.encode("ascii"), "sha256").hex()


def _step(plan):
    if plan.get("paired"):
        return "逐笔解释"
    if plan.get("recheck"):
        return "换批复查"
    if plan.get("control"):
        return "分组细分" if plan["control"]["split"] else "核对明细"
    if plan.get("follow"):
        return "追问"
    return "首次查询"


def issue(db, project, who, profile, view, preview, result, key):
    actor, created = db.execute(
        "SELECT actor,created FROM mart_log WHERE id=? AND project=?", (key, project)
    ).fetchone()
    plan = preview["plan"]
    scope = preview["scope"]
    contract = cx.digest(
        [
            preview["stamp"],
            preview["schemaDigest"],
            view["id"],
            preview["binding"],
            scope["day"],
            scope["orgs"],
            {
                k: plan[k]
                for k in (
                    "operation",
                    "field",
                    "groups",
                    "filters",
                    "limit",
                    "columns",
                    "aggregate",
                )
            },
        ]
    )
    facts = dict(
        id=key,
        previous=preview.get("previous", ""),
        actor=actor,
        created=created,
        profile=profile["id"],
        stamp=preview["stamp"],
        schema=preview["schemaDigest"],
        view=view["id"],
        scope=scope,
        step=_step(plan),
        engine=preview["engine"],
        contract=contract,
        groups=plan["groups"],
        field=plan["field"],
        summary=plan["summary"],
        unit=view["unit"],
        kind=plan["operation"],
        eligible=mart_recheck.eligible(view, plan, result),
        digest=result["digest"],
        total=result["total"],
        truncated=result["truncated"],
        scanned=result["scanned"],
        filtered=result["filtered"],
        ignored=result["ignored"],
        transferred=result.get("transferred"),
        rowDigest=plan.get("control", {}).get("rowDigest", ""),
    )
    if plan.get("paired"):
        facts["contribution"] = result["contribution"]
    tag = _tag(project, who, facts, result["headers"], result["rows"])
    return dict(facts=facts, tag=tag)


def verify(db, project, who, packet):
    if not isinstance(packet, dict) or set(packet) != {"receipt", "headers", "rows"}:
        raise ValueError(_ERROR)
    receipt, head, rows = (packet[k] for k in ("receipt", "headers", "rows"))
    if not isinstance(receipt, dict) or set(receipt) != {"facts", "tag"}:
        raise ValueError(_ERROR)
    facts, tag = receipt["facts"], receipt["tag"]
    if (
        not isinstance(facts, dict)
        or not isinstance(tag, str)
        or len(tag) != 64
        or not tag.isascii()
        or not isinstance(head, list)
        or not isinstance(rows, list)
        or len(rows) > 200
        or not hmac.compare_digest(tag, _tag(project, who, facts, head, rows))
        or not db.execute(
            "SELECT 1 FROM mart_log WHERE project=? AND id=? AND proof=?",
            (project, facts["id"], facts["digest"]),
        ).fetchone()
    ):
        raise ValueError(_ERROR)
    return facts


def _text(value):
    if value is None:
        return _NULL
    if value == "":
        return _EMPTY
    if value in (_NULL, _EMPTY) or value.startswith(("\\", '"')):
        return "\\" + value
    if value != value.strip() or any(c in value for c in "\t\r\n"):
        return json.dumps(value, ensure_ascii=False)
    return value


def _differences(pair):
    values = []
    for item in pair["rows"]:
        for i, name in enumerate(pair["metrics"]):
            values.append(
                [
                    item["state"],
                    *map(_text, item["group"]),
                    name,
                    item["before"][i] if item["before"] else "未出现",
                    item["after"][i] if item["after"] else "未出现",
                    item["changes"][i] or "不计算",
                    "",
                    "",
                    "",
                ]
            )
    return sheet(
        "换批差异",
        [
            "分组状态",
            *pair["groups"],
            "核对项",
            "原批次 " + pair["original"],
            "复查批次 " + pair["batch"],
            "复查减原批次",
            "复核结论",
            "依据或工单号",
            "复核人",
        ],
        values,
        [16, *[18] * len(pair["groups"]), 28, 23, 23, 25, 30, 26, 15],
    )


def _workbook(project, profile, chain):
    facts = [p["receipt"]["facts"] for p in chain]
    first = facts[0]
    view = cx.find(profile, first["view"])
    scope = first["scope"]
    summary = [
        [
            "用途",
            "项目内部核对 · 含业务原值，请按项目权限保管。只导出当前查询路径的已显示行。",
        ],
        ["项目编号", project],
        ["数据源", profile["label"] + " / " + profile["id"]],
        ["业务视图", view["label"] + " / " + view["id"]],
        ["数据范围", "演练数据" if profile["demo"] else "项目授权视图"],
        ["报告日", scope["day"]],
        ["机构", "、".join(scope["orgs"])],
        ["原批次", scope["batch"]],
        ["金额单位", first["unit"]],
        ["核对步骤", str(len(chain))],
        [
            "阅读方法",
            "先看问数过程，再按步骤号打开结果。分组明细对应的上级行以该步记录的上级行号为准。",
        ],
        [
            "空值与文本",
            _NULL
            + " 表示数据库空值，"
            + _EMPTY
            + " 表示零长度文本。首尾空白和控制符用 JSON 引号标示。与标记冲突的文本加前导反斜杠。",
        ],
        [
            "摘要说明",
            "完整结果摘要对应本次查询的全部结果行，不含附加的金额格式问题说明。另列显示行摘要。Excel 不含查询令牌，复核时请对照沙箱审计记录。",
        ],
        [
            "取数限制",
            "各步分别取数。请核实跑批完成状态、币种与金额单位。汇总一致不能证明每笔一致。",
        ],
    ]
    tabs = []
    paired = facts[-1]["step"] == "逐笔解释"
    last = -2 if paired else -1
    if facts[last]["step"] == "换批复查":
        pair = mart_recheck.compare(chain[last - 1], chain[last])
        summary += [
            ["复查批次", pair["batch"]],
            [
                "同口径复查",
                "仅更换 ETL 批次，不作为历史报送比对。缺组不补零。金额按查询精度相减，比例差按笔数计算，单位为百分点。",
            ],
            [
                "分组结果",
                "　".join(k + " " + str(v) for k, v in pair["totals"].items()),
            ],
            [
                "复查提示",
                (
                    "存在空结果，请先核对批次和取数范围，不能判定一致。"
                    if pair["empty"]
                    else "按完整分组键核对，变化原因须由项目组复核。"
                ),
            ],
            ["复查摘要", pair["digest"]],
        ]
        tabs.append(_differences(pair))
    if paired:
        c = facts[-1]["contribution"]
        summary.extend(
            [
                ["逐笔核对", facts[-1]["summary"]],
                [
                    "核对结果",
                    f"原批次 {c['before']} 笔，复查 {c['after']} 笔。同键且未影响本指标 {c['matched']} 笔。{c['label']}合计 {c['change']}。",
                ],
                ["原批次逐笔摘要", c["fingerprints"][0]],
                ["复查批次逐笔摘要", c["fingerprints"][1]],
                [
                    "取数边界",
                    "两批组内记录各读两次并复算统计值。逐笔影响仅解释当前统计项，不能认定报错原因。组间迁移需结合其他分组排查。",
                ],
            ]
        )
        tabs.append(
            sheet(
                "影响分解",
                [
                    "变化类型",
                    "涉及业务键数",
                    "笔数影响",
                    c["label"] + "合计",
                    "复核说明",
                    "事实依据",
                    "复核人",
                ],
                [
                    [
                        r["state"],
                        str(r["rows"]),
                        str(r["count"]),
                        r["value"],
                        "",
                        "",
                        "",
                    ]
                    for r in c["effects"]
                ],
                [20, 20, 14, 26, 38, 36, 18],
            )
        )
    trace, proofs, labels = [], [], []
    for i, (p, f) in enumerate(zip(chain, facts), 1):
        name = f"{i:02d}-{f['step']}"
        rows, headers = p["rows"], p["headers"]
        parent_row = ""
        if f["rowDigest"]:
            parent_row = str(
                next(
                    j
                    for j, r in enumerate(chain[i - 2]["rows"], 2)
                    if cx.digest(r) == f["rowDigest"]
                )
            )
        trace.append(
            [
                name,
                str(i - 1) if i > 1 else "",
                parent_row,
                f["scope"]["batch"],
                f["summary"],
                f["engine"],
                str(f["scanned"]),
                str(f["filtered"]),
                str(f["transferred"]) if f["transferred"] is not None else "未单列",
                str(f["ignored"]),
                str(f["total"]),
                str(len(rows)),
                "仅展示前部" if f["truncated"] else "全部结果行",
            ]
        )
        proofs.append(
            [
                name,
                f["actor"],
                datetime.fromtimestamp(f["created"], _TZ).strftime("%Y-%m-%d %H:%M:%S"),
                f["id"],
                f["previous"],
                f["digest"],
                cx.digest(rows),
                f["contract"],
                f["schema"],
            ]
        )
        for j, h in enumerate(headers, 1):
            col = h.split(" ", 1)[0]
            labels.append([name, str(j), h, view["titles"].get(col, "")])
        tabs.append(
            sheet(
                name,
                headers,
                [list(map(_text, r)) for r in rows],
                [max(16, min(34, len(h) * 2 + 4)) for h in headers],
            )
        )
    return mapping_excel.write_workbook(
        [
            sheet("核对范围", ["项目", "内容"], summary, [21, 92]),
            sheet(
                "问数过程",
                [
                    "结果表",
                    "上级步骤",
                    "上级结果表行号",
                    "批次",
                    "实际查询口径",
                    "处理方式",
                    "读取笔数",
                    "筛后笔数",
                    "库内回传行",
                    "忽略笔数",
                    "结果总行",
                    "导出行",
                    "展示范围",
                ],
                trace,
                [20, 12, 18, 16, 63, 20, 14, 14, 16, 14, 14, 14, 18],
            ),
            *tabs,
            sheet(
                "字段说明",
                ["结果表", "列序", "结果列", "业务名称"],
                labels,
                [20, 12, 38, 35],
            ),
            sheet(
                "取数凭据",
                [
                    "结果表",
                    "操作人",
                    "取数时间（北京时间）",
                    "审计记录",
                    "上级审计记录",
                    "完整结果 SHA-256",
                    "显示行 SHA-256",
                    "口径摘要",
                    "结构摘要",
                ],
                proofs,
                [20, 18, 24, 36, 36, 55, 55, 55, 55],
            ),
        ]
    )


def export(db, project, who, chain):
    if not isinstance(chain, list) or not 1 <= len(chain) <= _MAX_STEPS:
        raise ValueError("请选择一条完整的问数路径")
    previous = ""
    profile = None
    for packet in chain:
        facts = verify(db, project, who, packet)
        if facts["previous"] != previous:
            raise ValueError("请按原有顺序提交整条问数路径")
        previous = facts["id"]
        if profile is None:
            profile = cx.resolve(project, facts["profile"])
        if facts["stamp"] != cx.digest(profile):
            raise ValueError("问数连接或授权已变化，请重新查询")
    try:
        content = _workbook(project, profile, chain)
    except ValueError as exc:
        raise ValueError(
            "无法生成问数底稿，请缩小结果范围后重试。" + str(exc)
        ) from None
    return standards.download(content, "query-evidence")

"""Plan the next investigation from validated observations, without sharing row data with a model."""

from __future__ import annotations
import json
from . import batch_queries, local_model, batch_conditions
from .reconciliation import OK, TIPS

_PRIORITY = (
    "主键缺失",
    "报文字段无效",
    "币种不符",
    "主键重复",
    "金额无效",
    "分组缺失",
    "疑似单位偏差",
    "符号相反",
    "本次缺失",
    "基准缺失",
    "维度差异",
    "金额差异",
    "属性差异",
    "规则未通过",
)
_MATCH = {
    "主键重复": ("重复", "一对多", "去重", "主键", "粒度"),
    "主键缺失": ("空键", "主键", "缺失", "拼接"),
    "疑似单位偏差": ("单位", "万元", "换算", "倍率"),
    "符号相反": ("借贷", "正负", "符号", "冲销"),
    "维度差异": ("机构", "币种", "映射", "维度"),
    "金额差异": ("金额", "汇率", "余额", "精度", "舍入"),
    "属性差异": ("字典", "码表", "枚举", "映射"),
    "金额无效": ("精度", "非空", "金额", "格式"),
    "基准缺失": ("新增", "漏报", "过滤", "范围"),
    "本次缺失": ("丢失", "漏数", "过滤", "范围"),
    "汇总不平": ("汇总", "粒度", "分组", "抵销"),
}


def analyze(service, project, path, run, use_model):
    s = json.loads(run["summary"])
    cfg = json.loads(run["config"])
    options = [
        dict(reason=k, count=s["reasons"][k], tip=TIPS[k], view="results", filter=k)
        for k in _PRIORITY
        if k in s["reasons"] and k not in OK
    ]
    if s["groupDiff"] and cfg["mode"] == "detail":
        options.append(
            dict(
                reason="汇总不平",
                count=s["groupDiff"],
                tip="复核分组金额及笔数，留意舍入差额累计或明细相抵。",
                view="rollups",
                filter="diff",
            )
        )
    if s["failures"] and "规则未通过" not in s["reasons"]:
        options.append(
            dict(
                reason="质量规则",
                count=s["failures"],
                tip="查看每条规则预期和实际值，先修复影响多行的共性问题。",
                view="checks",
                filter="",
            )
        )
    if s["changes"].get("已移除"):
        options.append(
            dict(
                reason="已移除",
                count=s["changes"]["已移除"],
                tip=TIPS["已移除"],
                view="changes",
                filter="已移除",
            )
        )
    if batch_conditions.status(cfg, s) in ("block", "explain"):
        options.insert(
            0,
            dict(
                reason="条件待核",
                count=sum(
                    not c["triggered"] or bool(c["unknown"] or c["holds"]) for c in s.get("conditions", [])
                )
                or len(batch_conditions.applicable(cfg)),
                tip="核对首次异常与本版状态，查原始码表、状态变更审批和漏行。汇总数相同也需要逐笔凭据。",
                view="checks",
                filter="",
            ),
        )
    mode = "内置分析"
    notice = ""
    if len(options) > 1 and use_model:
        try:
            candidates = [dict(类型=o["reason"], 数量=o["count"]) for o in options]
            picked = local_model._generate(
                "你负责监管数据质量排查。选择应最先复核的一类风险，优先考虑影响比对可信度的主键异常、系统性偏差及影响范围。返回给定类型。",
                {"风险候选": candidates, "核对总数": s["total"], "附加规则触发": s["failures"]},
                {"reason": {"type": "string", "enum": [o["reason"] for o in options]}},
                60,
            )["reason"]
            i = next((i for i, v in enumerate(options) if v["reason"] == picked), -1)
            if i < 0:
                raise ValueError("模型未能给出有效的优先级")
            options.insert(0, options.pop(i))
            mode = local_model.status()["model"] + " · 本地排序"
        except ValueError:
            notice = "本地模型暂不可用，已按核对风险排序。"
    elif use_model:
        notice = "当前无需在多类风险中排序。"
    with batch_queries.reader(path) as db:
        groups = (
            [
                dict(k=r["g"], group=json.loads(r["g"]), count=r["n"])
                for r in db.execute(
                    "SELECT g,count(*) n FROM results WHERE flag=1 GROUP BY g ORDER BY n DESC,g LIMIT 5"
                )
            ]
            if cfg["mode"] == "detail" and cfg["groups"]
            else []
        )
        # A zero sum is insufficient evidence that all individual transactions agree.
        offset = (
            db.execute("""SELECT count(*) FROM rollups u WHERE u.delta='0' AND EXISTS
            (SELECT 1 FROM raw a JOIN results r ON a.k=r.k WHERE a.g=u.k AND r.flag=1 AND r.delta IS NOT NULL AND r.delta!='0')""").fetchone()[
                0
            ]
            if cfg["mode"] == "detail"
            else 0
        )
    knowledge = []
    tokens = set(w for o in options for w in _MATCH.get(o["reason"], ()))
    if tokens:
        with service.db() as db:
            for row in db.execute("SELECT id,version,content FROM knowledge ORDER BY updated DESC"):
                d = json.loads(row["content"])
                if d["status"] not in ("已发布", "已验收"):
                    continue
                hits = [t for t in tokens if t in d["title"] + d["context"] + d["solution"]]
                if hits:
                    knowledge.append(
                        dict(
                            id=row["id"],
                            version=row["version"],
                            hits=sorted(hits),
                            title=d["title"],
                            solution=d["solution"],
                            kind=d["kind"],
                        )
                    )
    return dict(
        mode=mode,
        notice=notice,
        options=options,
        groups=groups,
        offset=offset,
        knowledge=sorted(knowledge, key=lambda k: -len(k["hits"]))[:4],
    )

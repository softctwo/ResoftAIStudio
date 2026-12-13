"""Compare stable identity candidates from a bounded sample; no cell or column names sent to the model."""

from __future__ import annotations
from itertools import combinations, islice
import re

from . import ledger_design as design, local_model, materials

SCOPE = re.compile(r"(?:org|inst|branch|ccy|currency|corp|client|company)(?:_|$)|机构|币种|分行|法人")
IDENTITY = re.compile(
    r"(?:^|_)(?:id|no|code|seq|number|sn|contract|account|acct|loan|ref|line)(?:_|$)|合同|编号|序号|流水|账号|凭证|标识|单号|借据|分录|行号|编码"
)


def suggest(service, project, source, doc, model):
    with materials.table(service, project, doc, source) as (h, table):
        fields = design.names(h)
        identifiers = []
        scopes = []
        for i, col in enumerate(fields):
            name = design.unique(col)
            if design.candidate(col)["kind"] in ("金额", "日期", "数据日期"):
                continue
            if SCOPE.search(name):
                scopes.append(i)
            elif IDENTITY.search(name):
                identifiers.append(i)
        keep = [*identifiers[:7], *scopes[:4]]
        if not identifiers:
            return dict(
                sample=0,
                mode="列名研判",
                items=[],
                alerts=["未找到明确的身份字段，请和业务人员核实业务唯一键。"],
            )
        records = [{i: row[i][:1025] for i in keep} for _, row in islice(table, 10001)]
    truncated = len(records) > 10000
    records = records[:10000]
    total = len(records)
    examples = []
    for size in (1, 2, 3):
        for keys in combinations(keep, size):
            if keys[0] in scopes or sum(i in identifiers for i in keys) > 2:
                continue
            if any(set(e["keys"]) < set(keys) and not e["duplicates"] and not e["empty"] for e in examples):
                continue
            seen = set()
            empty = 0
            for row in records:
                key = tuple(row[i] for i in keys)
                if all(t and t == t.strip() and len(t) <= 1024 for t in key):
                    seen.add(key)
                else:
                    empty += 1
            examples.append(
                dict(
                    keys=list(keys),
                    fields=[fields[i] for i in keys],
                    scope=sum(i in scopes for i in keys),
                    duplicates=total - empty - len(seen),
                    empty=empty,
                    distinct=len(seen),
                )
            )
    examples.sort(key=lambda e: (e["duplicates"] + e["empty"], len(e["keys"]), -e["scope"]))
    viable = [e for e in examples if not e["duplicates"] and not e["empty"]]
    mode = "身份字段与样本统计"
    alerts = [
        "按前 10,000 行研判，提交前将全量核查"
        if truncated
        else "仅代表此文件中的区分度，需业务确认跨期稳定性"
    ]
    if not viable:
        alerts.append("候选组合均存在缺失或重复，请核对业务粒度，勿用金额凑成唯一键。")
    elif total < 3:
        alerts.append("记录过少，不能据此确定业务键。")
    if model and total >= 3 and len(viable) > 1:
        opts = viable[:4]
        tags = [str(i + 1) for i in range(len(opts))]
        try:
            v = local_model._generate(
                "仅根据列数、身份字段数、机构或币种维度数选择优先复核的主键组合。优先最少的稳定业务键。只选序号。",
                {
                    "样本行数": total,
                    "候选": [
                        dict(编号=tag, 身份字段=len(e["keys"]) - e["scope"], 范围维度=e["scope"])
                        for tag, e in zip(tags, opts)
                    ],
                },
                {"first": {"type": "string", "enum": tags}},
                60,
            )["first"]
            if v not in tags:
                raise ValueError()
            entry = opts[tags.index(v)]
            examples.remove(entry)
            examples.insert(0, entry)
            mode = local_model.status()["model"] + " · 本地辅助排序"
        except (KeyError, ValueError):
            alerts.append("本地模型未返回有效选择，按样本核对结果排序。")
    return dict(sample=total, items=examples[:6], mode=mode, alerts=alerts)

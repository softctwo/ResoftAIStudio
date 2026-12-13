"""Conservative cross-column checks for answers pasted into another row."""

from __future__ import annotations

from collections import defaultdict
import re
from . import source_rank

IDENTIFIER = re.compile(
    r"(?:机构号|编号|账号|帐号|号码|识别码|标识|编码|代码|币种|行号|单号|流水号|证件号|卡号|日期|时间)$"
)
CODE = re.compile(r"(?:^|_)(?:ID|CODE|NO|CCY|DATE|TIME)$", re.I)
MONEY = re.compile(r"余额|金额|本金|利息|费用|价款|本息|额度|[款额]$")


def meaning(text):
    return source_rank.SEPARATOR.sub("", source_rank.UNIT.sub("", source_rank.label(text)))


def misplaced(analysis):
    """Return concerns, never an alternative source or an assertion of operator error."""
    targets = defaultdict(list)
    sources = defaultdict(set)
    columns = {c["field"]: c for c in analysis["columns"]}
    for c in columns.values():
        if n := meaning(c.get("name", "")):
            sources[n].add(c["field"])
    for f in analysis["fields"]:
        if n := meaning(f["name"]):
            targets[n].append(f)
    alerts = {}
    for f in analysis["fields"]:
        s = f["suggestion"]
        col = columns.get(s["origin"])
        if not col or not s.get("lines") or not s["rule"]:
            continue
        source = meaning(col["name"])
        label = meaning(f["name"])
        reasons = []
        if (
            s["rule"] == "分转元"
            and (IDENTIFIER.search(label) or CODE.search(f["field"]))
            and not MONEY.search(label)
        ):
            reasons.append("目标含义或字段名指向标识、代码或日期，答复却要求分转元")
        if source and source != label and len(targets[source]) == 1 and label and len(sources[label]) == 1:
            # Require a distinct target with exactly this meaning AND a single better-named
            # source for the present target. Similar spelling alone is insufficient.
            other = targets[source][0]
            if other["id"] != f["id"] and s["rule"] not in ("字典转换", "优先级"):
                reasons.append("源列释义对应另一目标 " + other["field"] + "，字典中另有与本题同名的来源")
        if reasons:
            alerts[f["id"]] = (
                "请核实答复是否错位。" + "。".join(reasons) + "。请对照原题、字段定义和独立样例。"
            )
    return alerts


def prior_conflict(analysis, f):
    """Matching field names are insufficient when the source is on a different system or table."""
    prior = f["prior"]
    field = f["suggestion"]["origin"]
    if not field or not all(prior[:3]):
        return ""
    origin = analysis.get("origin", {})
    if analysis.get("joins"):
        table = field.rpartition(".")[0]
        origins = [origin] + [j["origin"] for j in analysis["joins"]]
        origin = next((o for o in origins if o.get("table") == table), {})
    if origin and (prior[0] != origin["system"] or prior[1] != origin["table"]):
        return f"原取数 {prior[0]} · {prior[1]}，本次来源 {origin['system']} · {origin['table']}。请核实来源变更及生效日。"
    return ""

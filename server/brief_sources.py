"""Resolve explicit interview field addresses against the current project's dictionaries.

Only resolved field replies can nominate a table. No model, question boilerplate,
join suggestion, or similarity score can establish a physical source.
"""

from __future__ import annotations

from collections import defaultdict
import re
from . import brief_questions, meeting_notes, source_rank, standard_spec as spec

ADDRESS = re.compile(
    r"(?<![a-z0-9_.$#])(?:[a-z_][a-z0-9_]{0,127}\.){1,3}[a-z_][a-z0-9_]{0,127}(?![a-z0-9_.$#])"
)
CAUTION = re.compile(
    r"暂[按用取]|可能|疑似|比如|示例|举例|备选|候选|假设|不是|不得|不取|不用|不采|不再|不应|不确定|尚未|待[查定核确]|存疑|不适用|[?？]|若|如果|则|除非|或者|优先|否则|已停|作废|手工|台[帐账]"
)
MAX_FACTS = 1024
MAX_MATCHES = 2048
MAX_CHOICES = 40


def mentions(p):
    result = []
    for card in p["cards"]:
        if card["kind"] != brief_questions.FIELD:
            continue
        key = card["keyId"]
        answer = p["answers"].get(key)
        if not answer or not answer["resolved"]:
            continue
        raw = meeting_notes.physical_path(answer["answer"])
        addresses = list(dict.fromkeys(ADDRESS.findall(raw)))
        caution = bool(CAUTION.search(raw) or meeting_notes.detail(raw)) or len(addresses) > 1
        for address in addresses:
            result.append(dict(key=key, address=address, caution=caution))
            if len(result) > MAX_FACTS:
                return result
    return result


class Catalog:
    """Look up exact addresses using customer_fields(asset, address). Never search across projects."""

    def __init__(self, db, project):
        self.db = db
        self.project = project
        self.assets = None
        self.cache = {}

    def matches(self, facts):
        if self.assets is None:
            self.assets = self.db.execute(
                """SELECT id, system, version, digest FROM customer_versions v WHERE project=? AND
                version=(SELECT max(version) FROM customer_versions c WHERE c.project=v.project
                AND c.system_key=v.system_key) ORDER BY system, id""",
                (self.project,),
            ).fetchall()
        need = sorted({x["address"] for x in facts} - self.cache.keys())
        found = defaultdict(list)
        used = 0
        for asset in self.assets if need else []:
            for i in range(0, len(need), 300):
                batch = need[i : i + 300]
                for row in self.db.execute(
                    """SELECT address, table_name, table_label, field, datatype, name,
                        nullable, is_key, line, level FROM customer_fields
                    WHERE asset=? AND status!='移除' AND address IN ("""
                    + ",".join("?" for _ in batch)
                    + ")",
                    [asset["id"], *batch],
                ):
                    used += 1
                    if used > MAX_MATCHES:
                        return False
                    found[row["address"]].append((asset, row))
        self.cache.update({a: found[a] for a in need})
        return sum(len(self.cache[f["address"]]) for f in facts) <= MAX_MATCHES

    def inspect(self, r, p, a):
        facts = mentions(p)
        info = dict(total=len(facts), missed=0, ambiguous=0, guarded=0, options=[], notice="", selected="")
        if not facts:
            info["notice"] = "已答复的字段题未写明「物理表.字段」"
            return info, []
        if len(facts) > MAX_FACTS or not self.matches(facts):
            info["notice"] = "引用项或重名过多，请在单场访谈核实来源"
            return info, []
        by_key = {c["keyId"]: c["fieldId"] for c in p["cards"] if c["kind"] == brief_questions.FIELD}
        targets = {f["id"]: f for f in a["fields"]}
        grouped = defaultdict(list)
        assets = {}
        evidence = []
        for f in facts:
            key = f["key"]
            t = targets[by_key[key]]
            pairs = self.cache[f["address"]]
            warnings = []
            if len(pairs) > 1:
                warnings.append("跨系统同名")
                info["ambiguous"] += 1
            if f["caution"]:
                warnings.append("条件、疑问或同题多列")
                info["guarded"] += 1
            if not pairs:
                info["missed"] += 1
                evidence.append(f | dict(warnings=["未在项目当前字典中找到", *warnings]))
            for asset, col in pairs:
                table = col["table_name"]
                k = (asset["id"], table)
                assets[k] = asset
                risks = warnings.copy()
                old = t["prior"]
                if (old[0] and old[0] != asset["system"]) or (old[1] and old[1] != table):
                    risks.append("与原 Mapping 的来源不同")
                if issue := source_rank.type_check(t["type"], col["datatype"]):
                    risks.append(issue)
                if t["required"] == "Y" and col["nullable"] != "N":
                    risks.append("必填目标需核实空值")
                if col["level"] in ("高", "阻断"):
                    risks.append("字典高风险变更")
                item = f | dict(
                    asset=asset["id"],
                    table=table,
                    system=asset["system"],
                    version=asset["version"],
                    label=col["table_label"],
                    field=col["field"],
                    name=col["name"],
                    type=col["datatype"],
                    line=col["line"],
                    nullable=col["nullable"],
                    isKey=col["is_key"],
                    change=col["level"],
                    warnings=risks,
                )
                grouped[k].append(item)
                evidence.append(item)
        if not self.assets:
            info["notice"] = "本项目尚无已归档的客户字典"
        elif not grouped:
            info["notice"] = "答复中的物理名称均未匹配当前字典"
        elif len(grouped) > MAX_CHOICES:
            info["notice"] = "匹配表过多，请在单场访谈逐项核实"
            return info, []
        fingerprint = spec.digest([r["digest"], facts, evidence])
        for k, rows in grouped.items():
            asset = assets[k]
            qty = len({f["key"] for f in rows})
            cautions = sum(bool(f["warnings"]) for f in rows)
            info["options"].append(
                dict(
                    token=spec.digest([fingerprint, k, asset["digest"]]),
                    asset=k[0],
                    table=k[1],
                    system=asset["system"],
                    version=asset["version"],
                    digest=asset["digest"],
                    label=rows[0]["label"],
                    matched=len(rows),
                    questions=qty,
                    cautions=cautions,
                    first=rows[0],
                    single=len(grouped) == 1 and len(rows) == len(facts) and not cautions,
                )
            )
        info["options"].sort(key=lambda v: (-v["questions"], -v["matched"], v["system"], v["table"]))
        return info, evidence


def requested(raw, rows):
    if not isinstance(raw, dict) or any(
        key not in {r["id"] for r in rows} or not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{64}", v)
        for key, v in raw.items()
    ):
        raise ValueError("所选提纲或字典已变化，请重新核对本页")
    return raw


def choice(info, token):
    for item in info["options"]:
        if token == item["token"]:
            return item
    raise ValueError("所选来源或答复已变化，请重新核对")


def origin(item, info, before, after):
    return {
        k: item[k]
        for k in (
            "asset",
            "table",
            "system",
            "version",
            "digest",
            "matched",
            "questions",
            "cautions",
            "token",
        )
    } | dict(
        total=info["total"],
        unmatched=info["missed"],
        ambiguous=info["ambiguous"],
        tables=len(info["options"]),
        before=before["grounded"],
        after=after["grounded"],
    )


def outline(b):
    return (
        f"{b['system']} V{b['version']} · {b['table']} · 命中 {b['matched']}/{b['total']} 处，"
        f"本题候选 {b['before']} → {b['after']}。仅为起草时核对的主来源。"
    )

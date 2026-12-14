"""Build an explicitly retrospective scope proxy from table-list headings only.

A lending expert may be able to tell us that two populations share one table.
The historic workbook may provide the same structural clue. It cannot establish
that an interview took place. Never pass this output to the live approval API.
"""

from __future__ import annotations

from collections import defaultdict
import re
import unicodedata

from scripts.mapping_lab import benchmark as lab, reference
from server import agent_first_pass as first, blueprint, scenario_agent as agent
from . import experiment

TITLE = re.compile(r"^(?:\d+\s*[.、)]\s*)?(?:来源表|表清单|源表清单)\s*[:：]?\s*$")
TOKEN = re.compile(
    r"^([A-Za-z_][A-Za-z_0-9$#]*(?:\.[A-Za-z_][A-Za-z_0-9$#]*){0,2})(?:\s|$)"
)


def header(raw):
    """Only the first token of each consecutive heading line. Stop on unknown syntax."""
    lines = unicodedata.normalize("NFKC", raw).strip().splitlines()
    if not lines or not TITLE.fullmatch(lines[0].strip()):
        return []
    result = []
    for line in lines[1:34]:
        token = TOKEN.match(line.strip())
        if not token:
            break
        result.append(token[1].casefold())
    return result


def lists(sheet):
    mark = blueprint._head(sheet)
    if not mark:
        return []
    h, labels = mark
    result = []
    for j, name in enumerate(labels):
        if name.startswith("过滤条件"):
            cells = {
                r[j].strip()
                for r in sheet["rows"][h + 1 :]
                if len(r) > j and r[j].strip()
            }
            result.append(header(next(iter(cells))) if len(cells) == 1 else [])
    return result


def match(tokens, branches, directory, by_name):
    if not tokens or len(by_name.get(tokens[0], ())) != 1:
        return None
    primary = by_name[tokens[0]][0]
    keys = [by_name[k][0] for k in tokens[1:] if len(by_name.get(k, ())) == 1]
    hits = [i for i, b in enumerate(branches, 1) if list(primary) == b["main"]]
    if len(hits) > 1:
        hits = [i for i in hits if tuple(branches[i - 1]["side"]) in keys]
    if len(hits) != 1:
        return None
    return hits[0], sorted(
        {
            directory.ids[k]
            for k in keys
            if k != primary and k not in directory.catalog.archive
        }
    )


def proxy(plan, branches, groups, directory, by_name, restricted):
    """Keep unconfirmed drafts. Increase only uniquely resolved repeat counts."""
    hits = defaultdict(list)
    for group in groups:
        found = match(group, branches, directory, by_name)
        if found:
            hits[found[0]].append(found[1])
    resolved = sum(map(len, hits.values()))
    growth = max(0, min(resolved, plan["limit"]) - len(branches))
    reply = agent.starter(plan)
    reply.update(
        grain="历史回放，粒度未核实", overlap="仅复现来源表清单，不推断真实客群及去重键"
    )
    extra = []
    for route in reply["routes"]:
        i = route["base"]
        copies = (hits.get(i) or [None])[: 1 + growth]
        for j, keys in enumerate(copies):
            new = route if not j else dict(route)
            new.update(
                title=f"回放 {i}-{j + 1}",
                scope=f"第 {i} 路第 {j + 1} 组 · "
                + ("按表清单区分，过滤待核" if keys is not None else "未解，保留初稿"),
                links=[],
                rules=[],
            )
            if restricted and keys is not None:
                new.update(
                    closed=True,
                    links=[
                        dict(
                            source=k,
                            role="关联待核",
                            condition="清单列有此表，未核实关联",
                        )
                        for k in keys
                    ],
                )
            if j:
                extra.append(new)
                growth -= 1
    reply["routes"].extend(extra)
    return reply, dict(
        listed=len(groups),
        resolved=resolved,
        extra=len(extra),
        unresolved=len(groups) - resolved,
        original=len(branches),
    )


def build(root, path, restricted=False, origins=None):
    doc, plans = experiment.read_plan(root)
    raw, hashes = reference.read(path)
    if origins is not None and hashes != origins:
        raise ValueError("历史文件与登记指纹不一致")
    by_label = defaultdict(list)
    for t in doc["targets"]:
        by_label[reference.ident(t["label"])].append(t["id"])
    directory = agent.Directory(first.Catalog(doc["sources"]))
    by_name = defaultdict(list)
    for key in directory.ids:
        by_name[reference.ident(key[1])].append(key)
    baseline = lab.load(root, "agent")["results"]
    records, audit = {}, {}
    for s in raw["sheets"]:
        target = by_label.get(reference.ident(s["name"]), [])
        groups = lists(s)
        if len(target) != 1 or len(groups) < 2:
            continue
        code = target[0]
        if code in audit:
            raise ValueError("历史清单重复，无法唯一归属")
        branches = baseline[code]["branches"]
        reply, stats = proxy(
            plans[code], branches, groups, directory, by_name, restricted
        )
        audit[code] = stats
        if stats["resolved"] and branches:
            records[code] = dict(
                reply=reply,
                basis="表清单首段 · "
                + ("同时限定关联表" if restricted else "只确认分路数"),
            )
    return dict(
        kind="历史范围回放", plan=lab.sha(root / "sealed.json"), records=records
    ), audit

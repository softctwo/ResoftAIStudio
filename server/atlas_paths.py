"""Dictionary traversal is confined to explicit, reviewed joins from one physical model."""

from __future__ import annotations
from collections import defaultdict, deque
import json
import re

from . import atlas_index as ix

TOKEN = re.compile(r"(?<![a-z0-9_])[a-z][a-z0-9_]*(?:\.[a-z0-9_]+)*(?![a-z0-9_])")
JOIN = re.compile("关系|关联|联接|连接条件|join|连表", re.I)


def ids(query):
    return {s for s in TOKEN.findall(ix.norm(query)) if "_" in s or "." in s or any(ch.isdigit() for ch in s)}


def position(text, code, label):
    offsets = []
    code = ix.norm(code)
    label = ix.norm(label)
    if code and code in text:
        if code.isascii():
            match = re.search(r"(?<![a-z0-9_])" + re.escape(code) + r"(?![a-z0-9_])", text)
            if match:
                offsets.append(match.start())
        else:
            offsets.append(text.index(code))
    if len(label) > 1 and label in text:
        offsets.append(text.index(label))
    return min(offsets) if offsets else -1


def chains(db, doc, start, end):
    edges = defaultdict(list)
    for row in db.execute("SELECT * FROM atlas_relations WHERE doc=? ORDER BY seq", (doc,)):
        edges[row["src"]].append((row["dst"], row))
        edges[row["dst"]].append((row["src"], row))
    depth = {start: 0}
    queue = deque([(start, [])])
    # Report at most three equally short alternatives. Do not infer joins from spelling.
    size = 4
    found = 0
    examined = 0
    while queue and examined < 5000:
        cur, trail = queue.popleft()
        examined += 1
        if len(trail) >= size:
            continue
        dist = len(trail) + 1
        for nxt, r in edges[cur]:
            if dist > depth.get(nxt, 4):
                continue
            depth[nxt] = dist
            step = (cur, nxt, r)
            if nxt == end:
                size = dist
                yield [*trail, step]
                found += 1
                if found == 3:
                    return
            elif len(queue) < 5000 and dist < size:
                queue.append((nxt, [*trail, step]))


def follow(db, tables, coords):
    from .atlas import evidence

    routes = []
    for doc, positions in tables.items():
        ordered = sorted(positions, key=lambda pair: pair[0])
        if len(ordered) != 2:
            continue
        start = ordered[0][1]
        end = ordered[1][1]
        for path in chains(db, doc, start, end):
            steps = []
            for left, right, row in path:
                anchor = json.loads(row["anchor"])
                n, line = anchor["n"], anchor["line"]
                page = evidence(db, doc, n)
                coords[doc, n, line] = row["src"] + " → " + row["dst"]
                shape = row["shape"]
                condition = " AND ".join(
                    f"{row['src']}.{a} = {row['dst']}.{b}" for a, b in json.loads(row["pairs"])
                )
                steps.append(
                    dict(
                        left=left,
                        right=right,
                        shape=shape if left == row["src"] else ":".join(reversed(shape.split(":"))),
                        condition=condition,
                        n=n,
                        line=line,
                        sha=page["sha"],
                        sheet=anchor["sheet"],
                        source=anchor["source"],
                    )
                )
            routes.append(dict(doc=doc, steps=steps))
            if len(routes) >= 6:
                return routes
    return routes

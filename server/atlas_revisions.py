"""Report changed facts across revisions, preserving locators on both sides."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
import json


def dictionary(db, doc):
    result = {}
    for table, kind, cols in [
        ("atlas_tables", "表", ("label", "body")),
        ("atlas_fields", "字段", ("label", "datatype", "nullable", "pk", "domain", "comment", "definition")),
        ("atlas_relations", "关系", ("shape", "meaning")),
    ]:
        for row in db.execute(f"SELECT * FROM {table} WHERE doc=?", (doc,)):
            if kind == "字段":
                key = row["tbl"] + "." + row["code"]
            elif kind == "关系":
                key = (
                    row["src"]
                    + " → "
                    + row["dst"]
                    + " / "
                    + " + ".join(x + "=" + y for x, y in json.loads(row["pairs"]))
                )
            else:
                key = row["code"]
            result[(kind, key)] = dict(n=json.loads(row["anchor"])["n"], values={k: row[k] for k in cols})
    return result


def lines(db, key):
    for p in db.execute("SELECT n,text FROM atlas_pages WHERE doc=? ORDER BY n", (key,)):
        for i, line in enumerate(p["text"].splitlines(), 1):
            if line.strip():
                yield line, (p["n"], i)


def compare(db, row, other):
    if row["series"] != other["series"] or row["id"] == other["id"]:
        raise ValueError("请选择同一份资料的两个不同版本")
    older, newer = sorted((row, other), key=lambda r: r["revision"])
    left, right = older["id"], newer["id"]
    counts = Counter()
    examples = []

    def record(kind, key, a, b, old, new):
        action = "修改" if a and b else "增加" if b else "删除"
        counts[action] += 1
        if len(examples) < 200:
            examples.append(
                dict(action=action, kind=kind, key=key, before=a, after=b, old=old[:600], new=new[:600])
            )

    structure = all(json.loads(r["summary"])["fields"] for r in (older, newer))
    if structure:
        old, new = dictionary(db, left), dictionary(db, right)
        names = {
            "label": "中文名",
            "body": "表定义",
            "datatype": "类型",
            "nullable": "可空",
            "pk": "主键",
            "domain": "值域",
            "comment": "注释",
            "definition": "定义",
            "shape": "基数",
            "meaning": "说明",
        }
        for k in sorted(old.keys() | new.keys()):
            v, w = old.get(k, {}), new.get(k, {})
            a, b = v.get("values", {}), w.get("values", {})
            delta = [n for n in names if a.get(n) != b.get(n)]
            if delta or not v or not w:

                def fmt(values):
                    return " · ".join(names[q] + " " + (values.get(q) or "空") for q in delta)

                record(*k, v.get("n"), w.get("n"), fmt(a) if v else "", fmt(b) if w else "")
    else:
        prior = defaultdict(deque)
        n = 0
        for line, where in lines(db, left):
            prior[line].append(where)
            n += 1
            if n > 300000:
                raise ValueError("单份原文超过 30 万行，请分册核对")
        for line, (p, i) in lines(db, right):
            if prior.get(line):
                prior[line].popleft()
            else:
                record("原文", "索引单元内第 " + str(i) + " 行", None, p, "", line)
        for line, places in prior.items():
            for p, i in places:
                record("原文", "索引单元内第 " + str(i) + " 行", p, None, line, "")
    return dict(
        before=left,
        after=right,
        counts=dict(counts),
        items=examples,
        total=sum(counts.values()),
        structured=structure,
    )

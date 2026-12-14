"""Read the interview tabs once. No code from any workbook, SQL, or cell is executed.

Only the metadata objects returned by project() may be serialized for the predictor.
The answer key, partition, provenance and evidence labels stay with the scorer.
"""

from __future__ import annotations
import base64
from collections import defaultdict
import hashlib
from pathlib import Path
import re

from server import blueprint, mapping_excel

from server.agent_reference import ID, TABLE, answer, clean, ident, refs

PARTITION = "regpilot-schema-eval-v1"
SAFE_TYPE = re.compile(r"[a-zA-Z][a-zA-Z0-9_ ]{0,36}(?:\(\s*\d+(?:\s*,\s*\d+)?\s*\))?")


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def metadata(field, name, dtype, key="", required="", domain=""):
    return dict(
        field=ident(field),
        name=clean(name).replace("\n", " ")[:150],
        type=clean(dtype) if SAFE_TYPE.fullmatch(clean(dtype)) else "",
        key=key if key in ("Y", "N") else "",
        required=required if required in ("Y", "N", "C") else "",
        domain=clean(domain) if re.fullmatch(r"[A-Za-z][A-Za-z_0-9]{1,31}", clean(domain)) else "",
    )


def read(path):
    path = Path(path)
    if path.is_dir():
        tabs = sorted(
            f
            for f in path.iterdir()
            if f.suffix.lower() == ".csv"
            and f.is_file()
            and not f.is_symlink()
            and not f.name.startswith((".", "~"))
        )
    else:
        tabs = [path]
    if not tabs or len(tabs) > 200 or sum(t.stat().st_size for t in tabs) > 64 * 1024 * 1024:
        raise ValueError("请选择 1 至 200 份 CSV 页签或一个 Mapping 工作簿")
    hashes = {}

    def encode(f):
        data = f.read_bytes()
        hashes[f.name] = hashlib.sha256(data).hexdigest()
        return base64.b64encode(data).decode()

    if path.is_file() and path.suffix.casefold() == ".xlsx":
        raw = mapping_excel.read_workbook(path.name, encode(path))
    else:
        raw = mapping_excel.read_csv_sheets([dict(name=t.name, encoded=encode(t)) for t in tabs])
    return raw, hashes


def raw_labels(sheet, group, number):
    h, names = blueprint._head(sheet)
    row = sheet["rows"][number - 1]
    starts = [i for i, name in enumerate(names) if name.startswith("过滤条件")] or [0]
    end = starts[group + 1] if group + 1 < len(starts) else len(names)
    values = {
        re.sub(r"\.\d+$", "", names[i]): v.strip()
        for i, v in enumerate(row)
        if i < len(names) and starts[group] <= i < end
    }
    return [values.get(k, "") for k in ("表中文名称", "字段中文名称", "源类型")]


def table_label(v, raw_table):
    values = clean(v).splitlines()
    if len(values) != 1:
        return ""
    s = values[0].strip()
    m = TABLE.fullmatch(clean(raw_table))
    if m and m[2]:
        s = re.sub(r"\s+" + re.escape(m[2]) + r"$", "", s, flags=re.I)
    return re.sub(r"\s+[a-zA-Z]$", "", s)[:140]


def column_label(v):
    v = re.sub(rf"^(?:{ID}\.)+", "", clean(v))
    return (
        v.partition("--")[0].strip()[:140]
        if "\n" not in v and not re.search(r"\b(?:SELECT|CASE|WHEN|WHERE)\b", v, re.I)
        else ""
    )


def prepare(raw):
    original = {s["name"]: s for s in raw["sheets"]}
    standard = set(blueprint.LAYOUT) - {"填写说明"} <= original.keys()
    book = blueprint.convert(
        dict(
            raw,
            warnings=list(raw.get("warnings", [])),
            sheets=[dict(s, rows=[list(row) for row in s["rows"]]) for s in raw["sheets"]],
        )
    )
    sheets = {s["name"]: s["rows"][1:] for s in book["sheets"]}
    if "目标表目录" not in sheets:
        raise ValueError("未识别可核对的接口页签")
    catalog = defaultdict(list)
    answers = {}
    targets = {}
    tmap = {}
    fields = {}
    slots = defaultdict(int)
    for t in sheets["目标表目录"]:
        tid, physical, title = t[:3]
        code = digest(ident(physical) + "\t" + ident(title))[:18]
        if code in targets or tid in tmap:
            raise ValueError("目标表标识重复，请分别核对")
        tmap[tid] = code
        targets[code] = dict(id=code, table=ident(physical), label=clean(title), fields=[])
        answers[code] = dict(table=physical, title=title, groups=[], fields={})
    for index, v in enumerate(sheets["目标字段"], 2):
        r = v + [""] * 10
        key = tmap[r[0]]
        meta = metadata(*r[2:8])
        mk = (key, meta["field"], meta["name"])
        slots[mk] += 1
        fid = digest("\t".join([*mk, str(slots[mk])]))[:18]
        if r[1] in fields:
            raise ValueError("目标字段 ID 重复")
        fields[r[1]] = (key, fid)
        targets[key]["fields"].append(dict(id=fid, **meta))
        answers[key]["fields"][fid] = dict(field=r[2], name=r[3])
    scenarios = {}
    for r in sheets["取数场景"]:
        key = tmap[r[1]]
        if r[0] in scenarios:
            raise ValueError("取数场景 ID 重复")
        j = len(answers[key]["groups"])
        scenarios[r[0]] = (key, j)
        answers[key]["groups"].append(dict(index=j + 1, rows={}, filter=bool(len(r) > 3 and r[3].strip())))
    if standard:
        for r0 in sheets["源字段目录"]:
            r = r0 + [""] * 10
            pairs, err = refs(*r[:3])
            if len(pairs) == 1 and not err:
                catalog[pairs[0]].append(("", table_label(r[5], r[1]), column_label(r[3]), r[4]))
    for number, row in enumerate(sheets["字段映射"], 2):
        r = row + [""] * 15
        key, j = scenarios[r[0]]
        owner, fid = fields[r[1]]
        group = answers[key]["groups"][j]["rows"]
        if owner != key or fid in group:
            raise ValueError("映射项重复或与目标表不符")
        line = number if standard else int(r[14])
        row = answer(r, line, "字段映射" if standard else r[13])
        group[fid] = row
        pairs, issue = row["refs"], row["sourceNote"]
        if not standard and pairs and not issue:
            lab, meaning, dt = raw_labels(original[r[13]], j, line)
            labels = clean(lab).splitlines()
            cols = re.split(r"[\n,，、]", clean(meaning))
            table_ids = list(dict.fromkeys(x[1] for x in pairs))
            for k, pair in enumerate(pairs):
                label = labels[table_ids.index(pair[1])] if len(labels) == len(table_ids) else ""
                cn = cols[k] if len(cols) == len(pairs) else ""
                catalog[pair].append((key, table_label(label, r[3]), column_label(cn), dt))
    for code, t in targets.items():
        t["fields"].sort(key=lambda x: x["id"])
        for g in answers[code]["groups"]:
            for fid in answers[code]["fields"]:
                if fid not in g["rows"]:
                    g["rows"][fid] = answer([], 0, "")
    return dict(targets=targets, catalog=catalog, answers=answers, original=len(original), standard=standard)


def labeled(a):
    return any(r["refs"] or r["status"] == "明确" for s in a["groups"] for r in s["rows"].values())


def split(corpus):
    """Deterministic table-level split. All fields/scenes of a target stay together."""
    buckets = defaultdict(list)
    parts = {}
    for code, a in corpus["answers"].items():
        if not labeled(a):
            parts[code] = "unlabeled"
            continue
        buckets[len(a["groups"]) > 1].append(code)
    for rows in buckets.values():
        ordered = sorted(rows, key=lambda x: digest(PARTITION + x))
        n = (len(rows) + 1) // 3 if len(rows) > 1 else 0
        for j, k in enumerate(ordered):
            parts[k] = "holdout" if j < n else "dev"
    return parts


def consensus(values):
    by = {ident(s): s for s in sorted(set(values)) if s}
    return next(iter(by.values())) if len(by) == 1 else ""


def sources(catalog, exclude=""):
    columns = []
    labels = defaultdict(set)
    for (system, table, field), entries in sorted(catalog.items()):
        visible = [d for d in entries if not exclude or d[0] != exclude]
        if not visible:
            continue
        labels[(system, table)].update(item[1] for item in visible if item[1])
        col = metadata(field, consensus(d[2] for d in visible), consensus(d[3] for d in visible))
        columns.append(dict(system=system, table=table, **col))
    for c in columns:
        c["label"] = consensus(labels[c["system"], c["table"]])
    return columns


def project(corpus):
    # Deliberately no filenames, row ordinals, target-to-source joins, frequencies,
    # scene count, grouping conditions, expressions, aliases, notes, ODS or priors.
    return dict(sources=sources(corpus["catalog"]), targets=[v for k, v in sorted(corpus["targets"].items())])


def independent(path):
    """Read a standalone UTF-8 source dictionary. Never fall back to an answer-derived column."""
    import csv

    path = Path(path)
    if not path.is_file() or path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("独立字典须为不超过 64 MB 的 UTF-8 CSV")
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        mandatory = {"源系统", "源表", "源字段"}
        extra = {"中文名", "数据类型", "表中文名", "主键", "是否可空", "值域"}
        headers = reader.fieldnames or []
        if (
            not mandatory.issubset(headers)
            or set(headers) - mandatory - extra
            or len(headers) != len(set(headers))
        ):
            raise ValueError(
                "字典列须为源系统、源表、源字段，可选中文名、数据类型、表中文名、主键、是否可空、值域"
            )
        records = {}
        titles = {}
        for i, row in enumerate(reader, 2):
            if i > 100001 or None in row or any(v is None for v in row.values()):
                raise ValueError(f"字典第 {i} 行超限或列数不一致")
            raw = [ident(row[s]) for s in ("源系统", "源表", "源字段")]
            pairs, note = refs(*raw)
            if note or len(pairs) != 1 or list(pairs[0]) != raw or pairs[0] in records:
                raise ValueError(f"字典第 {i} 行有别名、重复或缺失的系统/物理表/列")
            key = pairs[0]
            name = table_label(row.get("表中文名", ""), key[1])
            if name and titles.setdefault(key[:2], name) != name:
                raise ValueError(f"字典第 {i} 行表中文名冲突")
            pk = clean(row.get("主键", "")).upper()
            nullable = clean(row.get("是否可空", "")).upper()
            if pk not in ("", "Y", "N") or nullable not in ("", "Y", "N"):
                raise ValueError(f"字典第 {i} 行的主键、是否可空须用 Y、N 或留空")
            col = metadata(
                key[2],
                column_label(row.get("中文名", "")),
                row.get("数据类型", ""),
                pk,
                {"Y": "N", "N": "Y"}.get(nullable, ""),
                row.get("值域", ""),
            )
            records[key] = dict(system=key[0], table=key[1], **col)
    if not records:
        raise ValueError("独立字典没有字段")
    return [dict(records[key], label=titles.get(key[:2], "")) for key in sorted(records)]

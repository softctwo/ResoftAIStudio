"""Offline, table-held-out experiments. The predictor never takes a reference path."""

from __future__ import annotations

from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sys

from server import agent_scoring as scoring
from . import expansion, predict, reference


ROOT = Path(__file__).resolve().parents[2]
PARTS = ("dev", "holdout")
SCENES = ("single", "multi")


def digest(obj):
    return hashlib.sha256(predict.encode(obj)).hexdigest()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def provenance():
    files = [
        *sorted(Path(__file__).parent.glob("*.py")),
        Path(__file__).with_name("review.html"),
        *(
            ROOT / "server" / (name + ".py")
            for name in (
                "agent_reference",
                "agent_scoring",
                "agent_first_pass",
                "agent_source_scope",
                "agent_priority",
                "agent_followup",
                "agent_blind",
                "agent_dimensions",
                "agent_peer",
                "agent_discover",
                "agent_fields",
                "source_rank",
                "local_model",
                "blueprint",
                "mapping_agent",
            )
        ),
    ]
    return {str(p.resolve().relative_to(ROOT)): sha(p) for p in files}


def private_dir(out):
    out = Path(out).resolve()
    if out.is_relative_to(ROOT) and not out.is_relative_to(ROOT / ".data"):
        raise ValueError("仓库内仅可输出到忽略的 .data 子目录")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    return out


def prepare(path, out, dictionary=None):
    out = private_dir(out)
    raw, origins = reference.read(path)
    corpus = reference.prepare(raw)
    gold = corpus["answers"]
    partition = reference.split(corpus)
    doc = reference.project(corpus)
    mode = "标准源字段目录" if corpus["standard"] else "从参考表来源定义反建"
    if dictionary:
        doc["sources"] = reference.independent(dictionary)
        origins["独立字典"] = sha(Path(dictionary))
        mode = "独立字典"
    if not doc["sources"]:
        raise ValueError("无可辨识的来源定义，请指定独立字典")
    if len(doc["sources"]) > 100_000:
        raise ValueError("请将独立字典缩至 10 万个字段以内")
    if not any(p in PARTS for p in partition.values()):
        raise ValueError("未识别到有可对照记录的目标表")
    if not dictionary and not corpus["standard"]:
        records = [[list(key), sorted(items)] for key, items in sorted(corpus["catalog"].items())]
        predict.write(out / "provenance.json", records)
    profile = dict(
        sheets=corpus["original"],
        files=len(origins) - int(bool(dictionary)),
        mode=mode,
        systems=len({c["system"] for c in doc["sources"]}),
        tables=len({(c["system"], c["table"]) for c in doc["sources"]}),
        columns=len(doc["sources"]),
        subqueries=len({(s["system"], s["table"]) for s in doc["sources"] if "子查询" in s["label"]}),
        exclusive=sum(len({d[0] for d in v}) == 1 for v in corpus["catalog"].values())
        if mode.startswith("从")
        else None,
        types=sum(bool(c["type"]) for c in doc["sources"]),
        labels=sum(bool(c["name"]) for c in doc["sources"]),
        pk=sum(bool(c["key"]) for c in doc["sources"]),
        targets=len(gold),
        definitions=sum(len(t["fields"]) for t in doc["targets"]),
        targetPhysical=sum(bool(t["table"]) for t in doc["targets"]),
        groups=sum(len(a["groups"]) for a in gold.values()),
        partition=dict(Counter(partition.values())),
    )
    for name, contents in (
        ("metadata", doc),
        ("gold", gold),
        ("partition", partition),
        ("origins", origins),
        ("profile", profile),
    ):
        predict.write(out / (name + ".json"), contents)
    locked = {p.name: sha(p) for p in sorted(out.glob("*.json"))}
    predict.write(out / "inputs.json", locked)
    return profile


def load(out, key):
    return json.loads((out / (key + ".json")).read_bytes())


def verify(out):
    for name, h in load(out, "inputs").items():
        if Path(name).name != name or sha(out / name) != h:
            raise ValueError("输入指纹不符，须从原始文件重新准备")


def scope(doc, partition, parts):
    return dict(sources=doc["sources"], targets=[t for t in doc["targets"] if partition[t["id"]] in parts])


def columns(doc):
    return {tuple(c[k] for k in ("system", "table", "field")) for c in doc["sources"]}


def validate(doc, packet):
    if packet["input"] != digest(doc) or set(packet["results"]) != {t["id"] for t in doc["targets"]}:
        raise ValueError("预测输入指纹或目标表清单不匹配")
    known = columns(doc)
    tables = {r[:2] for r in known}
    for t in doc["targets"]:
        result = packet["results"][t["id"]]
        for b in result["branches"]:
            if tuple(b["main"]) not in tables or (b.get("side") and tuple(b["side"]) not in tables):
                raise ValueError("预测引用了字典以外的表")
            if {f["id"] for f in t["fields"]} != set(b["rows"]):
                raise ValueError("预测字段集合不完整")
            for p in b["rows"].values():
                if any(tuple(r) not in known for r in p["refs"] + p.get("candidates", [])):
                    raise ValueError("预测引用了字典以外的列")
    return packet["results"]


def blind(out, *, parts=PARTS, stress=True, peer=False, full_model=False, expand_sources=False):
    """Run all experiments to completion before opening answers for scoring."""
    verify(out)
    doc = load(out, "metadata")
    split = load(out, "partition")
    labeled = scope(doc, split, parts)
    main = doc if set(parts) == set(PARTS) else labeled
    if not labeled["targets"]:
        raise ValueError("该分组没有可测目标表")
    source = provenance()
    manifest = dict(
        input=sha(out / "inputs.json"),
        source=source,
        parts=list(parts),
        model="",
        python=sys.version.split()[0],
        outputs={},
        modes={},
    )

    def seal(name, data):
        predict.write(out / (name + ".json"), data)
        manifest["outputs"][name] = digest(data)
        manifest["modes"][name] = data["mode"]

    for mode in ("baseline", "agent"):
        packet = predict.run(main, mode)
        validate(main, packet)
        seal(mode, packet)
    if stress:
        masked = dict(
            targets=labeled["targets"], sources=[dict(s, label="", name="") for s in labeled["sources"]]
        )
        extra = predict.run(masked)
        validate(masked, extra)
        seal("physical", extra)
        if any("子查询" in c["label"] for c in labeled["sources"]):
            regular = dict(
                targets=labeled["targets"],
                sources=[s for s in labeled["sources"] if "子查询" not in s["label"]],
            )
            filtered = predict.run(regular)
            validate(regular, filtered)
            seal("regular", filtered)
    if stress and (out / "provenance.json").exists():
        docs = without_own(out, labeled)
        packets = {}
        for code, d in docs:
            r = predict.run(d)
            validate(d, r)
            packets[code] = r
        seal("excluded", dict(mode="agent", packets=packets))
    if expand_sources:
        for name in expansion.LEVELS:
            expanded = expansion.expand(labeled, name)
            packet = predict.run(expanded)
            validate(expanded, packet)
            seal(name, packet)
    if peer or full_model:
        from server import local_model

        port, model = local_model._model()
        tag = next(v for v in local_model._request(port, "/api/tags")["models"] if v["name"] == model)
        manifest.update(model=model, weights=tag.get("digest", ""))
        for name, enabled in (("peer", peer), ("full_model", full_model)):
            if enabled:
                packet = predict.run(labeled, name)
                validate(labeled, packet)
                seal(name, packet)
    if source != provenance():
        raise ValueError("试验期间代码发生变化，请重新运行")
    predict.write(out / "sealed.json", manifest)
    return manifest


def without_own(out, labeled):
    catalog = {tuple(key): values for key, values in load(out, "provenance")}
    for t in labeled["targets"]:
        yield t["id"], dict(sources=reference.sources(catalog, exclude=t["id"]), targets=[t])


def score(out):
    verify(out)
    sealed = load(out, "sealed")
    if sealed["input"] != sha(out / "inputs.json") or any(
        sha(out / (k + ".json")) != h for k, h in sealed["outputs"].items()
    ):
        raise ValueError("预测或输入已被替换，拒绝计分")
    split = load(out, "partition")
    doc = load(out, "metadata")
    parts = sealed["parts"]
    labeled = scope(doc, split, parts)
    full = doc if set(parts) == set(PARTS) else labeled
    gold = load(out, "gold")
    results = {}
    for key in sealed["outputs"]:
        data = load(out, key)
        if data["mode"] != sealed["modes"][key]:
            raise ValueError("试验模式不一致")
        if key == "excluded":
            pred = {}
            available = {}
            for code, one in without_own(out, labeled):
                pred.update(validate(one, data["packets"][code]))
                available[code] = columns(one)
        else:
            inputs = full
            if key == "physical":
                inputs = dict(
                    targets=labeled["targets"],
                    sources=[dict(s, label="", name="") for s in labeled["sources"]],
                )
            elif key == "regular":
                inputs = dict(
                    targets=labeled["targets"],
                    sources=[s for s in labeled["sources"] if "子查询" not in s["label"]],
                )
            elif key in expansion.LEVELS:
                inputs = expansion.expand(labeled, key)
            elif key in ("peer", "full_model"):
                inputs = labeled
            pred = validate(inputs, data)
            available = columns(inputs)
        results[key] = scoring.collect(gold, split, pred, parts, available)
    for name in expansion.LEVELS.keys() & results.keys():
        expansion.assess(results["agent"], results[name])
    return results


def paired(a, b, scene, part=None):
    counts = Counter()
    for code, left in a.items():
        if left["group"] != scene or (part and left["split"] != part):
            continue
        for x, y in zip(left["audit"], b[code]["audit"], strict=True):
            if (x["fid"], x["group"]) != (y["fid"], y["group"]):
                raise ValueError("逐项对照错位")
            for metric, eligible, flag in (
                ("strict", x["score"], "exact"),
                ("direct", x["score"] and x["ref"]["kind"] == "直取", "hit"),
                ("source", x["source"], "hit"),
            ):
                if eligible:
                    case = (
                        "both"
                        if x[flag] and y[flag]
                        else "lost"
                        if x[flag]
                        else "gained"
                        if y[flag]
                        else "neither"
                    )
                    counts[metric + "_" + case] += 1
    return counts


def totals(results):
    metrics = {}
    for name, tables in results.items():
        groups = {}
        for part in ("all", *PARTS):
            for scene in SCENES:
                counts = scoring.summary(tables, scene, None if part == "all" else part)
                if not counts["tables"]:
                    continue
                subset = [
                    x["stats"]
                    for x in tables.values()
                    if x["group"] == scene and (part == "all" or x["split"] == part)
                ]
                obj = dict(counts)
                for denominator, numerator in (
                    ("direct", "direct_hit"),
                    ("strict", "strict_hit"),
                    ("ref_source", "src_hit"),
                ):
                    rates = [s[numerator] / s[denominator] for s in subset if s[denominator]]
                    obj[denominator + "_tables"] = len(rates)
                    obj[denominator + "_macro"] = round(sum(rates) / len(rates), 6) if rates else None
                if name != "baseline":
                    other = "agent" if name in ("peer", "full_model", *expansion.LEVELS) else "baseline"
                    obj["paired_to"] = other
                    obj["paired"] = dict(
                        paired(results[other], tables, scene, None if part == "all" else part)
                    )
                groups[part + "_" + scene] = obj
        metrics[name] = groups
    return metrics


def report(out):
    from . import visual, workbook

    out = Path(out)
    results = score(out)
    measures = totals(results)
    page = visual.render(out, results, measures)
    data = workbook.render(out, results, measures)
    predict.write(out / "metrics.json", measures)
    for name, blob in (("Mapping-逐字段盲测.xlsx", data), ("Mapping-盲测分析.html", page)):
        with (out / name).open("xb") as f:
            if hasattr(os, "fchmod"):
                os.fchmod(f.fileno(), 0o600)
            f.write(blob)
    return measures

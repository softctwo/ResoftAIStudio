"""Lock the interview protocol, generate blind drafts, then score the paired fields."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
import json
import os

from scripts.mapping_lab import benchmark as lab, predict
from server import agent_scoring as scoring, scenario_agent as agent, scenario_compare
from . import worker

WORKER = Path(worker.__file__)
SOURCES = [
    *sorted(Path(__file__).parent.glob("*.py")),
    *sorted(Path(agent.__file__).parent.glob("scenario_*.py")),
]
KINDS = ("历史范围回放", "合成演练", "专家确认")


def fingerprint():
    files = [*SOURCES, *(lab.ROOT / p for p in lab.provenance())]
    return {str(p.relative_to(lab.ROOT)): lab.sha(p) for p in files}


def lock(out, names, **attrs):
    files = {k: lab.sha(out / (k + ".json")) for k in names}
    predict.write(out / "sealed.json", dict(files=files, **attrs))


def verify(out, names):
    seal = lab.load(out, "sealed")
    if seal["files"].keys() != set(names) or any(
        lab.sha(out / (k + ".json")) != seal["files"][k] for k in names
    ):
        raise ValueError("封存文件已发生变化")
    return seal


def plan(metadata, out, baseline=None):
    """This step accepts no answer key or historical workbook."""
    doc = json.loads(Path(metadata).read_bytes())
    worker.validate(doc)
    root = lab.private_dir(out)
    code = fingerprint()
    initial = predict.run(doc)
    lab.validate(doc, initial)
    if baseline and lab.sha(Path(baseline)) != lab.digest(initial):
        raise ValueError("重新预测未能逐字节复现指定初稿")
    questions = predict.run(doc, "questions", WORKER)
    for name, obj in (("metadata", doc), ("agent", initial), ("questions", questions)):
        predict.write(root / (name + ".json"), obj)
    if code != fingerprint():
        raise ValueError("提问期间算法已变化")
    lock(root, ("metadata", "agent", "questions"), code=code)
    return len(questions["results"])


def read_plan(root):
    snap = verify(root, ("metadata", "agent", "questions"))
    if snap["code"] != fingerprint():
        raise ValueError("生成代码已变化，请重新封存初稿与问题")
    doc = lab.load(root, "metadata")
    questions = lab.load(root, "questions")
    if questions["input"] != lab.digest(doc) or questions["mode"] != "questions":
        raise ValueError("问题清单不匹配")
    return doc, questions["results"]


def submit(root, evidence, out):
    """Simulation records cannot substitute for named attestations."""
    doc, plans = read_plan(root)
    agent.shape(evidence, "plan kind records")
    kind, records = evidence["kind"], evidence["records"]
    if kind not in KINDS or evidence["plan"] != lab.sha(root / "sealed.json"):
        raise ValueError("请核对答复类别及问题指纹")
    if (
        not isinstance(records, dict)
        or not records
        or not records.keys() <= plans.keys()
    ):
        raise ValueError("须有本轮可定位的访谈答复")
    replies = {}
    for key, record in records.items():
        expert = kind == "专家确认"
        agent.shape(record, "reply basis expert confirmed" if expert else "reply basis")
        agent.text(record["basis"], "依据", 600)
        if expert:
            agent.text(record["expert"], "业务专家", 40)
            if record["confirmed"] is not True:
                raise ValueError("须有专家确认后才能重新生成")
        if kind == "历史范围回放":
            if any(route["rules"] for route in record["reply"]["routes"]):
                raise ValueError("范围回放不接受字段口径")
        replies[key] = record["reply"]
    workspace = lab.private_dir(out)
    predict.write(workspace / "evidence.json", evidence)
    payload = dict(**doc, replies=replies)
    result = predict.run(payload, "interview", WORKER)
    lab.validate(payload, result)
    predict.write(workspace / "revised.json", result)
    snap = verify(root, ("metadata", "agent", "questions"))
    if snap["code"] != fingerprint() or evidence["plan"] != lab.sha(
        root / "sealed.json"
    ):
        raise ValueError("复拟期间初稿或代码发生变化")
    lock(workspace, ("evidence", "revised"), parent=evidence["plan"], kind=kind)
    return len(records)


def read_pair(root, out):
    doc, _ = read_plan(root)
    snap = verify(out, ("evidence", "revised"))
    evidence = lab.load(out, "evidence")
    if (
        snap["parent"] != lab.sha(root / "sealed.json")
        or evidence["plan"] != snap["parent"]
        or evidence["kind"] != snap["kind"]
    ):
        raise ValueError("复拟依据与本轮访谈不一致")
    before = lab.validate(doc, lab.load(root, "agent"))
    replies = {k: r["reply"] for k, r in evidence["records"].items()}
    after = lab.validate(dict(**doc, replies=replies), lab.load(out, "revised"))
    return doc, before, after, evidence


def assess(root, out, reference):
    # The first access to the sealed reference documents in this experiment.
    doc, before, after, evidence = read_pair(root, out)
    lab.verify(reference)
    if lab.digest(doc) != lab.sha(reference / "metadata.json"):
        raise ValueError("评分库与封存的源目标定义不一致")
    labels = lab.load(reference, "gold")
    split = lab.load(reference, "partition")
    if labels.keys() != before.keys() or split.keys() != before.keys():
        raise ValueError("评分库与目标表清单不匹配")
    scored = [
        scoring.collect(labels, split, results, lab.PARTS, lab.columns(doc))
        for results in (before, after)
    ]
    return doc, labels, split, before, after, evidence, *scored


def metrics(evidence, left, right):
    results = {}
    for scene in lab.SCENES:
        for part in (*lab.PARTS, None):
            ids = [
                k
                for k, v in left.items()
                if v["group"] == scene and (not part or v["split"] == part)
            ]
            new_wrong = corrected = supplied = 0
            modes = Counter()
            relations = Counter()
            for k in ids:
                relations.update(
                    scenario_compare.distinct(left[k]["audit"], right[k]["audit"])
                )
                for a, b in zip(left[k]["audit"], right[k]["audit"], strict=True):
                    if not a["score"]:
                        continue
                    old_error = bool(a["pred"].get("kind")) and not a["exact"]
                    new_error = bool(b["pred"].get("kind")) and not b["exact"]
                    new_wrong += new_error and not old_error
                    corrected += old_error and b["exact"]
                    supplied += bool(b["pred"].get("decision"))
                    if a["exact"] != b["exact"]:
                        modes[("+" if b["exact"] else "-") + a["ref"]["kind"]] += 1
            results[f"{scene}/{part or 'all'}"] = dict(
                before=scoring.summary(left, scene, part),
                after=scoring.summary(right, scene, part),
                paired=lab.paired(left, right, scene, part),
                answered=len(set(ids) & evidence["records"].keys()),
                newWrong=new_wrong,
                corrected=corrected,
                fieldDecisions=supplied,
                reasons=modes,
                relations=relations,
            )
    return results


def score(root, out, reference):
    from . import report

    args = assess(root, out, reference)
    result = metrics(*args[-3:])
    report.export(out, result, *args)
    predict.write(out / "metrics.json", result)
    return result


def save(path, data):
    with path.open("xb") as handle:
        if hasattr(os, "fchmod"):
            os.fchmod(handle.fileno(), 0o600)
        handle.write(data)

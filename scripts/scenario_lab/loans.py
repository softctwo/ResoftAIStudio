"""Independent synthetic business decisions for the original six loan exercises."""

from __future__ import annotations

from pathlib import Path

from scripts import loan_scope
from scripts.mapping_lab import benchmark as lab
from server import scenario_agent as agent, agent_first_pass as first
from . import experiment

# No target or source columns, row ids, reference group indices, metrics, or filters.
# Cover scope decisions that a product owner can make without seeing field mappings.
POLICIES = [
    {"合成信贷": ["本期仅公司贷款"]},
    {"合成网贷": ["本期仅网络渠道"]},
    {"合成信贷": ["公司"], "合成小微": ["小微"], "合成网贷": ["网络"]},
    {"合成信贷": ["公司和已迁入的全部网络贷款"], "合成小微": ["小微"]},
    {"合成信贷": ["公司"], "合成小微": ["自营小微", "联合小微"], "合成网贷": ["网络"]},
    {"合成小微": ["本期试点只含小微"]},
]


def reply(root, policy):
    doc, plans = experiment.read_plan(root)
    directory = agent.Directory(first.Catalog(doc["sources"]))
    key, plan = next(iter(plans.items()))
    body = agent.starter(plan)
    rows, body["routes"] = body["routes"], []
    body.update(
        grain="每笔借据按报告日一条",
        overlap="同号按业务归属防重，迁出系统不再提供该批明细",
    )
    for r in rows:
        system = directory.lookup(r["source"])[0]
        if system not in policy:
            body["omitted"].append(dict(base=r["base"], reason="本期不在范围或已迁出"))
        for title in policy.get(system, []):
            body["routes"].append(
                dict(r, title=title, scope=title + "在报送日有余额的借据")
            )
    return dict(
        plan=lab.sha(root / "sealed.json"),
        kind="合成演练",
        records={key: dict(reply=body, basis="预置的合成业务范围，非真人答复")},
    )


def run(out):
    out = lab.private_dir(Path(out))
    dictionary = out / "独立源字典.csv"
    loan_scope.save(dictionary, loan_scope.dictionary())
    rows = []
    summary = [
        "# 合成贷款范围访谈",
        "",
        "仅作流程验证。预设业务负责人给出本期覆盖范围。第 03 到 06 题输入、问题包与初稿相同，政策不同。没有指定字段取法。",
        "",
        "|演练|初稿路数|确认后|参照|直取命中|严格一致|整组一致|",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    same = set()
    for i, ((code, title, width, groups), policy) in enumerate(
        zip(loan_scope.CASES, POLICIES, strict=True), 1
    ):
        case = lab.private_dir(out / code)
        page = case / (title + ".csv")
        loan_scope.save(page, loan_scope.reference(width, groups))
        ref = case / "reference"
        lab.prepare(page, ref, dictionary)
        root = case / "plan"
        experiment.plan(ref / "metadata.json", root)
        dest = case / "revised"
        experiment.submit(root, reply(root, policy), dest)
        if i >= 3:
            same.add(
                tuple(
                    lab.sha(root / (key + ".json"))
                    for key in ("metadata", "agent", "questions")
                )
            )
        result = experiment.score(root, dest, ref)
        entry = next(v for k, v in result.items() if k.endswith("/all") and v["before"])
        a, b = entry["before"], entry["after"]
        parts = [
            f"{a[k + '_hit']} → {b[k + '_hit']} / {b[k]}"
            for k in ("direct", "strict", "whole")
        ]
        summary.append(
            f"|[{code}]({code}/revised/Mapping-访谈前后逐字段.xlsx)|{a['pred']}|{b['pred']}|{b['groups']}|"
            + "|".join(parts)
            + "|"
        )
        rows.append(entry)
    if len(same) != 1:
        raise ValueError("相同定义必须产生相同的初稿与问题")
    experiment.save(out / "合成演练.md", ("\n".join(summary) + "\n").encode())
    return rows

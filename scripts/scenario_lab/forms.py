"""Issue blank, numbered workbooks and collect only explicit business attestations."""

import base64
from pathlib import Path
from server import (
    agent_first_pass,
    scenario_agent as agent,
    scenario_sheet,
    mapping_excel,
    standard_spec,
)
from server.meeting_export import sheet
from scripts.mapping_lab import benchmark as lab
from . import experiment


def cases(root):
    doc, plans = experiment.read_plan(root)
    directory = agent.Directory(agent_first_pass.Catalog(doc["sources"]))
    initial = lab.load(root, "agent")["results"]
    parent = lab.sha(root / "sealed.json")
    for i, t in enumerate(doc["targets"], 1):
        key = t["id"]
        stamp = standard_spec.digest([parent, key])
        yield f"I{i:03d}", t, plans[key], directory, initial[key], stamp


def forms(root, out):
    dest = lab.private_dir(out)
    rows, items = [], []
    for n, t, p, d, initial, stamp in cases(root):
        trial = agent.Interview(d, t, initial)
        data = scenario_sheet.form(trial, p, stamp)
        experiment.save(dest / (n + ".xlsx"), mapping_excel.write_workbook(data))
        rows.append(
            [
                n,
                t["label"],
                t["table"],
                str(len(t["fields"])),
                str(len(p["routes"])),
                str(len(p["questions"])),
                p["grain"],
                stamp,
            ]
        )
        for q in p["questions"]:
            items.append(
                [
                    n,
                    t["label"],
                    q["id"],
                    str(q["base"] or "全表"),
                    q["topic"],
                    q["owner"],
                    q["evidence"],
                    q["ask"],
                ]
            )
    index = [
        sheet(
            "访谈目录",
            "文件编号 目标名称 物理表 字段数 初稿分路 问题数 粒度线索 问题指纹".split(),
            rows,
            [12, 32, 28, 12, 13, 12, 42, 38],
            "C2",
        )
    ]
    for i in range(0, len(items), 20000):
        index.append(
            sheet(
                f"问题清单{i // 20000 + 1}",
                "文件编号 目标名称 题号 初稿分路 主题 访谈对象 元数据线索 追问".split(),
                items[i : i + 20000],
                [12, 31, 12, 12, 19, 22, 45, 67],
                "D2",
            )
        )
    experiment.save(dest / "00-访谈目录.xlsx", mapping_excel.write_workbook(index))
    return len(rows)


def responses(root, folder):
    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError("请指定仅含已确认答复表的目录")
    paths = {p.name: p for p in folder.iterdir() if not p.name.startswith((".", "~"))}
    if len(paths) > 200 or any(
        p.is_symlink() or not p.is_file() or p.stat().st_size > 16 * 1024 * 1024
        for p in paths.values()
    ):
        raise ValueError("答复文件须为 200 份以内且每份最多 16 MB 的工作簿")
    records = {}
    for n, t, plan, d, initial, stamp in cases(root):
        file = paths.pop(n + ".xlsx", None)
        if not file:
            continue
        intake = agent.Interview(d, t, initial)
        item = scenario_sheet.parse(
            intake, plan, stamp, base64.b64encode(file.read_bytes()).decode()
        )
        if not item["confirmed"] or not item["expert"] or not item["basis"]:
            raise ValueError(f"{n} 需要业务专家、依据和明确的确认意见")
        records[t["id"]] = item
    if paths:
        raise ValueError("目录含非本轮编号文件，请只放入已签认的 I 编号答复")
    return dict(plan=lab.sha(root / "sealed.json"), kind="专家确认", records=records)

"""Deliver an offline Python/SQLite project and project-private evidence exports."""

from __future__ import annotations
import csv
import hashlib
import io
import json
import tempfile
import zipfile
from pathlib import Path
from . import etl_actions, mapping_excel, materials, etl_runtime
from .handover import Download
from .extracts import evidence, _sql

HELP = """# RegPilot 离线联调工程

本包含映射规则、代码字典、源表契约和诊断，按内部项目资料管理。没有写入客户源数据。
仅为完整且通过结构检查的场景生成程序。每个场景单独执行，目标表相同时也不会自动合并。
运行环境为 Python 3.10 或更新版本及标准库，无须连接产品数据库、网络或模型。

1. 查阅 review.xlsx 的场景就绪度、整改分工与原始编译诊断，选择就绪场景，序号对应 scenes/ 下的目录。报送日与工作簿版本固化在 manifest.json。
2. 按该目录 contract.json 准备 source_1.csv（主表）、source_2.csv 等输入，第一行为物理字段名。UTF-8，英文逗号，空单元格表示 NULL。保留前导零。
3. 在工程根目录运行下面的命令，替换场景序号与目录。输出目录必须尚未创建。

    python3 run.py --scene 001 --source-dir ./input --out ./check-001

4. 返回码 0 表示核验通过，原始输出 output.csv 供程序按文本读取，金额和编号不得使用电子表格自动推断。
   返回码 2 表示检测到数据问题，只输出 issues.csv 供人工排查。返回码 1 表示执行失败，忽略该次中间文件。
   每次完成均保留 proof.sqlite3（records 与 issues）及 receipt.json，包括输入和结果摘要。
5. schema.sql、transform.sql 仅供审阅和方言迁移。完整运行与异常拦截使用 run.py。普通场景在主表筛选，组合场景各来源先独立筛选再汇总。均为精确文本匹配，支持 AND、IN、NOT IN、等于、不等于和空值判断。
6. 离线执行不会同步至工作台，也不会修改源文件。请按项目的数据保护要求保管和清理所有材料。
"""


def pretty(data):
    return json.dumps(data, indent=2, ensure_ascii=False).encode()


def package(book):
    directory = Path(__file__).parent
    output = tempfile.SpooledTemporaryFile(max_size=8 * materials.MIB)
    hashes = {}
    review = [
        [
            "序号",
            "场景ID",
            "目标表",
            "场景名",
            "负责人",
            "映射通过",
            "目标字段",
            "联调状态",
            "错误",
            "提示",
            "首个阻断原因",
        ]
    ]
    problems = [["场景ID", "工作表", "原行", "等级", "核验结果", "处理建议"]]
    corrections = [
        [
            "场景ID",
            "目标表",
            "场景负责人",
            "建议分工",
            "优先级",
            "事项",
            "工作表",
            "涉及行号",
            "关联映射行",
            "原始诊断数",
            "建议",
            "确认人",
            "结论",
        ]
    ]
    index = []
    try:
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as z:

            def add(name, data):
                if isinstance(data, str):
                    data = data.encode()
                z.writestr(name, data)
                hashes[name] = hashlib.sha256(data).hexdigest()

            add("README.md", HELP)
            for name in ("LICENSE", "NOTICE"):
                add(name, (directory.parent / name).read_bytes())
            add("run.py", (directory / "etl_offline.py").read_bytes())
            add("engine/__init__.py", b"")
            for name in [
                "etl_runtime.py",
                "mapping_rules.py",
                "mapping_engine.py",
                "volume_limits.py",
                "compose_contract.py",
                "compose_sql.py",
                "compose_stage.py",
            ]:
                add("engine/" + name, (directory / name).read_bytes())

            def problem(scene, r):
                problems.append(
                    [
                        scene,
                        r["sheet"],
                        str(r["rowNo"]),
                        "阻断" if r["severity"] == "error" else "提示",
                        r["message"],
                        r["suggestion"],
                    ]
                )

            for issue in book.issues:
                problem("全簿", issue)
            for n, key in enumerate(book.scenes, 1):
                d = book.scene(key)
                item = d.info
                code = f"{n:03}"
                index.append(dict(code=code, id=key, target=item["target"], ready=item["ready"]))
                review.append(
                    [
                        code,
                        key,
                        item["target"],
                        item["name"],
                        item["owner"],
                        str(item["eligible"]),
                        str(item["total"]),
                        "可联调" if item["ready"] else "需完善",
                        str(item["errors"]),
                        str(item["warnings"]),
                        item["reason"],
                    ]
                )
                for action in d.actions:
                    corrections.append(
                        [
                            key,
                            (d.info["target"] or d.info["label"])[:160],
                            d.info["owner"][:100],
                            action["role"],
                            "阻断" if action["severity"] == "error" else "提示",
                            action["message"],
                            action["sheet"],
                            etl_actions.ranges(action["rows"]),
                            str(action["affected"]),
                            str(action["count"]),
                            action["suggestion"],
                            "",
                            "",
                        ]
                    )
                for issue in d.issues:
                    problem(key, issue)
                if not item["ready"]:
                    continue
                prefix = "scenes/" + code + "/"
                sql = []
                for spec in d.sources:
                    cols = ",\n  ".join('"' + k + '" TEXT' for k in spec["fields"])
                    if d.composition:
                        cols = '"__rp_line" INTEGER PRIMARY KEY,\n  ' + cols
                    sql.append(f'''CREATE TABLE "{spec["table"]}" (\n  {cols}\n);''')
                add(prefix + "schema.sql", "\n\n".join(sql) + "\n")
                add(prefix + "transform.sql", _sql(d))
                add(
                    prefix + "contract.json",
                    pretty(
                        dict(
                            target=item["target"],
                            where=d.where,
                            **(
                                {
                                    "terms": [
                                        {k: v for k, v in t.items() if k != "evidence"}
                                        | dict(file="source_" + str(t["lane"] + 1) + ".csv")
                                        for t in d.composition["terms"]
                                    ]
                                }
                                if d.composition
                                else {}
                            ),
                            inputs=[
                                {k: v for k, v in s.items() if k != "evidence"} | dict(file=f"source_{i}.csv")
                                for i, s in enumerate(d.sources, 1)
                            ],
                            fields=d.detail()["mappings"],
                        )
                    ),
                )
                data = pretty(
                    dict(
                        scene=key,
                        date=book.date,
                        filter=item["filter"],
                        **({"composition": portable(d)} if d.composition else {}),
                        rows=[
                            {k: v for k, v in row.items() if k not in ("remark", "sourceName", "targetName")}
                            for row in d.rows
                        ],
                    )
                )
                if len(data) > 32 * materials.MIB:
                    raise ValueError("单场景规则过大，请精简重复码表")
                add(prefix + "program.json", data)
            # The spreadsheet is a review aid. Keep every diagnostic in JSON for larger workbooks.
            if len(problems) > 18000:
                add("all-issues.json", pretty(problems))
                problems = problems[:18000] + [["全簿", "", "", "提示", "完整诊断见 all-issues.json", ""]]
            if len(corrections) > 12000:
                add("all-actions.json", pretty(corrections))
                corrections = corrections[:12000] + [["全簿", "", "", "", "", "完整清单见 all-actions.json"]]
            if len(review) > 25000:
                raise ValueError("场景超过 24999 个，请按业务域拆分工作簿")
            add(
                "review.xlsx",
                mapping_excel.write_workbook(
                    [
                        dict(name=name, rows=rows, headerRow=1, freeze="C2")
                        for name, rows in [
                            ("场景就绪度", review),
                            ("整改分工", corrections),
                            ("编译诊断", problems),
                        ]
                    ]
                ),
            )
            add(
                "manifest.json",
                pretty(
                    dict(
                        format="regpilot.etl.v1",
                        version=book.version,
                        digest=book.digest,
                        date=book.date,
                        metadata=book.metadata,
                        scenes=index,
                        hashes=hashes,
                    )
                ),
            )
        length = output.tell()
        output.seek(0)
        return Download(output, length, f"RegPilot-ETL-v{book.version}-{book.date}.zip")
    except Exception:
        output.close()
        raise


def download(service, project, run, body):
    kind = body.get("artifact")
    if kind not in ("issues", "output"):
        raise ValueError("请选择输出表或异常清单")
    if kind == "output" and not run["output"]:
        raise ValueError("联调尚未通过，不能导出输出表")
    if body.get("confirmed") is not True:
        raise ValueError("请确认已获准导出项目数据")
    output = tempfile.SpooledTemporaryFile(max_size=8 * materials.MIB)
    text = io.TextIOWrapper(output, encoding="utf-8-sig", newline="")
    try:
        if kind == "issues":
            with evidence(service, project, run) as db:
                etl_runtime.write_findings(db, text)
        else:
            with service.db() as db:
                doc = materials.get(db, project, run["output"])
            path = materials.verify(service, project, doc)
            with path.open(encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(text, quoting=csv.QUOTE_ALL)
                for row in csv.reader(stream, strict=True):
                    writer.writerow([etl_runtime.safe_cell(v) for v in row])
        text.flush()
        text.detach()
        size = output.tell()
        output.seek(0)
        return Download(output, size, "etl-" + kind + "-" + run["id"][:8] + ".csv", "text/csv; charset=utf-8")
    except Exception:
        output.close()
        raise


def portable(design):
    """Export executable contracts only. Interview notes, owner names and unused metadata stay private."""
    from .compose_contract import LANES, TERMS

    data = design.composition["inputs"]
    needed = {
        (s["system"].casefold(), s["physical"].casefold(), k.casefold())
        for s in design.sources
        for k in s["fields"]
    }
    return dict(
        data={
            key: [[n, v[:-1] + [f"见项目原表第 {n} 行"]] for n, v in data["data"][key]]
            for key in (LANES, TERMS)
        },
        fields=[[k, ""] for k, _ in data["fields"]],
        ids=[[fid, system] for fid, system, _ in data["mappings"]],
        definitions=[
            v[:3] + ["", v[4]] for v in data["definitions"] if tuple(c.casefold() for c in v[:3]) in needed
        ],
    )

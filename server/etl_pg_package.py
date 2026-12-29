"""Freeze a single reviewed extraction into a reproducible, client-run PostgreSQL project."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import zipfile

from . import etl_pgsql, mapping_excel
from .mapping_engine import join_label
from .handover import Download
from .trace_export import clean
from .workbench import checked

HELP = """# PostgreSQL 取数与复算

内部工程，含映射、物理名称和字典常量。本包不包含交易行、密码、私钥或连接串。
请先确认来源与内容。程序摘要供项目组核对文件版本，不能证明来源。只运行已审阅的工程。

## 运行条件

Python 3.10+ 标准库、PATH 中可用的 psql 16+、获准的 UTF-8 PostgreSQL 16+ 联调实例。
连接采用客户批准的 libpq 服务配置。由 DBA 按内网制度授权连接与创建临时对象。
工程不会向永久业务表写入，也不需要业务表权限。客户端会将所选 CSV 列发送给所配置的实例。
请在客户授权网络核实数据库、传输保护、日志、备份与暂存目录要求，严禁误连生产或跨境传输。

## 操作

1. 阅读 contract.xlsx 并逐项核对源表、字段位置、目标类型、主键与过滤条件。
2. 在工程根目录新建 inputs 目录，按 templates/ 的表头准备 inputs/source_1.csv 等文件。使用 UTF-8 逗号 CSV，含标题行。字段名忽略大小写，允许调整顺序，空单元格表示空值。不要用 Excel 自动转换代码、日期或长编号。
3. 在根目录执行 python3 run.py --source-dir inputs --out check-01 。可选 --date YYYY-MM-DD，默认使用导出报告日。日期参数只影响动态当期日期和 :date、:day8 筛选。映射中人工指定的固定日期保持不变。
4. 每次执行指定新的输出目录。单表最多 100 万行、128 MiB，列数默认 2048，可用 RESOFT_MATERIAL_MAX_COLS 调整，单元格不超过 32767 字。请在受控磁盘预留源文件数倍空间。普通退出会清理临时目录，进程被强制终止后请排查 .rp-job- 开头的目录。
5. 核对 receipt.json 中的输入、版本及结果摘要。退出码 0 表示两边均通过检查，来源行与逐列复算一致，输出 output.csv。退出码 2 表示校验拦截，输出 issues.csv 和 triage.csv。前者按引擎分列，后者按来源、行、字段、原因合并，提示同笔主键转换异常和引擎分歧。退出码 1 表示程序执行失败或结果不一致，请检查环境与工程，不使用任何残留输出。
6. output.csv 是技术接口文件，保留原始字段值，可能包含能触发电子表格公式的文字。勿直接双击，以文本列方式导入，按项目授权管理。可回到工作台做单表测试、历史比对或跨表勾稽。
7. 在「ETL 开发 → 源表联调 → 工程回执」中选择 receipt.json 和对应的 output.csv 或 triage.csv，核对附件后登记交接来源。不要上传账号、密钥或连接信息。

## 可选授权视图取数

由 DBA 在指定模式建立 contract.xlsx 中列出的只读视图，并完成权限和范围审批。每个视图必须提供 rp_order（唯一正整数，可稳定定位本次快照中的来源行）以及按契约编号的 c001、c002 等文本列，空字符串按 NULL 处理。
如需按日限定来源，视图可使用 current_setting('regpilot.report_day')::date。由 DBA 在视图中落实获批的数据范围。映射中的过滤发生在装载以后，不能代替来源授权。
运行 python3 run.py --source-schema approved_views --out check-02 。程序在一个只读可重复读事务中读取固定视图的指定列，按 rp_order 排序，回滚取数会话。授权数据会暂存在运行主机，再用于同一配置下的计算和本机复算。回执记录临时视图快照的摘要。权限不足、对象不是约定视图或序号重复时停止。
只读视图与 CSV 为两种互斥来源。执行前确认允许在当前客户端暂存这些数据，不能在未获授权的设备执行。

## 复核 SQL

sql/01_prepare.sql 建立会话临时表，02_inputs.sql 检查关联键与来源范围，03_transform.sql 是映射投影，04_validate.sql 检查主键及字段类型，05_output.sql 只开放无异常的结果。
run.psql 由 run.py 在受控临时目录调用，使用客户端 COPY 和固定文件名，末尾回滚。数据库日志或统计可能保留活动记录。
输入槽位与物理名、输出槽位与目标名在 contract.xlsx 对照。常量与码表来自已归档的映射。不同数据库对空白、大小写、精度和时间的处理可能不同。输出采用文本接口口径，写入最终产品表之前仍需客户审批及目标类型校验。
"""


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pretty(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2).encode()


def contract(book, design, program, tag):
    items = [
        ["项目", "内容"],
        ["工作簿", book.name],
        ["版本", book.version],
        ["工作簿 SHA-256", book.digest],
        ["工程 SHA-256", tag],
        ["场景", design.info["id"]],
        ["取数场景行", design.info["sourceRow"]],
        ["目标表", design.info["target"]],
        ["默认报告日", book.date],
        ["主表筛选", design.info["filter"] or "无"],
        ["日期参数", "当期日期自动赋值的映射行 " + (", ".join(str(n) for n in program.periods) or "无")],
        ["输入语义", "UTF-8 CSV，空值按 NULL 处理，额外列不装载。"],
        ["输出语义", "保持文本并按主表来源行排序。组合主键按精确文本核对。"],
    ]
    for item in book.metadata:
        items.append(["字典 " + item["system"] + " V" + str(item["version"]), item["digest"]])
    sources = [["来源序号", "文件名", "来源表", "角色", "物理列", "内部列", "关联条件", "授权视图", "视图列"]]
    for i, s in enumerate(design.sources, 1):
        for j, c in enumerate(s["fields"], 1):
            sources.append(
                [
                    i,
                    f"source_{i}.csv",
                    s["table"],
                    s["role"],
                    c,
                    f"rp_s{i}.c{j:03}",
                    join_label(s["join"]),
                    program.views[i - 1],
                    f"c{j:03}",
                ]
            )
    outputs = [
        [
            "内部列",
            "映射行",
            "目标字段",
            "目标含义",
            "声明类型",
            "主键",
            "必填",
            "加工方式",
            "来源表",
            "来源字段",
            "报告日处理",
        ]
    ]
    rows = {r["rowNo"]: r for r in design.rows}
    for target, f in zip(program.targets, program.fields, strict=True):
        r = rows[f.row]
        outputs.append(
            [
                target,
                f.row,
                f.target,
                r["targetName"],
                r["targetType"],
                "是" if f.key else "",
                "是" if f.required else "",
                f.op,
                f.origin,
                f.source,
                "参数" if f.row in program.periods else f.constant if f.op == "PERIOD" else "",
            ]
        )
    checks = [
        ["阶段", "内容", "处理方式"],
        ["来源", "重复关联键、缺少关联键", "整批拦截，检查关联粒度"],
        ["投影", "未配置码值、日期、整数分值", "检查来源行和映射"],
        ["目标", "主键缺失或重复、长度、类型、精度、必填、空结果", "核对产品字段及数据范围"],
        ["复算", "PostgreSQL 与 SQLite 的来源行、逐列结果、文件摘要", "两侧均无异常、结果一致方可交付"],
    ]
    extra = []
    if design.composition:
        checks[1] = [
            "来源",
            "筛入后核实主表粒度、流水唯一性、属性重复和来源缺失",
            "按取数来源中的缺行和选外策略拦截",
        ]
        checks.extend(
            [
                ["金额", "独立汇总、跨源编号、方向和单位换算", "精确计算，目标超精度时禁止舍入交付"],
                [
                    "内部证据",
                    "查看执行机上的 contributions.zip",
                    "只回传 receipt.json 与 output.csv 或 triage.csv",
                ],
            ]
        )
        routes = [
            [
                "文件名",
                "代号",
                "来源系统",
                "物理表",
                "角色",
                "主表键",
                "来源键",
                "唯一流水键",
                "过滤条件",
                "未命中",
                "选外行",
                "防重组",
                "来源行",
            ]
        ]
        for i, s in enumerate(design.sources, 1):
            routes.append(
                [
                    f"source_{i}.csv",
                    s["table"],
                    s["system"],
                    s["physical"],
                    s["role"],
                    ",".join(s["left"]),
                    ",".join(s["right"]),
                    ",".join(s["identity"]),
                    s["condition"] or "全量",
                    s["missing"],
                    s["extra"],
                    s["group"],
                    s["row"],
                ]
            )
        parts = [
            [
                "目标字段",
                "映射行",
                "组成行",
                "来源代号",
                "来源列",
                "运算",
                "方向",
                "原单位",
                "目标单位",
                "来源组缺行",
            ]
        ]
        for f in design.plan.fields:
            for t in f.parts or []:
                s = design.sources[t["lane"]]
                parts.append(
                    [
                        f.target,
                        f.row,
                        t["row"],
                        s["table"],
                        t["column"] or "唯一流水",
                        t["op"],
                        "加" if t["sign"] == 1 else "减",
                        t["unit"],
                        t["targetUnit"],
                        s["missing"],
                    ]
                )
        extra = [
            ("取数来源", routes, [20, 20, 26, 28, 12, 42, 42, 40, 44, 14, 14, 18, 12]),
            ("字段组成", parts, [26, 12, 12, 20, 26, 12, 10, 12, 14, 18]),
        ]
    return mapping_excel.write_workbook(
        [
            dict(
                name=name,
                headerRow=1,
                freeze="B2",
                widths=widths,
                rows=[[clean(v) for v in row] for row in data],
            )
            for name, data, widths in [
                ("工程说明", items, [28, 88]),
                ("来源契约", sources, [14, 24, 32, 14, 32, 24, 42, 32, 16]),
                ("目标契约", outputs, [14, 12, 27, 30, 20, 10, 10, 17, 28, 26, 18]),
                ("核对规则", checks, [18, 72, 54]),
                *extra,
            ]
        ]
    )


def project(book, scene, project_id):
    design = book.scene(scene).require()
    extra = {}
    if design.composition:
        from . import compose_postgres, etl_download, etl_offline

        program = compose_postgres.Program(book, design)
        extra["composition"] = etl_download.portable(design)
        inputs = etl_offline.lanes(design)
    else:
        program = etl_pgsql.Program(book, design)
        inputs = design.sources
    raw = pretty(
        dict(
            date=book.date,
            scene=scene,
            views=program.views,
            periodRows=program.periods,
            filter=design.info["filter"],
            inputs=inputs,
            **extra,
            rows=[
                {k: v for k, v in r.items() if k not in ("remark", "sourceName", "targetName")}
                for r in design.rows
            ],
        )
    )
    if len(raw) > 32 * 1024 * 1024:
        raise ValueError("单场景规则超过 32 MiB，请精简码表或拆分场景")
    sql = program.files()
    folder = Path(__file__).parent
    files = {
        "program.json": raw,
        "run.py": (folder / "etl_pg_runner.py").read_bytes(),
        "engine/__init__.py": b"",
    }
    for module in ("etl_runtime.py", "etl_offline.py", "mapping_rules.py", "mapping_engine.py", "volume_limits.py"):
        files["engine/" + module] = (folder / module).read_bytes()
    if design.composition:
        for module in ("compose_contract.py", "compose_sql.py", "compose_stage.py", "compose_audit.py"):
            files["engine/" + module] = (folder / module).read_bytes()
    for name, content in sql.items():
        files["sql/" + name] = content.encode()
    meta = dict(
        format="regpilot.pg.v2" if design.composition else "regpilot.pg.v1",
        version=book.version,
        workbook=book.digest,
        projectKey=sha(("pg-project/" + project_id).encode()),
        metaTag=book.meta_tag,
        metadata=book.metadata,
        scene=scene,
        date=book.date,
        hashes={name: sha(payload) for name, payload in files.items()},
    )
    meta["program"] = sha(pretty(meta))
    return design, program, files, meta


def handle(book, project_id, body, op):
    scene = checked(body.get("scene"), 200)
    design, program, files, meta = project(book, scene, project_id)
    if op == "pgPreview":
        scripts = []
        for path, payload in files.items():
            if path.startswith("sql/"):
                text = payload.decode()
                scripts.append(
                    dict(
                        file=path.split("/")[-1],
                        length=len(payload),
                        sha=sha(payload),
                        text=text[:64000],
                        limited=len(text) > 64000,
                    )
                )
        return dict(
            program=meta["program"],
            scripts=scripts,
            views=program.views,
            periodRows=program.periods,
            keys=[f.target for f in program.fields if f.key],
            metadata=book.metadata,
            metaTag=book.meta_tag,
        )
    if body.get("confirmed") is not True or body.get("program") != meta["program"]:
        raise ValueError("请重新预览并确认版本、字典基线与工程授权")
    files["contract.xlsx"] = contract(book, design, program, meta["program"])
    notes = HELP
    if design.composition:
        notes += """
## 核实各路取数

按 contract.xlsx 的取数来源和字段组成核对筛选条件、主键、流水防重组、缺行及选外处理。每路独立计算，在目标层合并。
两侧逐项核对主表关联、选外行、原始金额、流水键和带符号贡献。来源分组中的行号指 CSV 起始物理行或视图 rp_order。
成功时现场另存 contributions.zip，内含 coverage.csv 的覆盖统计、links.csv 的主表到来源组首行、members.csv 的组成组成员、
subtotals.csv 的逐项带符号贡献和 outside.csv 的选外行。按来源代号和组首行关联核查，未命中时查合同中的处理方式。
该包含内部核查信息，不随回执上传。工程回执登记区仅需 receipt.json 和 output.csv，拦截时改选 triage.csv。
"""
    files["README.md"] = notes.encode()
    for name in ("LICENSE", "NOTICE"):
        files[name] = (Path(__file__).parent.parent / name).read_bytes()
    for i, s in enumerate(program.sources, 1):
        template = io.StringIO(newline="")
        csv.writer(template).writerow(s["fields"])
        files[f"templates/source_{i}.csv"] = template.getvalue().encode("utf-8-sig")
    files["manifest.json"] = pretty(meta)
    files["SHA256SUMS"] = "".join(sha(data) + "  " + name + "\n" for name, data in files.items()).encode()
    output = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
    try:
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for path, data in files.items():
                z.writestr(path, data)
        length = output.tell()
        output.seek(0)
        return Download(output, length, f"RegPilot-PG-v{book.version}-{meta['program'][:10]}.zip")
    except Exception:
        output.close()
        raise

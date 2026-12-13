"""Replay fixed synthetic checks, never user-authored instructions, expressions, or customer data."""

from __future__ import annotations
import io
import json
import threading
from zipfile import ZIP_DEFLATED, ZipFile

from . import handover, mapping_excel, reuse_patterns as library
from .workbench import checked

EDITION = 1
CAPACITY = threading.BoundedSemaphore(2)
NOTICE = "仅检查本工作台对合成数据的处理。未测试客户或其他报送产品，不能替代交付复测、审批或产品验收。"
ALL = "内置全集"
OPS = ("rehearse", "rehearsalPack")


def identify(data):
    """Content recognition is not an endorsement. No metadata from the source case is needed."""
    kind = data.get("kind")
    if kind not in ("解决方案", "产品需求") or data.get("rules"):
        return
    for cause, p in library.PATTERNS.items():
        if data.get("area") != p.module or data.get("context") != p.context:
            continue
        lines = data.get("acceptance", "").splitlines()[1:]
        chosen = [
            k for k, v in library.EXTRAS.items() if any(s == f"{i}. {v[1]}" for i, s in enumerate(lines, 2))
        ]
        proof = library.content(cause, kind, chosen)
        if all(data.get(k) == proof[k] for k in ("title", "solution", "acceptance")):
            return dict(code=p.code, cause=cause, checks=chosen, edition=EDITION)


def decorate(data):
    feature = identify(data)
    if feature:
        data["exercise"] = feature


def resolve(db, project, body):
    scope = body.get("scope")
    if scope == "suite":
        return dict(
            title=ALL,
            scope=scope,
            edition=EDITION,
            checks=list(library.EXTRAS),
            causes=list(library.PATTERNS),
            version=EDITION,
        )
    if scope not in ("latest", "adopted"):
        raise ValueError("请选择当前版本或引用版本")
    key = checked(body.get("id", ""), 48)
    if scope == "adopted":
        row = db.execute(
            "SELECT a.version,a.content FROM adoption a JOIN knowledge k ON a.item=k.id WHERE a.project=? AND a.item=?",
            (project, key),
        ).fetchone()
    else:
        row = db.execute("SELECT version,content FROM knowledge WHERE id=?", (key,)).fetchone()
    if not row or type(body.get("version")) is not int or row["version"] != body["version"]:
        raise ValueError("共享条目或引用版本已变化，请刷新后重试")
    entry = json.loads(row["content"])
    feature = identify(entry)
    if not feature or body.get("edition") != EDITION:
        raise ValueError("当前版本没有匹配的标准回归用例")
    return dict(
        scope=scope,
        title=entry["title"],
        kind=entry["kind"],
        version=row["version"],
        causes=[feature["cause"]],
        edition=EDITION,
        checks=feature["checks"],
    )


def run(t, scenario):
    from . import reuse_runs as base, reuse_extras as extras

    main = dict(
        history=base.history,
        transform=base.transform,
        adjustment=base.adjustment,
        ledger=base.ledger,
        quality=base.quality,
        scope=base.scope,
        period=base.period,
        identity=base.identity,
    )
    limits = dict(
        proof=extras.proof,
        rollup=extras.rollup,
        offset=extras.offset,
        compound=extras.compound,
        key=extras.key,
        grid=extras.grid,
        replacement=extras.replacement,
        mandatory=extras.mandatory,
    )
    for cause in scenario["causes"]:
        c = library.PATTERNS[cause].code
        t.begin(c, cause)
        main[c](t)
    for k in scenario["checks"]:
        t.begin(k, library.EXTRAS[k][0])
        limits[k](t)
    return t.result(scenario)


def ordered(result):
    for i, step in enumerate(result["steps"], 1):
        yield f"S{i:02}", step


def measure(v):
    return "是" if v == "True" else "否" if v == "False" else v


def workbook(result):
    sheet = handover._sheet
    s = result["scenario"]

    def quality(value):
        return "符合" if value else "偏离"

    summary = sheet(
        "使用说明",
        ["项目", "说明"],
        [
            ["用例范围", s["title"] + " V" + str(s["version"])],
            ["用途", NOTICE],
            ["套件版本", EDITION],
            ["结果指纹", result["token"]],
            ["符合项", f"{result['passed']} / {result['checks']}"],
            [
                "如何复跑",
                "按步骤序号在独立测试环境准备对应的合成输入，先预检应被拦截的情况，再检查修复结果。",
            ],
            ["金额约定", "除附带 Excel 表样另有标注外，所有金额均为人民币元。明细的报告日为 2026-11-30。"],
            ["注意", "要求拦截的步骤只有成功识别并拦截才算符合。表样按格比对，禁止合并求和。"],
            ["数据范围", "材料为程序生成的测试文件。请勿用于生产报送或作为实际交付证据。"],
        ],
        [18, 87],
    )
    steps = sheet(
        "用例步骤",
        ["序号", "主题", "阶段", "步骤", "核对方法", "操作与已知事实", "结论"],
        [
            [k, v["topic"], v["stage"], v["title"], v["method"], v["note"], quality(v["ok"])]
            for k, v in ordered(result)
        ],
        [10, 19, 10, 30, 29, 57, 14],
    )
    rows = [
        [
            k,
            k + f"-{i:02}",
            step["title"],
            m["field"],
            measure(m["expected"]),
            measure(m["actual"]),
            quality(m["ok"]),
        ]
        for k, step in ordered(result)
        for i, m in enumerate(step["metrics"], 1)
    ]
    metrics = sheet(
        "逐项验证",
        ["序号", "检查编号", "步骤", "核对项", "预期", "工作台实测", "结论"],
        rows,
        [10, 15, 30, 28, 22, 22, 13],
    )
    files = sheet(
        "输入索引",
        ["合成输入文件", "关联步骤", "字节", "SHA-256"],
        [
            [
                "inputs/" + f["name"],
                "、".join(k for k, v in ordered(result) if f["name"] in v["inputs"]),
                f["bytes"],
                f["sha"],
            ]
            for f in result["files"]
        ],
        [48, 26, 15, 69],
    )
    return mapping_excel.write_workbook([summary, steps, metrics, files])


def pack(t, result):
    stream = io.BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
        out = handover.Package(archive)
        out.data(
            "使用说明.txt",
            (
                "RegPilot 合成回归用例\n" + NOTICE + "\n\n请先打开《合成回归.xlsx》查看步骤和预期，"
                "再按输入索引查找 inputs 下的文件。result.json 为本次工作台实测结果，manifest.json 列出文件校验值。"
                "\n请勿将用例数据混入客户工作区、实际复测或报送。\n"
            ).encode("utf-8-sig"),
        )
        out.data("合成回归.xlsx", workbook(result))
        out.json("result.json", result)
        for path, content in t.artifacts.items():
            out.data("inputs/" + path, content)
        out.json(
            "manifest.json",
            dict(format="regpilot.synthetic.v1", files=out.manifest.copy(), token=result["token"]),
        )
    size = stream.tell()
    stream.seek(0)
    return handover.Download(stream, size, "RegPilot-Lab-" + result["token"][:12] + ".zip")


def handle(service, project, body):
    from .reuse_sandbox import isolated

    with service.db() as db:
        scenario = resolve(db, project, body)
    download = body["op"] == "rehearsalPack"
    token = body.get("token")
    if download and (not isinstance(token, str) or len(token) != 64):
        raise ValueError("请先运行合成回归用例")
    if not CAPACITY.acquire(False):
        raise ValueError("已有两次回归运行中，请稍后重试")
    try:
        with isolated() as t:
            result = run(t, scenario)
            with service.db() as db:
                if scenario != resolve(db, project, body):
                    raise ValueError("用例已变化，请重新运行")
            if not download:
                return result
            if token != result["token"]:
                raise ValueError("用例或工作台运行结果已变化，请重新查看后再导出")
            return pack(t, result)
    finally:
        CAPACITY.release()

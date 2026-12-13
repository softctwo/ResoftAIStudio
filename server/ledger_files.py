"""Text-safe workbooks for period registers. Only typed values can enter a new version."""

from __future__ import annotations

from uuid import uuid4
from . import ledger_design as design, ledger_scan, mapping_excel, standard_spec as spec, standards
from .meeting_export import sheet

STUB = design.STUB


def fields(f):
    return sheet(
        "字段约定",
        ["列名", "业务含义", "类型", "业务键", "必填", "长度", "小数位", "单位", "允许值"],
        [
            [
                c["field"],
                c["label"],
                c["kind"],
                "是" if c["key"] else "",
                "是" if c["required"] else "否",
                str(c["length"]),
                str(c["scale"]) if c["kind"] in ("小数", "金额") else "",
                c["unit"],
                "、".join(c["options"]),
            ]
            for c in f["columns"]
        ],
        [24, 30, 15, 12, 12, 12, 12, 14, 42],
    )


def before(project, f, rows, revision):
    headers = [*STUB[:2], *[c["field"] for c in f["columns"]], *STUB[2:]]
    token = spec.digest([project, f, revision, sorted(rows, key=lambda r: r["id"])])
    records = {
        r["id"]: [r["id"], spec.digest([token, r]), *r["values"], r["receipt"], r["note"], r["stop"]]
        for r in rows
    }
    return token, headers, records


def template(project, f, rows, revision):
    token, headers, records = before(project, f, rows, revision)
    cols = f["columns"]
    tips = [
        ["确认标记", token],
        ["名称", f["name"]],
        ["台账及数据日期", f["code"] + " · " + f["date"]],
        ["经办岗位", f["owner"]],
        ["使用范围", f["scope"]],
        ["注意", "含项目内部资料，禁止跨客户流转。编制后请通过台账回收入口核对。"],
        ["填报", "可整行排序。新增行请留空前两列，已有行保持这两列不变。已有记录不得删除。"],
        ["保留原值", "已有记录留空将保留原值，明确清除请填【清空】。停用只写停用原因，保留旧值和原始凭据。"],
        ["核实", "请核实单据后填写原始凭据编号或位置，不能将另一侧历史报送金额作为默认补录数。"],
        [
            "格式",
            "所有单元格按文本处理。长号与前导零请以文本粘贴。金额按字段单位填写，不含千分号、货币符号或公式。日期格式 YYYY-MM-DD。",
        ],
        ["行数", f"同一期最多 {design.MAX_ROWS} 笔，业务列和凭据等共不超过 20 万个单元格。"],
    ]
    tabs = [
        sheet(
            "台账回填",
            headers,
            [*records.values(), [""] * len(headers)],
            [18, 15, *[21] * len(cols), 32, 44, 32],
            "C2",
        ),
        fields(f),
        sheet("使用说明", ["内容", "填写要求"], tips, [24, 92]),
    ]
    return standards.download(mapping_excel.write_workbook(tabs), "Ledger-" + f["code"] + "-" + f["date"])


def parse(project, f, rows, revision, body):
    token, headers, records = before(project, f, rows, revision)
    workbook = mapping_excel.read_workbook("回收.xlsx", body.get("data"))
    if workbook["warnings"]:
        raise ValueError("回填工作簿含公式、链接或不支持的内容，请使用原模板并填写实际值")
    tabs = {s["name"]: s for s in workbook["sheets"]}
    if set(tabs) != {"台账回填", "字段约定", "使用说明"} or any(
        t["hidden"] or t.get("merges") for t in tabs.values()
    ):
        raise ValueError("请保留原台账模板，不增加、删除、隐藏或合并工作表内容")
    content = tabs["台账回填"]["rows"]
    tips = tabs["使用说明"]["rows"]
    if len(tips) < 2 or tips[1] != ["确认标记", token]:
        raise ValueError("当前台账、设计或输入已更新，请重新下载回填表")
    if tabs["字段约定"]["rows"] != fields(f)["rows"] or not content or content[0] != headers:
        raise ValueError("台账字段或列顺序有变，请保留原模板")
    incoming = {}
    rest = []
    for n, line in enumerate(content[1:], 2):
        if not any(line):
            continue
        if len(line) != len(headers):
            raise ValueError(f"第 {n} 行列数不符")
        key, stamp, *items = line
        if key:
            if key in incoming or key not in records or records[key][1] != stamp:
                raise ValueError(f"第 {n} 行记录编号或原值标记无效，可能重复或使用了旧版回填表")
            old = records[key][2:]
            items = ["" if new == "【清空】" else new or prev for new, prev in zip(items, old)]
        elif stamp:
            raise ValueError(f"第 {n} 行新增记录请留空前两列")
        elif "【清空】" in items:
            raise ValueError(f"第 {n} 行新增记录无需清空原值")
        row = dict(
            id=key or uuid4().hex, values=items[:-3], receipt=items[-3], note=items[-2], stop=items[-1]
        )
        if key:
            incoming[key] = row
        else:
            rest.append(row)
    if incoming.keys() != records.keys():
        raise ValueError("回填表遗漏了原有记录。请保留已保存行，必要时标明停用原因")
    updated = ledger_scan.checked_rows([*[incoming[k] for k in records], *rest], f["columns"], rows)
    return dict(rows=updated, changes=ledger_scan.diff(rows, updated, f["columns"]))


def export(project, data):
    r = data["record"]
    f, proof, rows = data["form"], data["proof"], data["rows"]
    src = proof["source"]
    doc = data.get("material")
    key = "R" + str(data["revision"])
    summary = [
        ["项目", project],
        ["台账", f["code"] + " · " + f["name"]],
        ["数据日期", f["date"]],
        ["停止使用日", f["expires"]],
        ["版本", key + " · " + data["event"]["state"]],
        ["演练", "是" if f["demo"] else "否"],
        ["用途", "项目内部核查，含历史记录和停用项。不得整体拼接进系统数据。"],
        ["责任岗位", f["owner"]],
        ["事由", f["purpose"]],
        ["范围", f["scope"]],
        ["退出机制", f["exit"]],
        ["来源定义", f["origin"]["label"] if f["origin"] else "台账设计"],
        ["调查", f["inquiry"]["id"] + " · R" + str(f["inquiry"]["revision"]) if f["inquiry"] else ""],
        ["系统快照", src["name"] if src else "独立台账，未与系统查重"],
        ["快照 SHA-256", src["sha"] if src else ""],
        ["核对结果", " · ".join(k + " " + str(v) for k, v in proof["counts"].items())],
        ["待合入或独立记录", str(proof["add"])],
        ["输出总行数", str(proof["output"])],
        ["发布材料", doc["name"] if doc else ""],
        ["发布 SHA-256", doc["sha"] if doc else ""],
        ["调查及业务复核", "请将当前版本与原始单据、原始快照及复测报告共同保存。"],
        ["台账编号", r["id"]],
        ["版本 SHA-256", data["event"]["digest"]],
    ]
    cols = f["columns"]
    detail = sheet(
        "登记明细",
        ["编号", "状态", *[c["field"] for c in cols], *STUB[2:], "系统行", "问题"],
        [
            [
                x["id"],
                v["state"],
                *x["values"],
                x["receipt"],
                x["note"],
                x["stop"],
                "、".join(map(str, v["system"])),
                "；".join(v["issues"]),
            ]
            for x, v in zip(rows, proof["items"])
        ],
        [18, 18, *[21] * len(cols), 32, 36, 36, 17, 52],
        "C2",
    )
    history = sheet(
        "经办与复核",
        ["版本", "状态", "经办", "处理意见", "凭证", "版本 SHA-256"],
        [
            ["R" + str(v["revision"]), v["state"], v["actor"], v["note"], v["receipt"], v["digest"]]
            for v in data["history"]
            if v["revision"] <= data["revision"]
        ],
        [12, 16, 18, 56, 32, 66],
    )
    clashes = sheet(
        "冲突字段",
        ["记录编号", "系统行", "字段", "台账值", "系统值 · 最多1024字"],
        [
            [x["id"], str(x["system"][0]), c["field"], c["value"], c["system"]]
            for x in proof["items"]
            for c in x["differences"]
        ][:20000],
        [25, 16, 24, 35, 35],
    )
    if sum(len(v["differences"]) for v in proof["items"]) > 20000:
        summary.append(["冲突字段", "仅列前 20,000 处，其他请查台账明细"])
    tabs = [sheet("台账说明", ["内容", "说明"], summary, [26, 90]), detail, fields(f), clashes, history]
    return standards.download(mapping_excel.write_workbook(tabs), "Ledger-Review-" + f["code"] + "-" + key)

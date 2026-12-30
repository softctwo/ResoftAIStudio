"""Internal XLSX and structured receipts for a previously finalized database test."""

from __future__ import annotations
import io
import json

from . import mapping_excel, mart_checks as qc, mart_store as store, standards
from .handover import Download
from .meeting_export import sheet


def export(row, structured):
    cfg, r = store.unpack(row)
    name = "mart-" + row["id"][:12]
    if structured:
        content = json.dumps(
            dict(run=store.receipt(row), config=cfg, results=r),
            ensure_ascii=False,
            indent=2,
        ).encode()
        return Download(
            io.BytesIO(content), len(content), name + ".json", "application/json"
        )
    tabs = []

    def add(title, head, records):
        items = [[str(x) for x in line] for line in records]
        for start in range(0, max(1, len(items)), 20000):
            suffix = "" if start == 0 else f"_{1 + start // 20000}"
            tabs.append(
                sheet(title + suffix, head.split(), items[start : start + 20000], [])
            )

    def values(o, names):
        return [o.get(k, "") for k in names.split()]

    add(
        "联测结论",
        "项目内部底稿 项目值",
        [
            ["类型", "合成演练" if cfg["demo"] else "项目联测"],
            ["方案", cfg["name"]],
            ["数据源", cfg["label"]],
            ["适配", cfg["vendor"]],
            ["报告日", cfg["scope"]["day"]],
            ["机构", "、".join(cfg["scope"]["orgs"])],
            ["ETL 批次", cfg["scope"]["batch"]],
            [
                "差额分解",
                "按本次公式独立复算各层明细。金额统一为元，差额按全量计算。按绝对差额保留每组最多 12 项贡献示例，全卷最多 20000 项。",
            ],
            [
                "范围",
                {
                    "mart": "仅集市链路",
                    "first": "首次报送，跳过历史",
                    "history": "存量报送，同期比对",
                }[cfg["mode"]],
            ],
            ["操作人", row["actor"]],
            ["本轮编号", row["id"]],
            ["上轮编号", row["parent"]],
            ["异常项", len(r["issues"])],
            ["归并组数", len(r["traces"])],
            ["阻断项", r["blockers"]],
            *(
                [
                    [
                        "证据抽样",
                        f"已保存 {r['overflow']['saved']} 项抽样，另有 {r['overflow']['extra']} 项未写入明细"
                        + (
                            f"，另有 {r['overflow']['traces']} 条沿途取值未写入"
                            if r["overflow"].get("traces")
                            else ""
                        )
                        + "，"
                        + (
                            "须按机构拆分续跑。"
                            if r["overflow"].get("splits")
                            else "请缩小规则或批次后重跑。"
                        ),
                    ]
                ]
                if r.get("overflow")
                else []
            ),
            ["复测变化", "、".join(f"{k} {n}" for k, n in r["changes"].items())],
            ["结果 SHA-256", row["digest"]],
            ["快照 SHA-256", r["fingerprint"]],
            [
                "差额方向",
                "实际减预期，历史比对为本次减历史。金额统一为元，笔数不换算。",
            ],
            [
                "结论边界",
                "仅覆盖所选字段、机构及已配置规则。原因与处置均待业务人员核实。",
            ],
            *(["注意", s] for s in r["events"]),
        ],
    )
    add(
        "环节覆盖",
        "环节 行或键 检查项次 待核 异常项 阻断 结论",
        (
            values(s, "title rows checked skipped issues blockers state")
            for s in r["stages"]
        ),
    )
    add(
        "取数凭据",
        "层次 名称 笔数 SHA256",
        (values(i, "layer label rows digest") for i in r["inputs"]),
    )
    add(
        "控制合计",
        "数据源 机构 币种 原始笔数 金额折元",
        (
            [i["label"], *values(t, "org currency rows amount")]
            for i in r["inputs"]
            for t in i.get("totals", [])
        ),
    )
    add(
        "核对字段",
        "视图或材料 角色 物理列 原单位",
        (
            [b.get("label", b.get("name")), role, col, b["unit"]]
            for b in [*cfg["bindings"], *cfg["history"].values()]
            for role, col in {**b.get("scope", {}), **b["fields"]}.items()
        ),
    )
    add(
        "核对范围",
        "视图或材料 未参与逐字段比对的列",
        (
            [b.get("label", b.get("name")), ", ".join(b["unmapped"])]
            for b in [*cfg["bindings"], *cfg["history"].values()]
        ),
    )
    add(
        "规则执行",
        "视图 依据 编号 物理列 规则字段 检查类型 参数 级别 规则说明 执行 跳过 异常 条款位置",
        (
            values(
                i,
                "view group code field logical check arg level message checked skipped failed citation",
            )
            for i in r["counts"]
        ),
    )
    add(
        "制度版本",
        "视图 依据 发文 适用对象 版本 报告日 摘要",
        (
            [
                b["label"],
                *values(g["book"], "title reference object revision day digest"),
            ]
            for b in cfg["bindings"]
            for g in b["checks"]
            if g["book"]
        ),
    )
    add(
        "制度列对应",
        "视图 规则集 版本 制度列 授权物理列 取值方式",
        (
            [
                b["label"],
                g["title"],
                g["book"]["revision"],
                name,
                field,
                "原始列值，未转换",
            ]
            for b in cfg["bindings"]
            for g in b["checks"]
            if g["book"]
            for name, field in g.get("columnMap", {}).items()
        ),
    )
    add(
        "指标口径",
        "指标 名称 复算方法 筛选角色 允许值",
        (values(i, "code name method where codes") for i in cfg["metrics"]),
    )
    add(
        "指标复算",
        "机构 币种 指标 名称 纳入笔数 复算 本次 本次减复算 历史 本次减历史 待核",
        (
            values(
                i,
                "org currency code name rows expected actual delta history historyDelta basis",
            )
            for i in r["metrics"]
        ),
    )
    add(
        "指标差额分解",
        "机构 币种 指标 口径 对照层 纳入笔数 对照复算 集市复算 集市减对照 增加合计 减少合计 变动键数 保留示例 本次减集市 历史报文减历史指标 本次减历史指标 三项核对 待核",
        (
            [
                m["org"],
                m["currency"],
                m["code"],
                "金额（元）" if m["method"] == "sum" else "笔数",
                *values(c, "title selected total"),
                m["expected"],
                *values(c, "delta increase decrease changes"),
                len(c["items"]),
                m["delta"],
                c.get("remainder", ""),
                m["historyDelta"],
                "相符" if c.get("tied") else "未核对",
                c["reason"],
            ]
            for m in r["metrics"]
            for c in m.get("comparisons", [])
        ),
    )
    add(
        "逐笔贡献示例",
        "机构 币种 指标 对照层 业务键 集市 对照 集市减对照 取值位置 关联异常组",
        (
            [
                m["org"],
                m["currency"],
                m["code"],
                c["title"],
                *values(x, "key mart other delta refs"),
                x["group"] if x["group"] in r["traces"] else "",
            ]
            for m in r["metrics"]
            for c in m.get("comparisons", [])
            for x in c["items"]
        ),
    )
    add(
        "沿途取值",
        "证据组 业务键 首查环节 取值位置 金额或笔数 相关属性 未列同键记录数",
        (
            [
                ident,
                t["key"],
                qc.STAGES[t["first"]],
                x["ref"],
                x["value"],
                json.dumps(x["fields"], ensure_ascii=False),
                str(t["additional"]),
            ]
            for ident, t in r["traces"].items()
            for x in (t["rows"] or [dict(ref="", value="", fields={})])
        ),
    )
    add(
        "异常明细",
        "证据组 键 变化 环节 检查 级别 字段 问题 预期 实际 差额 位置 复核建议",
        (
            [
                i["group"],
                i["key"],
                r["traces"][i["group"]]["change"],
                qc.STAGES[i["stage"]],
                *values(i, "check level field reason expected actual delta ref advice"),
            ]
            for i in r["issues"]
        ),
    )
    add(
        "本轮未检出",
        "证据组 业务键 上轮首个待查环节 上轮异常项",
        ([i["group"], i["key"], qc.STAGES[i["first"]], i["hits"]] for i in r["absent"]),
    )
    try:
        data = mapping_excel.write_workbook(tabs)
    except ValueError:
        raise ValueError("联测结果超出 Excel 安全范围，请下载完整 JSON 底稿") from None
    return standards.download(data, name)

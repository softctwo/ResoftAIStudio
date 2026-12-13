"""Evidence for an internal, read-only review of two wire quality runs."""

from __future__ import annotations

import json
import tempfile
import zipfile
from . import handover, mapping_excel, quality_twin_rows as cells


def worksheet(info, selected):
    f, t = info["filters"], info["totals"]
    rows = [
        ["用途", "演练 · 内部资料" if info["demo"] else "项目内部资料 · 请勿直接外发"],
        ["原报文批次", info["run"]],
        ["原报文底稿 SHA-256", info["sha"]],
        ["依据摘要", info["token"]],
        ["测试口径", info["scope"]],
        ["核对规则数", len(info["rules"])],
        ["未配对规则数", len(info["excluded"])],
        ["本次命中", t.get("leftHits", 0)],
        ["基准命中", t.get("rightHits", 0)],
        ["其中双方命中同键同规则", t.get("matched", 0)],
        ["合并后核查项", t.get("items", 0)],
        ["报文一致仍命中", t.get("consistent", 0)],
        ["明细条件 · 规则", f["rule"] or "全部"],
        ["明细条件 · 命中", cells.LABELS.get(f["part"], "全部")],
        ["明细条件 · 报文", {"": "全部", "same": "一致", "changed": "有差异或不可比"}[f["result"]]],
        ["明细条件 · 业务键包含", f["q"] or "不限"],
        ["导出明细项", selected],
    ]
    for side, label in (("left", "本次"), ("right", "基准")):
        p = info[side]
        rows.extend(
            [
                [label + "原件", p["file"]],
                [label + "原件 SHA-256", p["fileSha"]],
                [label + "业务键", " + ".join(k[side] for k in info["keys"])],
                [label + "计划", p["name"] + f" · R{p['revision']} · " + p["id"]],
                [label + "测试底稿 SHA-256", p["sha"]],
                [label + "范围内行", p["rows"]],
                [label + "主金额原单位", p["wire"]["unit"] or "未指定"],
            ]
        )
    if book := info["book"]:
        rows.extend(
            [
                ["引用发文", book["reference"]],
                ["发文规则版本", book["title"] + f" · R{book['revision']} · " + book["id"]],
                ["检查报告日", book["day"]],
                ["规则摘要", book["digest"]],
            ]
        )
    detail = []
    for r in info["rules"]:
        key = r["id"]
        c = info["byRule"].get(key, {})
        detail.append(
            [
                key,
                r["left"]["message"],
                r["left"]["level"],
                r["left"]["check"],
                *["、".join(n[s] for n in r["inputs"]) for s in ("left", "right")],
                *[
                    info["stats"][s][key][k]
                    for s in ("left", "right")
                    for k in ("checked", "skipped", "failed")
                ],
                *[c.get(k, 0) for k in ("matched", "items", "consistent")],
            ]
        )
    sheets = [
        handover._sheet("核对依据", ["项目", "说明"], rows, [32, 94]),
        handover._sheet(
            "命中分布",
            ["命中类型", "全量核查项"],
            [[v, t.get(k, 0)] for k, v in cells.LABELS.items()],
            [32, 16],
        ),
        handover._sheet(
            "规则覆盖",
            [
                "编号",
                "说明",
                "级别",
                "运算",
                "本次引用列",
                "基准引用列",
                "本次已检",
                "本次跳过",
                "本次命中",
                "基准已检",
                "基准跳过",
                "基准命中",
                "双方命中",
                "合并后",
                "报文一致仍命中",
            ],
            detail,
            [19, 48, 12, 18, 36, 36] + [14] * 8 + [22],
        ),
    ]
    if info["excluded"]:
        sheets.append(
            handover._sheet(
                "未配对规则",
                ["规则", "未纳入原因"],
                [[r["id"], r["why"]] for r in info["excluded"]],
                [22, 74],
            )
        )
    return mapping_excel.write_workbook(sheets)


def findings(db, pair, params):
    rules = {r["id"]: r for r in pair.rules}
    for row in cells.select(db, pair, params):
        yield [
            row["rule"],
            row["k"],
            cells.LABELS[row["kind"]],
            row["reason"],
            *[row[k] for k in ("lc", "rc", "ll", "rl", "lh", "rh", "lwhy", "rwhy")],
            json.dumps(
                [
                    n | dict(values=v)
                    for n, v in zip(rules[row["rule"]]["inputs"], row["values"], strict=True)
                ],
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        ]


def download(db, pair, info):
    cond, args = cells.where(info["filters"])
    selected = db.execute("SELECT count(*) FROM events e" + cond, args).fetchone()[0]
    handle = tempfile.TemporaryFile(mode="w+b")
    try:
        with zipfile.ZipFile(handle, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as archive:
            package = handover.Package(archive)
            package.data("双侧命中核对.xlsx", worksheet(info, selected))
            package.json("核对依据.json", info | dict(selected=selected))
            package.csv(
                "核查明细.csv",
                [
                    "规则",
                    "业务键 JSON",
                    "命中类型",
                    "原报文结论",
                    "本次键行数",
                    "基准键行数",
                    "本次源行",
                    "基准源行",
                    "本次命中序号",
                    "基准命中序号",
                    "本次核验要求",
                    "基准核验要求",
                    "引用字段和送测原值 JSON",
                ],
                findings(db, pair, info["filters"]),
            )
            package.data(
                "说明.txt",
                (
                    "内部底稿，包含业务键和原值。请按文本导入 CSV，公式前缀已保护。统计和覆盖为全部同口径规则，明细按所选条件导出。\n"
                    "以原报文的业务键、两侧各自源行及同口径规则配对。重键或空键逐条保留。命中数按规则计，同一记录可命中多条。\n"
                    "同值仅指全部规则引用列的送测原值一致。原报文按报文合同另行比较，可能包含换算、容差或未比列。XML 源行为记录序号。\n"
                    "字段 JSON 的 left、right 是列名，values 是两侧原值。空字符串代表该列为空，null 代表无对应的已测记录。\n"
                    "对侧缺失、未触发、例外、跳过与范围外不构成通过。命中分布不能直接证明报错方、调整动机或修复结论。\n"
                ).encode(),
            )
            package.json(
                "manifest.json", dict(format="regpilot.quality-twins.v1", files=list(package.manifest))
            )
        size = handle.tell()
        handle.seek(0)
        return handover.Download(handle, size, "quality-twins-" + info["run"][:8] + ".zip")
    except Exception:
        handle.close()
        raise

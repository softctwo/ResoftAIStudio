"""Internal report register for offline scheduling, review and handover."""

from __future__ import annotations
import io
from . import folio_plan, handover, mapping_excel, scope_plan as plan


def _file(raw, name):
    return handover.Download(io.BytesIO(raw), len(raw), name + ".xlsx", folio_plan.XL)


def template():
    return _file(plan.template(), "RegPilot-Report-Register")


def snapshot(board):
    status = [
        [
            "报告日",
            "制度",
            "编号",
            "报表或接口",
            "机构或口径",
            "负责人",
            "计划完成日",
            "状态",
            "已齐环节",
            "适用环节",
            "逾期",
            *plan.STAGES.values(),
            "最新经办",
            "最新变更时间",
            "范围起始版",
            "事件摘要",
        ]
    ]
    gaps = [["制度", "编号", "机构或口径", "负责人", "环节", "状态", "说明"]]
    for row in board.data.values():
        cells = []
        for k, v in plan.STAGES.items():
            c = row["cells"].get(k)
            cells.append(c["state"] if c else "不适用")
            if not c or c["state"] == "已关联":
                continue
            gaps.append(
                [
                    row["regime"],
                    row["code"],
                    row["unit"],
                    row["owner"],
                    v,
                    c["state"],
                    c.get("problem", "") or "请补充当前报告期的可验证依据",
                ]
            )
        status.append(
            [
                board.period,
                row["regime"],
                row["code"],
                row["title"],
                row["unit"],
                row["owner"],
                row["due"],
                row["state"],
                str(row["done"]),
                str(len(row["stages"])),
                "是" if row["late"] else "否",
                *cells,
                row["actor"],
                handover._when(row["updated"]) if row["updated"] else "",
                str(row["since"]),
                row["seal"],
            ]
        )
        if row["ready"] and row["state"] != "已核验":
            gaps.append(
                [
                    row["regime"],
                    row["code"],
                    row["unit"],
                    row["owner"],
                    "独立复核",
                    row["state"],
                    "请复核已关联依据或处理退回意见",
                ]
            )
    summary = board.totals()["summary"]
    scope = board.current
    sheets = [
        plan.sheet(scope["rows"]),
        dict(name="核验进度", freeze="D2", headerRow=1, rows=status),
        dict(name="缺口与提示", freeze="D2", headerRow=1, widths=[18, 18, 20, 18, 20, 16, 68], rows=gaps),
        dict(
            name="使用说明",
            headerRow=1,
            widths=[24, 100],
            rows=[
                ["内部清单", "仅限本项目授权人员，不得作为报送文件"],
                ["报告日", board.period],
                ["清单版本", f"V{scope['version']}"],
                ["统计日", board.today],
                ["范围依据", scope["note"]],
                ["范围 SHA-256", scope["digest"]],
                ["核验快照 SHA-256", board.digest()],
                ["逐表核验", f"{summary.get('已核验', 0)} / {summary['total']}"],
                [
                    "导入范围",
                    "仅编辑报表范围页，修改后在项目中预览差异。其他工作表不会作为证据或复核意见导入。",
                ],
                ["核验条件", "适用环节全部有有效成果，必要说明已补充，独立复核完成。以项目中最新状态为准。"],
            ],
        ),
    ]
    return _file(
        mapping_excel.write_workbook(sheets), f"RegPilot-Register-{board.period}-V{scope['version']}"
    )

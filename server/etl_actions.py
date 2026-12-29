"""Turn compile diagnostics into an interview checklist without weakening any execution gates."""

from __future__ import annotations


def checklist(problems, indexes, target_row, target_exists, scene_row):
    groups = {}
    for item in problems:
        sheet, line = item["sheet"], item["rowNo"]
        reason, tip = item["message"], item["suggestion"]
        level = item["severity"]
        field = item.get("field", "")
        mapping = indexes.get(line) if sheet == "字段映射" else None
        role = "实施开发"
        affected = line if mapping else None
        if field == "drift":
            role = "数据提供方"
            tip = "与项目资产中该系统当前版核对来源，查看原始检查明细和影响范围。"
        elif target_exists and reason in ("缺少目标表", "目标表不是有效标识符", "未连接有效的目标表和字段"):
            role = "产品设计"
            sheet, line = "目标表目录", target_row
            reason, tip = "核实目标表物理名", "与产品库表清单核对目标表名和所属库，补充后重新检查。"
        elif sheet == "目标字段" or field in ("targetField", "targetType", "required", "key"):
            role = "产品设计"
            if mapping:
                sheet, line = "目标字段", mapping["target"]
            if reason == "条件必填尚未验证" or reason.startswith("条件必填"):
                role = "业务分析"
            elif reason.startswith("缺少字段映射 ·"):
                reason = "补录未映射的目标字段"
                role = "实施开发"
        elif mapping and (field == "sourceType" or reason in ("源字段缺少类型", "源字段未登记")):
            if not mapping["source"]:
                if not mapping["complete"]:
                    # An unassigned mapping needs an interview first. Preserve raw diagnostics in the appendix.
                    role = "业务分析"
                    reason, tip = "补充取数信息", "确认源系统、物理表、字段与加工逻辑。常量和置空需明确说明。"
                else:
                    role = "数据提供方"
                    reason, tip = "核实源端元数据", "按源系统、物理表和字段名登记准确类型、精度和单位。"
            else:
                role = "数据提供方"
                sheet, line = "源字段目录", mapping["source"]
                if reason in ("源字段缺少类型", "缺少字段类型，按推断类型造数"):
                    reason, tip = "核实源端元数据", "对照客户数据字典确认物理类型、长度、精度和单位。"
        elif mapping and reason in ("缺少源表", "缺少源字段", "缺少加工逻辑"):
            role = "业务分析"
            reason, tip = "补充取数信息", "确认源系统、物理表、字段与加工逻辑。常量和置空需明确说明。"
        elif sheet == "取数场景" or reason == "未声明目标主键":
            role = "业务分析"
            if reason == "过滤条件需核实":
                tip = "确认主表取数范围，改写为受支持的精确条件。"
            if reason == "未声明目标主键":
                sheet, line = "取数场景", scene_row
        elif sheet == "码值转换":
            role = "业务分析"
        key = (sheet, reason, role)
        grp = groups.setdefault(
            key,
            dict(
                sheet=sheet,
                message=reason,
                role=role,
                severity=level,
                suggestion=tip,
                rows=set(),
                affected=set(),
                count=0,
            ),
        )
        grp["count"] += 1
        if level == "error":
            grp["severity"] = "error"
        grp["rows"].add(line)
        if affected:
            grp["affected"].add(affected)
    result = []
    for item in groups.values():
        rows = sorted(item["rows"])
        result.append(item | dict(rows=rows, rowNo=rows[0], affected=len(item["affected"])))
    return sorted(
        result,
        key=lambda g: (
            g["severity"] != "error",
            g["sheet"] != "目标表目录",
            -g["affected"],
            g["rowNo"],
            g["message"],
        ),
    )


def ranges(rows):
    if not rows:
        return ""
    parts = []
    start = last = rows[0]
    for i in rows[1:]:
        if i != last + 1:
            parts.append(str(start) if start == last else f"{start}–{last}")
            start = i
        last = i
    parts.append(str(start) if start == last else f"{start}–{last}")
    return "、".join(parts)

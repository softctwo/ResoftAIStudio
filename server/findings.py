"""Turn deterministic analysis evidence into one work item per detected problem.

Task persistence calls collect before discarding the worker's private _findingData.
A separate path handles saved reports created before row evidence was available.
"""

from __future__ import annotations

import html
import re

_SUPPORTED = {"test", "compliance", "compare", "cross", "detail", "cause", "etl"}


def _item(title, evidence, category="数据问题", priority="中"):
    name = " ".join(title.split())[:140]
    return dict(title=name, evidence=evidence.strip()[:4000], category=category, priority=priority)


def _text(columns, row):
    return "\n".join(f"{key}　{value}" for key, value in zip(columns, row))


def _section(result, title):
    return next((s for s in result.get("sections", []) if s.get("title") == title), {})


def _audit(kind, entries):
    default = "高" if kind == "compliance" else "中"
    for item in entries:
        rule = item["rule"]
        level = rule.get("severity", "").strip()
        priority = level if level in ("高", "中", "低") else default
        for index, account, value, expected in item["rows"]:
            yield _item(
                f"{rule['id']} · 第 {index} 条 · {rule['field']} · {rule['message']}",
                _text(
                    [
                        "数据序号",
                        "账户标识",
                        "规则编号",
                        "字段",
                        "实际值",
                        "核验要求",
                        "规则说明",
                        "依据",
                        "规则级别",
                    ],
                    [
                        index,
                        account,
                        rule["id"],
                        rule["field"],
                        value,
                        expected,
                        rule["message"],
                        rule.get("reference") or "—",
                        level or "—",
                    ],
                ),
                priority=priority,
            )


def _etl(entries):
    for entry in entries:
        check = entry["check"]
        target = f"{check['targetTable']}.{check['targetField']}"
        for index, value, reason in entry["rows"]:
            yield _item(
                f"{target} · 第 {index} 条 · {reason}",
                _text(
                    ["目标字段", "工作表", "映射行", "合成记录序号", "转换", "实际值", "校验结果"],
                    [target, check["sheet"], check["rowNo"], index, check["transform"], value, reason],
                ),
                "实施问题",
                "高",
            )


def _comparison(kind, result):
    groups = _section(result, "分组追踪")
    config = _section(result, "比对口径")
    settings = "\n".join(f"{role}　{left} / {right}" for left, right, role in config.get("rows", []))
    for row in groups.get("rows", []):
        key, status = row[:2]
        if status in ("一致", "容差内"):
            continue
        category = "口径问题" if kind == "cross" or status == "口径待确认" else "数据问题"
        yield _item(
            f"{key} · {status}",
            _text(groups["columns"], row) + "\n" + settings,
            category,
            "高" if kind == "cross" or status.startswith("仅") else "中",
        )


def _differences(result):
    trace = _section(result, "差异追踪")
    singles = _section(result, "单边记录")
    by_line = {(r[1], r[2]): _text(singles["columns"], r) for r in singles.get("rows", [])}
    for row in trace.get("rows", []):
        key, new_index, old_index, field = row[:4]
        signal = row[7]
        evidence = _text(trace["columns"], row)
        if field == "整条记录":
            evidence += "\n" + by_line.get(("初始化", new_index), by_line.get(("历史报送", old_index), ""))
        priority = "高" if field in ("整条记录", "balance") else "中"
        yield _item(f"{key} · {field} · {signal}", evidence, priority=priority)


def _legacy_rows(result):
    """Old UI rows were capped at 100. The bundled Markdown carries the whole table."""
    rows = result.get("rows", [])
    if len(rows) < 100:
        return rows
    content = result.get("content", "")
    table = []
    for line in content.splitlines():
        if line.startswith("| ") and line.endswith(" |"):
            values = line[2:-2].split(" | ")
            table.append([html.unescape(re.sub(r"\\([\\|\[\]])", r"\1", v)) for v in values])
        elif table:
            break
    return table[2:] if len(table) > len(rows) + 2 else rows


def _legacy(kind, result):
    """Backfill only recorded evidence. Do not invent missing account identifiers."""
    columns = result.get("columns", [])
    if kind == "etl" and result.get("verification"):
        for check in result["verification"]:
            if check.get("failed"):
                yield _item(
                    f"{check.get('targetField', 'ETL')} · {check.get('reason', '校验失败')}",
                    _text(check.keys(), check.values()),
                    "实施问题",
                    "高",
                )
        return
    if kind in ("test", "compliance"):
        section = _section(result, "异常明细")
        if section.get("rows") and len(section["rows"]) == section["total"]:
            for row in section["rows"]:
                priority = row[1] if row[1] in ("低", "中", "高") else "高" if kind == "compliance" else "中"
                yield _item(
                    f"{row[0]} · 第 {row[2]} 条 · {row[4]}",
                    _text(section["columns"], row),
                    priority=priority,
                )
            return
        positions = {}
        for line in result.get("content", "").splitlines():
            match = re.fullmatch(r"- (.+) 异常记录序号　([0-9, ]+)", line)
            if match:
                positions[html.unescape(re.sub(r"\\([\\|\[\]])", r"\1", match[1]))] = match[2].split(", ")
        for row in result.get("rows", []):
            if len(row) < 4 or row[3] != "异常":
                continue
            for index in positions.get(row[0], ["未保留"]):
                yield _item(
                    f"{row[0]} · 数据序号 {index} · {row[1]}",
                    f"数据序号　{index}\n" + _text(columns, row),
                    priority="高" if kind == "compliance" else "中",
                )
        return
    for row in _legacy_rows(result):
        if not row:
            continue
        if kind in ("compare", "cross") and row[-1] in ("一致", "容差内"):
            continue
        if kind == "etl" and row[-1] == "通过":
            continue
        category = {"etl": "实施问题", "cross": "口径问题"}.get(kind, "数据问题")
        yield _item(" · ".join(str(x) for x in row[:2]), _text(columns, row), category)


def collect(kind, result) -> list[dict]:
    if kind in ("test", "compliance") and result.get("conditionGaps"):
        evidence = result.get("_findingData")
        cases = list(_audit(kind, evidence) if evidence is not None else _legacy(kind, result))
        for c in result["conditionGaps"]:
            examples = "、".join(map(str, c["examples"])) or "无"
            cases.append(
                _item(
                    f"{c['id']} · {c['field']} · 核对触发范围",
                    f"条件 {c['condition']}，实际触发 {c['triggered']} 条，未触发 {c['inactive']} 条，符合例外 {c.get('exempt', 0)} 条，值待核 {c['unknown']} 条。待核数据序号示例 {examples}。请检查码表、空值与样本范围后复测。",
                    "实施问题",
                )
            )
        return cases
    if kind not in _SUPPORTED or not result.get("issues"):
        return []
    if kind in ("test", "compliance") and result.get("_findingData"):
        return list(_audit(kind, result["_findingData"]))
    if kind == "etl" and result.get("extract"):
        return [
            _item(
                f"{origin} · {field} · {reason}",
                f"源表联调拦截 {count} 项。首个源行 {line}。请在联调记录中查看同组全部证据。",
                "实施问题" if reason in ("没有符合条件的记录", "字符转换存在方言差异") else "数据问题",
                "高",
            )
            for origin, field, reason, count, line in result["rows"]
        ]
    if kind == "etl" and result.get("_findingData"):
        return list(_etl(result["_findingData"]))
    if kind in ("compare", "cross") and _section(result, "分组追踪"):
        return list(_comparison(kind, result))
    if kind in ("detail", "cause") and _section(result, "差异追踪"):
        return list(_differences(result))
    return list(_legacy(kind, result))

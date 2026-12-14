"""Audit wide Mapping sheets before benchmarking. Never merge rows or send them to a predictor."""

from __future__ import annotations

import argparse
from collections import defaultdict
import os
import re

from server import blueprint, mapping_excel
from .mapping_lab import benchmark, reference
from .mapping_lab.workbook import tab


def unbound(names, row, seen):
    """Return every populated source group. An adjacent field is only a review hint."""
    offsets = [i for i, name in enumerate(names) if name.startswith("过滤条件")] or [0]
    for group, start in enumerate(offsets, 1):
        end = offsets[group] if group < len(offsets) else len(names)
        cells = {
            re.sub(r"\.\d+$", "", name): value.strip()
            for j, (name, value) in enumerate(zip(names, row))
            if j < offsets[0] or start <= j < end
        }

        def get(*keys):
            return next((cells[k] for k in keys if k in cells), "")

        origin = [
            get("源系统"),
            get("表英文名称", "主源表", "源表"),
            get("字段英文名称", "主源字段", "源字段", "source"),
        ]
        rule = get("加工逻辑", "映射类型", "transform")
        if not any([*origin, rule]):
            continue
        pairs, note = reference.refs(*origin)
        if not note:
            note = "含未收录列" if any(k not in seen for k in pairs) else "已在来源定义中"
        yield [str(group), *origin, rule, note]


def target_merges(sheet, index, names):
    """Only XLSX carries merge evidence. A range is not permission to fill a missing field."""
    targets = {"字段名称", "中文名称", "目标字段", "目标字段代码", "目标字段名称", "target"}
    columns = {i for i, name in enumerate(names, 1) if name in targets}
    result = defaultdict(list)
    refs = sheet.get("merges", [])
    for ref, (first, left, last, right) in zip(refs, mapping_excel._merge_ranges(refs), strict=True):
        if first <= index + 1 or first == last or not any(left <= c <= right for c in columns):
            continue
        for n in range(first + 1, last + 1):
            result[n].append(ref)
    return result


def inventory(sheet, target, seen, orphans, issues):
    name = sheet["name"]
    lines = sheet["rows"]
    if target is None:
        role = "目录补充表名" if name == "接口目录" else "未识别为目标页"
        return [name, role, "", "", len(lines), "", "", "", "", "", "", ""]
    index, names = blueprint._head(sheet)
    merges = target_merges(sheet, index, names)
    anchored = {}
    disputed = len(issues)
    present = 0
    for group in target["groups"]:
        for fid, item in group["rows"].items():
            line = item["line"]
            if not line:
                continue
            info = target["fields"][fid]
            anchored[line] = info["field"] or info["name"]
            present += int(item["present"])
            reason = item["sourceNote"] or ("列前缀未显式声明" if item["implicitAlias"] else "")
            if reason:
                issues.append(
                    [
                        name,
                        line,
                        group["index"],
                        anchored[line],
                        *item["rawSource"],
                        reason,
                        item["status"],
                        "",
                        "",
                    ]
                )
    missing = 0
    for line, row in enumerate(lines[index + 1 :], index + 2):
        if line in anchored or not any(v.strip() for v in row):
            continue
        missing += 1
        found = list(unbound(names, row, seen))
        if not found:
            serial = [k for k, v in enumerate(row) if v.strip()]
            only_number = len(serial) == 1 and names[serial[0]] in ("序号", "编号")
            found = [["", "", "", "", "", "仅留编号" if only_number else "其他非空行"]]
        for part in found:
            orphans.append(
                [name, line, anchored.get(line - 1, ""), *part, "、".join(merges.get(line, [])), "", ""]
            )
    return [
        name,
        "可对照" if reference.labeled(target) else "无明确对照",
        target["table"],
        index + 1,
        len(lines),
        len(anchored),
        len(target["groups"]),
        present,
        missing,
        len(issues) - disputed,
        "",
        "",
    ]


def definitions(catalog):
    titles = defaultdict(set)
    for key, evidence in catalog.items():
        titles[key[:2]].update(reference.ident(e[1]) for e in evidence if e[1])
    for source in reference.sources(catalog):
        key = tuple(source[k] for k in ("system", "table", "field"))
        evidence = catalog[key]
        missing = []
        conflicts = []
        for name, column, n in (
            ("表中文名", "label", 1),
            ("中文名", "name", 2),
            ("类型", "type", 3),
        ):
            choices = titles[key[:2]] if n == 1 else {reference.ident(e[n]) for e in evidence if e[n]}
            if len(choices) > 1:
                missing.append(name + "冲突")
                options = " / ".join(sorted(choices))
                conflicts.append(name + "  " + (options[:512] + "…" if len(options) > 512 else options))
            elif not source[column]:
                missing.append(name + ("未识别" if choices else "缺失"))
        if not source["key"]:
            missing.append("主键未知")
        yield [
            *key,
            source["label"],
            source["name"],
            source["type"],
            len({e[0] for e in evidence}),
            "、".join(missing),
            "\n".join(conflicts),
            "",
            "",
        ]


def pages(title, headings, rows, widths):
    size = 20_000
    for start in range(0, max(1, len(rows)), size):
        name = title if not start else f"{title}-{start // size + 1}"
        yield tab(name, headings, rows[start : start + size], widths, "C2")


def inspect(raw):
    corpus = reference.prepare(raw)
    if corpus["standard"]:
        raise ValueError("输入预检适用于按目标表分组的原始宽表，请勿传入标准化工作簿")
    targets = {t["title"]: t for t in corpus["answers"].values()}
    catalog = corpus["catalog"]
    orphans, issues = [], []
    rows = [inventory(s, targets.get(s["name"]), catalog, orphans, issues) for s in raw["sheets"]]
    return [
        tab(
            "页签清点",
            "页签 识别结果 目标表 表头行 总行数 目标字段数 原取数组 有内容项 未挂接行数 来源待核项 复核人 复核结论",
            rows,
            [32, 20, 28, 10, 11, 13, 12, 13, 15, 15, 15, 38],
            "C2",
        ),
        *pages(
            "未挂接原行",
            "页签 原行 上行目标仅供核查 原组 源系统 源表 源字段 加工逻辑 核查提示 目标列合并范围 复核人 复核结论",
            orphans,
            [32, 10, 26, 10, 20, 32, 30, 40, 24, 23, 15, 38],
        ),
        *pages(
            "待核来源",
            "页签 原行 原组 目标字段 源系统 源表 源字段 核查提示 原解析结果 复核人 复核结论",
            issues,
            [32, 10, 10, 27, 20, 32, 30, 26, 22, 15, 38],
        ),
        *pages(
            "来源定义",
            "源系统 源表 源字段 表中文名 中文名 类型 涉及目标表数 需补充或确认 冲突候选摘要 复核人 复核结论",
            list(definitions(catalog)),
            [20, 32, 30, 26, 26, 20, 17, 44, 52, 15, 38],
        ),
    ]


def generate(path, out):
    raw, _ = reference.read(path)
    content = mapping_excel.write_workbook(inspect(raw))
    result = benchmark.private_dir(out) / "Mapping-输入预检.xlsx"
    fd = os.open(result, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(content)
    return result


def main():
    parser = argparse.ArgumentParser(description="宽表输入预检，仅生成项目内部核查工作簿，不做预测或计分")
    parser.add_argument("mapping", help="原始宽表 XLSX、CSV 或 CSV 页签目录")
    parser.add_argument("--out", required=True, help="尚不存在的私有目录")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        generate(args.mapping, args.out)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print("已生成 Mapping-输入预检.xlsx。包含原始字段，请在授权项目内复核，勿将预检结果传给预测器。")


if __name__ == "__main__":
    main()

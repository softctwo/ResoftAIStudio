"""质量、勾稽、报文与项目材料的可配置体量上限。作者：张彦龙。"""

from __future__ import annotations

import os

MIB = 1024 * 1024
# 默认覆盖千万行合成批次；现场可用环境变量下调或上调。
DEFAULT_MATERIAL_BYTES = 4 * 1024 * MIB
DEFAULT_MATERIAL_ROWS = 20_000_000
DEFAULT_QUALITY_FINDINGS = 20_000_000
DEFAULT_CROSS_INPUT = 20_000_000
DEFAULT_CROSS_KEYS = 2_000_000
DEFAULT_CROSS_CHECKS = 20_000_000
DEFAULT_CROSS_VALUES = 80_000_000
DEFAULT_WIRE_MARKS = 20_000_000
# 宽表默认覆盖 2048 列；现场可用环境变量下调或上调。
DEFAULT_TABLE_FIELDS = 2048
DEFAULT_SCENE_FIELDS = 2048
DEFAULT_MATERIAL_COLS = 2048
DEFAULT_XLSX_COLS = 2048
ABS_COLS = 16384
# SQLite 单表和单次结果集最多 2000 列。导入和预览可以更宽，执行前必须拦住。
SQLITE_MAX_COLUMNS = 2000


def _positive(name, default, lo, hi):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} 须为正整数") from exc
    if not lo <= value <= hi:
        raise ValueError(f"{name} 须在 {lo} 至 {hi} 之间")
    return value


def material_bytes():
    return _positive("RESOFT_MATERIAL_MAX_BYTES", DEFAULT_MATERIAL_BYTES, MIB, 64 * 1024 * MIB)


def material_rows():
    return _positive("RESOFT_MATERIAL_MAX_ROWS", DEFAULT_MATERIAL_ROWS, 1, 100_000_000)


def quality_findings():
    return _positive("RESOFT_QUALITY_MAX_FINDINGS", DEFAULT_QUALITY_FINDINGS, 1, 100_000_000)


def cross_input():
    return _positive("RESOFT_CROSS_MAX_INPUT", DEFAULT_CROSS_INPUT, 1, 100_000_000)


def cross_keys():
    return _positive("RESOFT_CROSS_MAX_KEYS", DEFAULT_CROSS_KEYS, 1, 20_000_000)


def cross_checks():
    return _positive("RESOFT_CROSS_MAX_CHECKS", DEFAULT_CROSS_CHECKS, 1, 100_000_000)


def cross_values():
    return _positive("RESOFT_CROSS_MAX_VALUES", DEFAULT_CROSS_VALUES, 1, 400_000_000)


def wire_marks():
    return _positive("RESOFT_WIRE_MAX_MARKS", DEFAULT_WIRE_MARKS, 1, 100_000_000)


def table_fields():
    return _positive("RESOFT_TABLE_MAX_FIELDS", DEFAULT_TABLE_FIELDS, 2, ABS_COLS)


def scene_fields():
    return _positive("RESOFT_SCENE_MAX_FIELDS", DEFAULT_SCENE_FIELDS, 2, ABS_COLS)


def material_cols():
    return _positive("RESOFT_MATERIAL_MAX_COLS", DEFAULT_MATERIAL_COLS, 2, ABS_COLS)


def sqlite_columns():
    return SQLITE_MAX_COLUMNS


def xlsx_cols():
    """Excel 列上限。优先 RESOFT_XLSX_MAX_COLS，兼容旧名 REGPILOT_XLSX_MAX_COLS。"""
    if os.environ.get("RESOFT_XLSX_MAX_COLS", "").strip():
        return _positive("RESOFT_XLSX_MAX_COLS", DEFAULT_XLSX_COLS, 1, ABS_COLS)
    if os.environ.get("REGPILOT_XLSX_MAX_COLS", "").strip():
        return _positive("REGPILOT_XLSX_MAX_COLS", DEFAULT_XLSX_COLS, 1, ABS_COLS)
    return DEFAULT_XLSX_COLS


def page_cap(items, size=25):
    """按条目上限折算可翻页数，避免查看入口仍停在旧的百万级页码。"""
    count = int(items)
    width = int(size)
    if count < 1 or width < 1:
        return 1
    return max(1, (count + width - 1) // width)


def snapshot():
    """供界面读取当前进程生效的体量上限。"""
    return dict(
        materialBytes=material_bytes(),
        materialRows=material_rows(),
        qualityFindings=quality_findings(),
        crossInput=cross_input(),
        crossKeys=cross_keys(),
        crossChecks=cross_checks(),
        crossValues=cross_values(),
        wireMarks=wire_marks(),
        tableFields=table_fields(),
        sceneFields=scene_fields(),
        materialCols=material_cols(),
        xlsxCols=xlsx_cols(),
    )

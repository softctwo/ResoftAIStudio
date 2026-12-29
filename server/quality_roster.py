"""Check an explicit joint population. Independent dimensions do not imply a Cartesian product."""

from __future__ import annotations

from collections import Counter
from hashlib import sha256

from .etl_runtime import dump
from .materials import MAX_RECORDS as MAX_ROWS

LIMIT = 2000
STATUS = {"ok": "符合", "absent": "未出现", "short": "行数不足", "over": "行数超出"}
OUTSIDE = 16


def valid_code(value):
    return (
        isinstance(value, str)
        and bool(value)
        and len(value) <= 64
        and value.strip() == value
        and value.isprintable()
    )


def normalize(raw, headers, date_field, fixed):
    if not isinstance(raw, dict) or set(raw) != {"basis", "fields", "entries"}:
        raise ValueError("请提供完整的应报组合清单、字段和核对依据")
    basis = raw["basis"]
    if not isinstance(basis, str) or not 4 <= len(basis.strip()) <= 240 or not basis.isprintable():
        raise ValueError("请填写 4 至 240 字的应报组合清单依据，如已确认的清单名称与版本")
    fields = raw["fields"]
    if (
        not isinstance(fields, list)
        or len(fields) not in (2, 3)
        or any(not isinstance(k, str) or not k or k == date_field or k not in headers for k in fields)
        or len(set(fields)) != len(fields)
    ):
        raise ValueError("应报组合需指定 2 至 3 个不同的代码字段，不可与报告日重复，请核实材料表头")
    if "应报行数" in fields:
        raise ValueError("应报行数为清单末列保留名称，不可用作组合代码字段")
    rows = raw["entries"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= LIMIT:
        raise ValueError(f"请填写 1 至 {LIMIT} 行应报组合")
    seen = {}
    entries = []
    minimum = 0
    for pos, item in enumerate(rows, 1):
        label = f"应报组合第 {pos} 项"
        if not isinstance(item, dict) or set(item) - {"codes", "expected"}:
            raise ValueError(label + " 无效")
        codes = item.get("codes")
        expected = item.get("expected")
        if not isinstance(codes, list) or len(codes) != len(fields) or not all(valid_code(c) for c in codes):
            raise ValueError(label + " 需与字段数量一致，代码限 64 字，不能留空或含首尾空格")
        if expected is not None:
            if not fixed:
                raise ValueError("指定应报行数须绑定固定报告日。跨期发文版本只核对组合是否出现")
            if type(expected) is not int or not 0 <= expected <= MAX_ROWS:
                raise ValueError(label + f" 应报行数须为 0 至 {MAX_ROWS} 的整数，或留空要求至少 1 行")
        minimum += expected if expected is not None else 1
        key = tuple(codes)
        if key in seen:
            raise ValueError(f"{label} 与第 {seen[key]} 项重复，请核对清单")
        seen[key] = pos
        entries.append(dict(codes=codes, expected=expected))
    if not 1 <= minimum <= MAX_ROWS:
        raise ValueError(f"清单合计至少应报 1 行，且最低参检行数不得超过 {MAX_ROWS} 行")
    return dict(basis=basis.strip(), fields=fields, entries=entries)


def describe(spec):
    exact = sum(e["expected"] is not None for e in spec["entries"])
    return [
        ("应报组合", f"{' × '.join(spec['fields'])} · {len(spec['entries'])} 项 · 其中指定行数 {exact} 项"),
        ("清单依据", spec["basis"]),
        ("核对要求", "清单内各组合均须有记录，以指定行数优先，含指定零笔。清单外记录按范围核对方式处理。"),
        ("清单 SHA-256", sha256(dump(spec).encode()).hexdigest()),
    ]


class Roster:
    def __init__(self, headers, spec):
        self.spec = spec
        self.indices = [headers.index(k) for k in spec["fields"]]
        self.counts = Counter({tuple(x["codes"]): 0 for x in spec["entries"]})

    def check(self, cells, same_day):
        key = tuple(cells[i] for i in self.indices)
        for i, cell in enumerate(key):
            if not valid_code(cell):
                return 0, self.spec["fields"][i] + " 为空、过长或含首尾空格等异常字符"
        if key not in self.counts:
            return OUTSIDE, ""
        if same_day:
            self.counts[key] += 1
        return 0, ""

    def report(self, blocks):
        counts = []
        totals = dict.fromkeys(STATUS, 0)
        for item in self.spec["entries"]:
            expected = item["expected"]
            n = self.counts[tuple(item["codes"])]
            if (expected is None and n) or expected == n:
                state = "ok"
            elif not n:
                state = "absent"
            elif n < expected:
                state = "short"
            else:
                state = "over"
            counts.append(dict(rows=n, state=state))
            totals[state] += 1
        for key, label in list(STATUS.items())[1:]:
            if totals[key]:
                blocks.append(f"应报组合有 {totals[key]} 项{label}，请核实源材料与确认清单")
        return dict(totals=totals, counts=counts)


def coverage_sheet(header, name, columns, rows, widths):
    # Reconciliation keys are exact text. Narrative formatting collapses distinct "A B" and "A  B".
    tab = header(name, columns, [], widths)
    tab["rows"].extend([[str(cell) for cell in row] for row in rows])
    return tab


def sheet(header, spec, report=None):
    columns = [f"维度 {i} · {k}" for i, k in enumerate(spec["fields"], 1)] + ["应报行数"]
    widths = [26] * len(spec["fields"]) + [18]
    rows = []
    if report:
        columns += ["实际参检行数", "核对结果"]
        widths += [18, 16]
    for i, item in enumerate(spec["entries"]):
        row = [*item["codes"], item["expected"] if item["expected"] is not None else "至少 1"]
        if report:
            result = report["counts"][i]
            row += [result["rows"], STATUS[result["state"]]]
        rows.append(row)
    return coverage_sheet(header, "应报组合", columns, rows, widths)


def example():
    """A deterministic exercise workbook so a renamed copy remains a practice material."""
    from io import BytesIO
    from zipfile import ZipFile, ZipInfo
    from . import handover, mapping_excel

    sheet = handover._sheet
    fields = ["合同号", "报告日", "机构号", "币种", "余额"]
    target = [
        ["A01", "20261130", "0001", "CNY", "180.50"],
        ["A02", "20261130", "0001", "CNY", "130.40"],
        ["A03", "20261130", "0001", "USD", "72.00"],
        ["A04", "20261130", "0002", "USD", "250.00"],
        ["A05", "20261130", "0002", "USD", "830.00"],
    ]
    before = [row[:] for row in target]
    before[3][4] = ""
    swapped = [row[:] for row in before]
    swapped[1][3], swapped[3][3] = swapped[3][3], swapped[1][3]
    tabs = [
        sheet(
            "使用说明",
            ["合成演练", "操作与预期"],
            [
                ["场景", "两家机构、两种币种。总量和各单列数量都正确，机构下的币种笔数却有偏差。"],
                ["送测约定", "2026-11-30 余额明细。合成应报清单 R1 已核定，含一项零笔。用文本存储代码。"],
                ["开始", "数据测试 → 新建单表测试。上传未另存的本工作簿，选择工作表「首次取数」。"],
                ["范围", "整份核对，日期字段选报告日，格式 YYYYMMDD。填写 2026-11-30。"],
                ["清单", "按应报组合核对。填写依据「合成应报清单 R1」。粘贴「应报组合」A1:C5，含表头。"],
                ["规则", "选合同号做业务键。添加一条规则，字段余额，检查项必填。"],
                ["第一次预检", "预检显示两项行数不足、两项超出。核实 A02 和 A04 币种。不进入明细规则测试。"],
                ["初测", "回上一步重新选材，换成「范围修正」，保留原口径。启动后检出 A04 余额未填写。"],
                ["复测", "发起复测，从项目材料选本文件「余额修正」。核实 A04 修复及同键覆盖，再确认关闭。"],
                [
                    "使用限制",
                    "演练文件仅用于独立练习项目。修改或另存会改变文件摘要，无法保证自动识别合成材料。",
                ],
            ],
            [22, 103],
        ),
        sheet(
            "应报组合",
            ["机构号", "币种", "应报行数"],
            [
                ["0001", "CNY", 2],
                ["0001", "USD", 1],
                ["0002", "CNY", 0],
                ["0002", "USD", 2],
            ],
            [21, 20, 20],
        ),
        *[
            sheet(name, fields, rows, [18, 20, 18, 16, 18])
            for name, rows in (("首次取数", swapped), ("范围修正", before), ("余额修正", target))
        ],
    ]
    output = BytesIO()
    with ZipFile(BytesIO(mapping_excel.write_workbook(tabs))) as book, ZipFile(output, "w") as normalized:
        for filename in book.namelist():
            info = ZipInfo(filename)
            info.create_system = 3
            normalized.writestr(info, book.read(filename))
    return output.getvalue()

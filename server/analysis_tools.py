"""Bounded local tools for the implementation agent.

Templates contain fictional exercises. Inputs are inert data. No Python, SQL or
regular expression from a user or model is evaluated as a program.
"""

from __future__ import annotations

import csv
import datetime
import io
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from decimal import Decimal
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=None)
def _sample(filename):
    return (Path(__file__).parent / "samples" / filename).read_text(encoding="utf-8").strip()


def templates() -> dict:
    """A fresh set of editor fields. The same CSV format is used across tools."""

    def field(key, label, value, help_text):
        return dict(key=key, label=label, value=value, help=help_text)

    mapping = field(
        "mapping",
        "IT-Mapping 字段映射",
        _sample("mapping.csv"),
        "CSV · 源字段、目标字段、转换、源类型。支持 COPY、TRIM、UPPER、LOWER、CENTS（分转元）、DATE8（日期转换），源类型为 TEXT 或 INTEGER。",
    )
    data = field(
        "data",
        "G01 初始化明细",
        _sample("initial.csv"),
        "CSV · 每行一条明细。可使用 ETL 造数结果，balance 单位为元。",
    )
    history = field(
        "history",
        "历史报送明细",
        _sample("history.csv"),
        "CSV · 选用同一报告日的已报版本作为基准，字段名与初始化数据一致。",
    )
    keys = field(
        "keys",
        "明细主键",
        "account_id",
        "主键须非空且唯一。组合主键用英文逗号分隔。",
    )
    rule_help = (
        "CSV · 编号、字段、检查、参数、说明。支持 required、unique、money、nonnegative、date、"
        "enum（选项用 | 分隔）、is（固定值）、equal（另一字段名）。"
    )
    return {
        "policy": [
            field(
                "document",
                "监管发文原文",
                _sample("policy.txt"),
                "粘贴纯文本，建议每条单独一行。默认文本为虚构演练稿。",
            )
        ],
        "metadata": [
            field(
                "dictionary",
                "源系统数据字典",
                _sample("dictionary.csv"),
                "CSV · 源字段、源类型、业务含义、是否可空（是或否）。",
            ),
            mapping.copy(),
        ],
        "etl": [
            mapping.copy(),
            field("count", "造数行数", "24", "输入 1 到 500 的整数。使用独立的内存数据库。"),
        ],
        "test": [data.copy(), field("rules", "测试规则", _sample("test.csv"), rule_help)],
        "compare": [
            data.copy(),
            history.copy(),
            field(
                "dimensions",
                "报表汇总维度",
                "org_code,item_code,currency",
                "按这些字段分组汇总 balance。不同币种应分组核对。",
            ),
        ],
        "detail": [data.copy(), history.copy(), keys.copy()],
        "cause": [data.copy(), history.copy(), keys.copy(), mapping.copy()],
        "compliance": [
            data.copy(),
            field("rules", "合规检查清单", _sample("compliance.csv"), rule_help),
        ],
        "cross": [
            {**data, "label": "1104 · G01 明细"},
            field(
                "east",
                "EAST · 口径对齐明细",
                _sample("east.csv"),
                "CSV · 按相同代码和单位提供 EAST 数据，balance 单位为元。",
            ),
            field(
                "dimensions",
                "跨制度关联维度",
                "as_of,org_code,item_code,currency",
                "按维度分组汇总 balance。请保留报告日与币种，防止跨期或跨币种抵销。",
            ),
        ],
    }


def _table(text, name, required=(), max_rows=1500):
    """Read a small spreadsheet without type inference (preserves leading zeroes)."""
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff"), newline=""), strict=True)
    try:
        fields = [s.strip() for s in next(reader, [])]
        if not fields or len(fields) > 32 or any(not k or len(k) > 64 for k in fields):
            raise ValueError(f"{name} 需要 1 到 32 个非空列名，每列名不超过 64 个字符")
        if len(set(fields)) != len(fields):
            raise ValueError(f"{name} 包含重复列名")
        missing = [k for k in required if k not in fields]
        if missing:
            raise ValueError(f"{name} 缺少列 {', '.join(missing)}")
        rows = []
        for values in reader:
            if not values:
                continue
            if len(rows) >= max_rows:
                raise ValueError(f"{name} 最多支持 {max_rows} 行")
            if len(values) != len(fields):
                raise ValueError(f"{name} 第 {reader.line_num} 行与表头列数不符")
            if any(len(v) > 256 for v in values):
                raise ValueError(f"{name} 第 {reader.line_num} 行含超过 256 个字符的单元格")
            rows.append(dict(zip(fields, values)))
    except csv.Error as exc:
        raise ValueError(f"{name} 第 {reader.line_num} 行 CSV 格式错误") from exc
    if not rows:
        raise ValueError(f"{name} 只有表头，缺少数据")
    return rows


def _md(value):
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace("\n", " ")
        .replace("\r", " ")
    )


def _report(kind, title, summary, metrics, columns, rows, steps, issues=0, note=""):
    metrics = [{"label": label, "value": str(value)} for label, value in metrics]
    rows = [[str(cell) for cell in row] for row in rows]

    def line(values):
        return "| " + " | ".join(map(_md, values)) + " |"

    body = [
        f"# {title}",
        "",
        summary,
        "",
        *[f"- {m['label']}　{_md(m['value'])}" for m in metrics],
        "",
        line(columns),
        line(["---"] * len(columns)),
        *[line(row) for row in rows],
        "",
        note,
        "",
        "> 仅针对本批输入和给定规则。默认材料为虚构样例，提交前须由业务人员复核。",
    ]
    if len(rows) > 100:
        summary += f" 预览前 100 条，共 {len(rows)} 条，完整明细见下载文件。"
    return dict(
        summary=summary,
        metrics=metrics,
        columns=columns,
        rows=rows[:100],
        content="\n".join(body),
        filename=f"{kind}.md",
        steps=steps,
        issues=issues,
    )


# Signals for extracting implementation work from source passages. A match is
# intentionally presented as a suggestion, never as an authoritative ruling.
_SIGNALS = [
    ("适用范围", r"适用|覆盖|范围|生效|施行", "核对适用机构、起始批次和存量数据范围"),
    ("字段约束", r"标识|字段|唯一|必填|非空|不得为空", "更新字段字典，增加非空和唯一性测试"),
    ("金额口径", r"金额|余额|小数|币种|单位|折算|汇率", "核实币种、换算单位及小数精度"),
    ("制度勾稽", r"核对|勾稽|一致|跨制度|比对", "按同一报告日和关联维度核对汇总值"),
    ("时限与交付", r"截止|日前|提交|完成|报送时间|时限", "落实交付物、负责人和复核日期"),
    ("变更影响", r"修订|调整|新增|废止|取消|变更", "定位受影响报表、数据映射和回归用例"),
]
_DATE = re.compile(r"[0-9]{4}\s*[-年/]\s*[0-9]{1,2}\s*[-月/]\s*[0-9]{1,2}\s*日?")


def _policy(params):
    document = params["document"]
    if len(document) > 50000:
        raise ValueError("请分批解读，每批最多 50000 个字符")
    rows = []
    dates = set()
    topics = set()
    for num, line in enumerate(document.splitlines(), 1):
        for block in re.split(r"(?<=[。！？；])", line):
            text = block.strip()
            if not text:
                continue
            matches = [
                (topic, suggestion) for topic, pattern, suggestion in _SIGNALS if re.search(pattern, text)
            ]
            topics.update(t for t, _ in matches)
            found = [re.sub(r"\s+", "", d) for d in _DATE.findall(text)]
            dates.update(found)
            rows.append(
                [
                    f"第 {num} 行",
                    "、".join(t for t, _ in matches) or "待研判",
                    text,
                    "、".join(found) or "—",
                    "。".join(s for _, s in matches) or "人工确认业务范围和实施要求",
                ]
            )
            if len(rows) > 500:
                raise ValueError("每批最多解析 500 个条款片段，请分批处理")
    if not rows:
        raise ValueError("发文正文不能为空")
    review = sum(r[1] == "待研判" for r in rows)
    return _report(
        "policy",
        "监管发文实施解读",
        f"按原文定位 {len(rows)} 个片段，识别 {len(topics)} 类实施主题。日期及建议需结合正式文件复核。",
        [("条款片段", len(rows)), ("实施主题", len(topics)), ("日期线索", len(dates))],
        ["原文位置", "主题", "条款原文", "日期线索", "实施建议"],
        rows,
        ["按行和句号定位原文", "提取规则关键词与日期", "生成带原文位置的实施建议"],
        review,
        "主题来自关键词匹配，同一条可命中多类主题。待研判项须人工补充。",
    )


_TRANSFORMS = {
    "COPY": "原值映射",
    "UPPER": "大写标准化",
    "LOWER": "小写标准化",
    "TRIM": "去除首尾空格",
    "CENTS": "分转元",
    "DATE8": "日期格式化",
}


def _mapping(text):
    rows = _table(text, "IT-Mapping", ("source", "target", "transform", "type"), 24)
    targets = set()
    sources = {}
    for line, m in enumerate(rows, 2):
        for key in ("source", "target"):
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,47}", m[key]):
                raise ValueError(f"IT-Mapping 第 {line} 行字段名仅支持字母、数字和下划线，且不能以数字开头")
        m["type"] = m["type"].upper()
        m["transform"] = m["transform"].upper()
        if m["type"] not in ("TEXT", "INTEGER") or m["transform"] not in _TRANSFORMS:
            raise ValueError(f"IT-Mapping 第 {line} 行的源类型或转换不支持")
        if m["transform"] != "COPY":
            expected = "INTEGER" if m["transform"] == "CENTS" else "TEXT"
            if m["type"] != expected:
                raise ValueError(f"IT-Mapping 第 {line} 行的 {m['transform']} 需要 {expected} 源类型")
        target, source = m["target"].lower(), m["source"].lower()
        if target in targets:
            raise ValueError(f"目标字段 {m['target']} 重复")
        targets.add(target)
        old = sources.setdefault(source, (m["source"], m["type"]))
        if old != (m["source"], m["type"]):
            raise ValueError(f"源字段 {m['source']} 的大小写或类型不一致")
    return rows


def _metadata(params):
    source = _table(params["dictionary"], "数据字典", ("field", "type", "label", "nullable"))
    dictionary = {}
    for item in source:
        name = item["field"]
        if not name or name in dictionary:
            raise ValueError("字典字段名不能为空或重复")
        if item["nullable"] not in ("是", "否"):
            raise ValueError(f"{name} 的 nullable 请填写是或否")
        dictionary[name] = item
    mapping = _mapping(params["mapping"])
    rows = []
    matches = 0
    issues = 0
    for m in mapping:
        record = dictionary.get(m["source"], {})
        risks = []
        if record:
            matches += 1
            if record["type"].upper() != m["type"]:
                risks.append(f"类型不符，应核实 {m['type']}")
            if record["nullable"] == "是":
                risks.append("源字段可空，需确认缺省处理")
            if not record["label"].strip():
                risks.append("缺少业务定义")
        else:
            risks.append("字典缺失，需补录")
        issues += bool(risks)
        rows.append(
            [
                m["target"],
                m["source"],
                record.get("label", "—"),
                record.get("type", "—"),
                _TRANSFORMS[m["transform"]],
                "，".join(risks) or "匹配",
            ]
        )
    return _report(
        "metadata",
        "元数据业务分析",
        f"{len(mapping)} 个目标字段中有 {matches} 个可追溯至数据字典，{issues} 个需要业务确认。",
        [("目标字段", len(mapping)), ("字典命中", matches), ("待确认", issues)],
        ["目标字段", "源字段", "业务含义", "源类型", "转换口径", "核查意见"],
        rows,
        ["读取源字段及业务含义", "建立源到目标的字段血缘", "核对类型、可空性及定义"],
        issues,
    )


def _synthetic(field, index):
    if field["type"] == "INTEGER":
        # Include zero, whole-yuan and sub-yuan cases in the first batch.
        return {1: 0, 2: 9, 3: 500}.get(index, (index * 86753) % 83521271)
    if field["transform"] == "DATE8":
        return "20261130"
    return {
        "account_id": f" AC{index:04} " if field["transform"] == "TRIM" else f"AC{index:04}",
        "org_code": f"010{(index - 1) % 3 + 1}",
        "item_code": f"a0{index % 2 + 1}",
        "currency": "usd" if index % 4 == 0 else "cny",
        "as_of": "2026-11-30",
    }.get(field["target"], f"V{index:04}")


def _expression(m):
    # Column identifiers were checked against the strict _mapping grammar.
    col = f'"{m["source"]}"'
    op = m["transform"]
    if op == "COPY":
        return col
    if op == "CENTS":
        # Integer arithmetic avoids binary floating-point drift.
        return (
            f"CASE WHEN {col} IS NULL THEN NULL ELSE "
            f"printf('%s%d.%02d', CASE WHEN {col}<0 THEN '-' ELSE '' END, "
            f"abs({col}/100), abs({col}%100)) END"
        )
    if op == "DATE8":
        return f"substr({col},1,4) || '-' || substr({col},5,2) || '-' || substr({col},7,2)"
    return f"{op}({col})"


def _expected(m, value):
    """Independent reference implementation for validating actual SQLite output."""
    op = m["transform"]
    if op == "CENTS":
        return f"{Decimal(value) / 100:.2f}"
    if op == "DATE8":
        return datetime.datetime.strptime(value, "%Y%m%d").date().isoformat()
    if op == "TRIM":
        return value.strip(" ")
    if op == "UPPER":
        return value.upper()
    if op == "LOWER":
        return value.lower()
    return value


def _etl(params):
    mapping = _mapping(params["mapping"])
    raw = params["count"].strip()
    if not re.fullmatch(r"[0-9]{1,3}", raw) or not 1 <= int(raw) <= 500:
        raise ValueError("造数行数须为 1 到 500 的整数")
    count = int(raw)
    src = {}
    for m in mapping:
        # A date-formatted source may be reused by other mappings.
        if m["source"] not in src or m["transform"] == "DATE8":
            src[m["source"]] = m
    examples = [{s: _synthetic(m, i) for s, m in src.items()} for i in range(1, count + 1)]
    schema = ", ".join(f'"{k}" {m["type"]}' for k, m in src.items())
    projections = ",\n  ".join(f'{_expression(m)} AS "{m["target"]}"' for m in mapping)
    ddl = f"CREATE TEMP TABLE src_ledger ({schema});"
    transfer = f"CREATE TEMP TABLE g01_detail AS\nSELECT\n  {projections}\nFROM src_ledger;"
    insert = "INSERT INTO src_ledger VALUES "
    query = "SELECT * FROM g01_detail;"
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute(ddl)
        db.executemany(
            insert + "(" + ",".join("?" for _ in src) + ");", [tuple(row.values()) for row in examples]
        )
        db.execute(transfer)
        actual = db.execute(query).fetchall()
        # Quote actual generated fixtures for a self-contained replayable artifact.
        literals = ", ".join(f'quote("{k}")' for k in src)
        values = db.execute(f"SELECT {literals} FROM src_ledger").fetchall()
    expected = [tuple(_expected(m, row[m["source"]]) for m in mapping) for row in examples]
    if len(actual) != len(expected):
        raise ValueError("沙箱校验失败，源表与目标表行数不符")
    mismatches = sum(a != b for a, b in zip(actual, expected))
    cols = [m["target"] for m in mapping]
    result = _report(
        "etl",
        "ETL 造数验证",
        f"SQLite 沙箱已执行 {len(cols)} 项字段转换，逐行核验 {count} 条合成数据，{mismatches} 条不一致。",
        [("映射字段", len(cols)), ("合成记录", count), ("验证通过", count - mismatches)],
        cols + ["校验"],
        [list(a) + ["通过" if a == b else "不一致"] for a, b in zip(actual, expected)],
        [
            "校验映射类型和转换白名单",
            "生成临时源表与合成数据",
            "在独立 SQLite 内存库执行转换",
            "用独立计算结果逐行复核",
        ],
        mismatches,
    )
    sql = [
        "-- G01 合成数据验证脚本。请在空白 SQLite 会话中运行。",
        "BEGIN;",
        ddl,
        insert + "\n" + ",\n".join("(" + ", ".join(row) + ")" for row in values) + ";",
        transfer,
        query,
        "COMMIT;",
    ]
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(cols)
    writer.writerows(actual)
    result.update(content="\n\n".join(sql), filename="g01_sandbox.sql", generatedData=stream.getvalue())
    if count > 100:
        result["summary"] = result["summary"].replace("完整明细见下载文件", "下载 SQL 可重现全部记录")
    return result


_MONEY = re.compile(r"-?[0-9]{1,16}(?:\.[0-9]{1,2})?")


def _violates(record, rule, counts):
    check = rule["check"]
    value = record[rule["field"]]
    arg = rule["arg"]
    if check == "required":
        return not value.strip()
    if check == "unique":
        return counts[value] != 1
    if check == "money":
        return not _MONEY.fullmatch(value)
    if check == "nonnegative":
        return not _MONEY.fullmatch(value) or Decimal(value) < 0
    if check == "date":
        try:
            return datetime.date.fromisoformat(value).isoformat() != value
        except ValueError:
            return True
    if check == "enum":
        return value not in arg.split("|")
    if check == "is":
        return value != arg
    if check == "equal":
        return value != record[arg]
    raise ValueError(f"不支持的检查项 {check}")


def _check(params, compliance):
    data = _table(params["data"], "待检查数据")
    rules = _table(params["rules"], "规则表", ("id", "field", "check", "arg", "message"), 48)
    if len({r["id"] for r in rules}) != len(rules):
        raise ValueError("规则编号重复")
    results = []
    failures = set()
    failed_rules = 0
    details = []
    for rule in rules:
        field, check, arg = rule["field"], rule["check"], rule["arg"]
        if not rule["id"].strip() or not rule["message"].strip():
            raise ValueError("规则编号和说明不能为空")
        if field not in data[0] or (check == "equal" and arg not in data[0]):
            raise ValueError(f"规则 {rule['id']} 引用的字段不存在")
        if check in ("enum", "is", "equal"):
            if not arg or (check == "enum" and "" in arg.split("|")):
                raise ValueError(f"规则 {rule['id']} 缺少有效的检查参数")
        elif arg:
            raise ValueError(f"规则 {rule['id']} 不应填写参数")
        counts = Counter(r[field] for r in data) if check == "unique" else None
        bad = [i for i, row in enumerate(data) if _violates(row, rule, counts)]
        failed_rules += bool(bad)
        failures.update(bad)
        if bad:
            details.append(f"- {_md(rule['id'])} 异常记录序号　" + ", ".join(str(i + 1) for i in bad))
        examples = [data[i].get("account_id") or f"记录 {i + 1}" for i in bad[:3]]
        results.append(
            [
                rule["id"],
                field,
                rule["message"],
                "异常" if bad else "通过",
                len(bad),
                "、".join(examples) or "—",
            ]
        )
    title = "监管数据合规分析" if compliance else "监管数据测试"
    note = "## 异常定位\n\n记录序号从第一条数据开始，不计表头。\n\n" + "\n".join(details) if details else ""
    if compliance:
        note += "\n\n仅校验输入的检查清单，无法据此认定满足全部监管要求。"
    return _report(
        "compliance" if compliance else "test",
        title,
        f"核验 {len(data)} 条明细，{len(rules)} 条规则中 {failed_rules} 条未通过，涉及 {len(failures)} 条明细。",
        [
            ("检查明细", len(data)),
            ("规则通过", f"{len(rules) - failed_rules}/{len(rules)}"),
            ("异常明细", len(failures)),
        ],
        ["规则编号", "字段", "检查内容", "结论", "异常数", "样例定位"],
        results,
        ["核对检查清单及字段引用", "逐条执行校验", "按记录去重并输出异常定位"],
        len(failures),
        note,
    )


def _keys(text):
    fields = [key.strip() for key in text.split(",")]
    if not all(fields) or len(set(fields)) != len(fields) or len(fields) > 8:
        raise ValueError("请提供 1 到 8 个不重复的关联字段，使用英文逗号分隔")
    return fields


def _key(row, fields, name, i):
    parts = tuple(row[k] for k in fields)
    if not all(part.strip() for part in parts):
        raise ValueError(f"{name} 第 {i} 条记录缺少关联字段值")
    if sum(map(len, parts)) > 128:
        raise ValueError(f"{name} 第 {i} 条记录的组合键超过 128 个字符")
    return parts


def _aggregate(text, dimensions, name):
    data = _table(text, name, [*dimensions, "balance"])
    totals = defaultdict(Decimal)
    for i, row in enumerate(data, 1):
        key = _key(row, dimensions, name, i)
        amount = row["balance"]
        if not _MONEY.fullmatch(amount):
            raise ValueError(f"{name} 第 {i} 条记录的 balance 不是有效元金额，最多 16 位整数和 2 位小数")
        totals[key] += Decimal(amount)
    return totals


def _compare(params, cross):
    dimensions = _keys(params["dimensions"])
    if "balance" in dimensions:
        raise ValueError("balance 是汇总指标，不能作为分组维度")
    left, right = ("1104", "EAST") if cross else ("初始化", "历史报送")
    a = _aggregate(params["data"], dimensions, left)
    b = _aggregate(params["east" if cross else "history"], dimensions, right)
    rows = []
    issues = 0
    for key in sorted(set(a) | set(b)):
        delta = a.get(key, Decimal(0)) - b.get(key, Decimal(0))
        if key not in b:
            status = f"仅{left}"
        elif key not in a:
            status = f"仅{right}"
        else:
            status = "金额差异" if delta else "一致"
        issues += status != "一致"
        rows.append(
            [
                " / ".join(key),
                f"{a[key]:,.2f}" if key in a else "—",
                f"{b[key]:,.2f}" if key in b else "—",
                f"{delta:,.2f}",
                status,
            ]
        )
    rows.sort(key=lambda r: r[-1] == "一致")
    return _report(
        "cross" if cross else "compare",
        "跨监管制度校验" if cross else "报表初始化与历史报送比对",
        f"{left}与{right}按 {len(dimensions)} 个维度核对，共 {len(rows)} 组，发现 {issues} 组差异。",
        [("汇总分组", len(rows)), ("一致分组", len(rows) - issues), ("差异分组", issues)],
        [" / ".join(dimensions), f"{left}余额", f"{right}余额", "差额（元）", "结论"],
        rows,
        ["核对分组字段和余额精度", "按维度分别汇总两侧金额", "全量关联并标注单边缺失与差额"],
        issues,
        f"差额按{left}减{right}计算。单边缺失时仅在计算差额时将其视为零，仍列为差异。",
    )


def _index(data, fields, name):
    result = {}
    for i, row in enumerate(data, 1):
        key = _key(row, fields, name, i)
        if key in result:
            raise ValueError(f"{name} 第 {i} 条记录的主键重复，请配置能唯一标识记录的组合主键")
        result[key] = row
    return result


def _diagnosis(field, new, old):
    """Evidence-based hypotheses, not a claim that a root cause is confirmed."""
    if field is None:
        return ("仅初始化存在" if new else "仅历史存在", "核对批次、抽取条件和关联键")
    if not new.strip() or not old.strip():
        return ("单边空值", "核查源字段缺失和默认值处理")
    if new.strip().upper() == old.strip().upper():
        return ("空格或大小写不同", "核对 TRIM 与大小写转换顺序")
    if field == "balance":
        if not _MONEY.fullmatch(new) or not _MONEY.fullmatch(old):
            return ("余额格式异常", "核查数值类型、小数精度和原始金额")
        x, y = Decimal(new), Decimal(old)
        if x == -y:
            return ("金额等额反向", "核对借贷方向和余额符号转换")
        for factor in (100, 10000):
            if x == y * factor or y == x * factor:
                return (f"金额相差 {factor} 倍", "核查分、元、万元及换算次数")
        return ("金额差异", "核对源账余额和日终快照时点")
    if field == "as_of":
        return ("报告日不一致", "检查数据分区与业务日期参数")
    if field in ("org_code", "item_code", "currency"):
        return ("分类编码变化", "核对代码表、映射生效日期和源值")
    return ("字段取值不一致", "回查源记录和目标转换逻辑")


def _same(field, a, b):
    if field == "balance" and _MONEY.fullmatch(a) and _MONEY.fullmatch(b):
        return Decimal(a) == Decimal(b)
    return a == b


def _details(params, cause):
    fields = _keys(params["keys"])
    data = _table(params["data"], "初始化", fields)
    history = _table(params["history"], "历史报送", fields)
    if set(data[0]) != set(history[0]):
        raise ValueError("两份明细的列名不一致，请先对齐字段")
    a = _index(data, fields, "初始化")
    b = _index(history, fields, "历史报送")
    mappings = {m["target"]: m for m in _mapping(params["mapping"])} if cause else {}
    rows = []
    affected = set()
    for key in sorted(set(a) | set(b)):
        if key in a and key in b:
            changes = [
                (f, a[key][f], b[key][f])
                for f in data[0]
                if f not in fields and not _same(f, a[key][f], b[key][f])
            ]
        else:
            changes = [(None, "存在" if key in a else "", "存在" if key in b else "")]
        for field, new, old in changes:
            if len(rows) >= 2000:
                raise ValueError("明细差异超过 2000 条，请按机构或批次分开核查")
            affected.add(key)
            position = " / ".join(key)
            if cause:
                mapping = mappings.get(field)
                link = (
                    f"{mapping['source']} → {field} ({mapping['transform']})"
                    if mapping
                    else field or "整条记录"
                )
                signal, advice = _diagnosis(field, new, old)
                rows.append([position, link, f"{old or '∅'} → {new or '∅'}", signal, advice])
            else:
                status = "字段变更" if field else ("新增" if new else "缺失")
                rows.append([position, field or "整条记录", new or "∅", old or "∅", status])
    total = len(set(a) | set(b))
    key_title = " / ".join(fields)
    return _report(
        "cause" if cause else "detail",
        "数据问题归因分析" if cause else "明细数据比对",
        f"核对 {total} 个主键，{len(affected)} 个有变化，共 {len(rows)} 处差异。"
        + ("归因线索需回查源数据确认。" if cause else ""),
        [("核对主键", total), ("涉及主键", len(affected)), ("差异项", len(rows))],
        [key_title, "字段血缘", "历史 → 初始化", "差异特征", "核查建议"]
        if cause
        else [key_title, "差异字段", "初始化值", "历史值", "变化类型"],
        rows,
        [
            "验证两侧主键唯一性",
            "全量关联并逐字段比对",
            "结合映射及差异特征提出核查建议" if cause else "区分新增、缺失与字段变更",
        ],
        len(rows),
        "∅ 表示空值或记录不存在。balance 按金额比对，其他字段逐字符比对。",
    )


_TOOLS = {
    "policy": _policy,
    "metadata": _metadata,
    "etl": _etl,
    "test": lambda p: _check(p, False),
    "compliance": lambda p: _check(p, True),
    "compare": lambda p: _compare(p, False),
    "cross": lambda p: _compare(p, True),
    "detail": lambda p: _details(p, False),
    "cause": lambda p: _details(p, True),
}


def run(kind: str, payload: dict, context: dict | None = None) -> dict:
    """Run a deterministic tool; context is reserved for the orchestration layer."""
    if not isinstance(kind, str) or kind not in _TOOLS:
        raise ValueError("不支持的分析任务")
    if not isinstance(payload, dict):
        raise ValueError("任务参数须为对象")
    params = {}
    for field in templates()[kind]:
        value = payload.get(field["key"], field["value"])
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"请填写{field['label']}")
        if len(value) > 200000 or "\x00" in value or re.search(r"[\ud800-\udfff]", value):
            raise ValueError(f"{field['label']} 含无效字符或超过 200000 个字符")
        params[field["key"]] = value
    return _TOOLS[kind](params)

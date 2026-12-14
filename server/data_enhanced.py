"""Structured evidence for regulatory tests, reconciliation and field-level investigation.

All checks use a closed vocabulary. Identifiers and values are looked up as data.
No expressions or regexes supplied by the workbook are executed.
"""

from __future__ import annotations

import datetime
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
from . import rule_conditions, rule_order, rule_exclusions

MONEY = re.compile(r"-?[0-9]{1,16}(?:\.[0-9]{1,2})?")
_NUMBER = re.compile(r"-?[0-9]{1,18}(?:\.[0-9]{1,8})?")
_MAX_EVIDENCE = 2000


def section(title, columns, rows, total=None):
    values = [[str(cell) for cell in row] for row in rows]
    return dict(title=title, columns=columns, rows=values, total=len(values) if total is None else total)


def attach(report, escape, sections):
    """Use the same data for screen drilldowns and the downloadable review report."""
    report["sections"] = sections

    def line(values):
        return "| " + " | ".join(escape(v) for v in values) + " |"

    parts = [report["content"]]
    for part in sections:
        n = len(part["rows"])
        parts.extend(["", f"## {part['title']}（{part['total']}）", ""])
        if n < part["total"]:
            note = f"逐项展示前 {n} 条，全部异常记录序号见上方异常定位。"
            parts += [note, ""]
            report["summary"] += " " + note
        if n:
            parts.extend([line(part["columns"]), line(["---"] * len(part["columns"]))])
            parts.extend(line(row) for row in part["rows"])
        else:
            parts.append("未发现相关记录。")
    report["content"] = "\n".join(parts)
    return report


def _calendar(value, compact=False):
    if not re.fullmatch(r"[0-9]{8}" if compact else r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return None
    try:
        return datetime.datetime.strptime(value, "%Y%m%d" if compact else "%Y-%m-%d").date()
    except ValueError:
        return None


def _rule(rule, data):
    """Compile a rule once. Return a predicate and row-specific expected-value text."""
    field, check, arg = rule["field"], rule["check"], rule["arg"]
    label = f"规则 {rule['id']}"
    headers = data[0] if data else None
    if not rule["id"].strip() or not rule["message"].strip():
        raise ValueError("规则编号和说明不能为空")

    def verify_fields(names):
        if any(not name or name != name.strip() or len(name) > 64 for name in names):
            raise ValueError(f"{label} 字段名应为 1 至 64 字符，首尾不可含空格")
        if headers is not None and any(name not in headers for name in names):
            raise ValueError(f"{label} 引用的字段不存在")
        if len(set(names)) != len(names) or len(names) > 8:
            raise ValueError(f"{label} 必须使用不超过 8 个不重复字段")

    verify_fields([field])
    plain = {
        "required": "字段不可为空",
        "blank": "该字段禁填，仅允许空串。空格、0 和占位符均为有值",
        "unique": "每个值只出现一次",
        "money": "整数最多 16 位，小数最多 2 位",
        "nonnegative": "金额不小于 0",
        "date": "有效日期 YYYY-MM-DD",
        "date8": "有效日期 YYYYMMDD",
    }
    if check in plain:
        if arg:
            raise ValueError(f"{label} 不应填写参数")
    elif not arg.strip() or any(not part.strip() for part in arg.split("|")):
        raise ValueError(f"{label} 缺少有效的检查参数")

    if check in ("unique", "unique_with"):
        fields = [field] + (arg.split("|") if check == "unique_with" else [])
        verify_fields(fields)
        keys = [tuple(record[k] for k in fields) for record in data]
        counts = Counter(keys)
        return lambda i, r: (
            counts[keys[i]] == 1,
            f"{' + '.join(fields)} 应唯一，实际出现 {counts[keys[i]]} 次",
        )
    if check == "blank":
        return lambda i, r: (r[field] == "", plain[check])
    if check == "required":
        return lambda i, r: (bool(r[field].strip()), plain[check])
    if check in ("money", "nonnegative"):
        return lambda i, r: (
            bool(MONEY.fullmatch(r[field])) and (check == "money" or Decimal(r[field]) >= 0),
            plain[check],
        )
    if check in ("date", "date8"):
        return lambda i, r: (_calendar(r[field], check == "date8") is not None, plain[check])
    if check == "enum":
        options = set(arg.split("|"))
        return lambda i, r: (r[field] in options, f"允许 {arg}")
    if check == "is":
        return lambda i, r: (r[field] == arg, f"等于 {arg}")
    if check in rule_order.OPERATIONS:
        verify_fields([field, arg])
        return rule_order.predicate(field, check, arg)
    if check in ("equal", "not_after"):
        verify_fields([arg])
        if check == "equal":
            return lambda i, r: (r[field] == r[arg], f"等于 {arg} 的值 {r[arg] or '∅'}")

        def chronological(i, r):
            start, end = _calendar(r[field]), _calendar(r[arg])
            return bool(start and end and start <= end), f"有效日期，不晚于 {arg} 的值 {r[arg] or '∅'}"

        return chronological
    if check in rule_conditions.COMPOUND:
        verify_fields(rule_conditions.dependencies(rule))
        trigger = rule_conditions.condition(rule)
        if check == "blank_when":
            return lambda i, r: (
                trigger(r) != rule_conditions.APPLIES or r[field] == "",
                f"符合 {arg} 且不属例外时禁填，仅允许空串。空格、0 和占位符均为有值",
            )
        return lambda i, r: (
            trigger(r) != rule_conditions.APPLIES or bool(r[field].strip()),
            f"符合 {arg} 的适用范围且不属例外时必填",
        )
    if check == "required_if":
        other, sep, expected = arg.partition("=")
        if not sep or not expected.strip() or "=" in expected:
            raise ValueError(f"{label} 需要 字段=值 条件")
        verify_fields([other])
        rule_conditions.condition(rule)
        return lambda i, r: (
            r[other] != expected or bool(r[field].strip()),
            f"{other} 等于 {expected} 时必填",
        )
    if check == "length":
        if not re.fullmatch("[1-9][0-9]{0,4}", arg):
            raise ValueError(f"{label} 最大长度应为正整数")
        limit = int(arg)
        return lambda i, r: (len(r[field]) <= limit, f"最多 {limit} 个字符，实际 {len(r[field])} 个")
    if check == "decimal":
        match = re.fullmatch(r"([1-9][0-9]?)\|([0-9]|[1-9][0-9]?)", arg)
        if not match:
            raise ValueError(f"{label} 精度和小数位请用 | 分隔，例如 18|2")
        precision, scale = map(int, match.groups())
        if precision > 38 or scale > precision:
            raise ValueError(f"{label} 总位数应为 1 至 38，小数位不得超过总位数")
        number = re.compile(r"-?([0-9]+)(?:\.([0-9]+))?")
        explanation = f"应符合 DECIMAL({precision},{scale})，不接受科学计数或舍入"

        def exact(i, row):
            parts = number.fullmatch(row[field])
            return bool(
                parts and len(parts[1].lstrip("0")) <= precision - scale and len(parts[2] or "") <= scale
            ), explanation

        return exact
    if check == "range":
        bounds = arg.split("|")
        if len(bounds) != 2 or not all(_NUMBER.fullmatch(x) for x in bounds):
            raise ValueError(f"{label} 区间需要两个数字，下限和上限用 | 分隔")
        lower, upper = map(Decimal, bounds)
        if lower > upper:
            raise ValueError(f"{label} 区间下限不可大于上限")
        return lambda i, r: (
            bool(_NUMBER.fullmatch(r[field])) and lower <= Decimal(r[field]) <= upper,
            f"范围 {lower} 至 {upper}，含端点",
        )
    if check == "sum":
        parts = arg.split("|")
        verify_fields(parts)
        if field in parts or len(parts) < 2:
            raise ValueError(f"{label} 请填写至少两个分项字段，不可包含合计字段")

        def sum_check(i, r):
            if not all(MONEY.fullmatch(r[k]) for k in [field, *parts]):
                return False, "合计和分项均须为有效金额"
            expected = sum(Decimal(r[k]) for k in parts)
            return Decimal(r[field]) == expected, f"{' + '.join(parts)} 应为 {expected:.2f}"

        return sum_check
    raise ValueError(f"不支持的检查项 {check}")


def validate_rules(rules, data=()):
    """Publishers can validate syntax and arguments before the project supplies a dataset."""
    if len({r["id"].strip() for r in rules}) != len(rules):
        raise ValueError("规则编号重复")
    checks = [_rule(rule, data) for rule in rules]
    rule_exclusions.check(rules)
    return checks


def audit(data, rules):
    results, details, summary, problems = [], [], [], []
    failures = set()
    finding_data = []
    total = failed_rules = 0
    scope = rule_conditions.Coverage(rules, list(data[0]))
    for rule, test in zip(rules, validate_rules(rules, data)):
        severity = rule.get("severity", "").strip() or "待核查"
        reference = rule.get("reference", "").strip() or "—"
        field = rule["field"]
        bad = []
        evidence = []
        trigger = rule_conditions.condition(rule)
        for i, row in enumerate(data):
            if trigger and scope.skip(rule["id"], trigger, row, i + 1):
                continue
            passed, expected = test(i, row)
            if passed:
                continue
            bad.append(i)
            evidence.append([i + 1, row.get("account_id") or "—", row[field] or "∅", expected])
            total += 1
            if len(problems) < _MAX_EVIDENCE:
                problems.append(
                    [
                        rule["id"],
                        severity,
                        i + 1,
                        row.get("account_id") or "—",
                        field,
                        row[field] or "∅",
                        expected,
                    ]
                )
        failures.update(bad)
        if bad:
            failed_rules += 1
            finding_data.append(dict(rule=rule, rows=evidence))
            details.append((rule["id"], ", ".join(str(i + 1) for i in bad)))
        examples = [data[i].get("account_id") or f"记录 {i + 1}" for i in bad[:3]]
        condition = scope.stats.get(rule["id"])
        checked = condition["triggered"] if condition else len(data)
        pending = not checked or (condition and condition["unknown"])
        results.append(
            [
                rule["id"],
                field,
                rule["message"],
                "异常" if bad else "待核" if pending else "通过",
                len(bad),
                "、".join(examples) or "—",
            ]
        )
        summary.append(
            [
                rule["id"],
                severity,
                field,
                rule["check"],
                rule["arg"] or "—",
                checked,
                len(bad),
                "待核" if pending else f"{(checked - len(bad)) / checked:.2%}",
                reference,
            ]
        )
    sections = [
        section(
            "异常明细",
            ["规则编号", "级别", "数据序号", "账户标识", "字段", "实际值", "核验要求"],
            problems,
            total,
        ),
        section(
            "规则执行统计",
            ["规则编号", "级别", "字段", "检查项", "参数", "核验数", "异常数", "通过率", "依据"],
            summary,
        ),
    ]
    if scope.stats:
        sections.append(
            section(
                "条件覆盖",
                ["规则编号", "字段", "条件", "实际触发", "未触发", "符合例外", "触发值待核", "待核示例序号"],
                [
                    [
                        v["id"],
                        v["field"],
                        v["condition"],
                        v["triggered"],
                        v["inactive"],
                        v["exempt"],
                        v["unknown"],
                        "、".join(map(str, v["examples"])) or "—",
                    ]
                    for v in scope.stats.values()
                ],
            )
        )
    gaps = [v for v in scope.stats.values() if v["unknown"] or not v["triggered"]]
    return results, details, failed_rules, len(failures), sections, finding_data, gaps


def _pair(text):
    parts = [s.strip() for s in text.split("=")]
    if not all(parts) or len(parts) > 2:
        raise ValueError("请填写同名字段或 左侧字段=右侧字段")
    return parts[0], parts[-1]


_UNITS = {
    "元": (MONEY, Decimal("1")),
    "分": (re.compile(r"-?[0-9]{1,18}"), Decimal("0.01")),
    "万元": (re.compile(r"-?[0-9]{1,12}(?:\.[0-9]{1,6})?"), Decimal("10000")),
}


def _measure(spec):
    name, sep, unit = spec.replace("：", ":").partition(":")
    name, unit = name.strip(), unit.strip() if sep else "元"
    if not name or unit not in _UNITS:
        raise ValueError("请在金额字段后标注 元、分 或 万元，例如 balance:元=amt:分")
    return name, unit


def reconciliation_config(params):
    pairs = [_pair(x) for x in params["dimensions"].split(",")]
    if len(pairs) > 8 or any(len({pair[i] for pair in pairs}) != len(pairs) for i in (0, 1)):
        raise ValueError("请提供 1 到 8 个不重复的关联字段，使用英文逗号分隔")
    amount = _pair(params.get("amount", "balance"))
    measures = [_measure(side) for side in amount]
    for i, (name, unit) in enumerate(measures):
        if name in [pair[i] for pair in pairs]:
            raise ValueError(f"{name} 是汇总指标，不能作为分组维度")
    value = params.get("tolerance", "0.00").strip()
    if not MONEY.fullmatch(value) or Decimal(value) < 0:
        raise ValueError("容差须为非负金额，单位元，最多两位小数")
    return pairs, measures, Decimal(value)


@dataclass
class _Ledger:
    dimensions: list
    amount: str
    unit: str
    name: str
    members: dict
    totals: dict


def ledger(data, dimensions, measure, name, key_fn):
    amount, unit = measure
    pattern, factor = _UNITS[unit]
    for field in [*dimensions, amount]:
        if field not in data[0]:
            raise ValueError(f"{name} 缺少列 {field}")
    members = defaultdict(list)
    totals = defaultdict(Decimal)
    for i, row in enumerate(data, 1):
        key = key_fn(row, dimensions, name, i)
        if not pattern.fullmatch(row[amount]):
            raise ValueError(f"{name} 第 {i} 条记录的 {amount} 不是有效{unit}金额，请检查整数位数和分位精度")
        value = Decimal(row[amount]) * factor
        totals[key] += value
        members[key].append((i, row, value))
    return _Ledger(dimensions, amount, unit, name, members, totals)


def reconcile(a, b, tolerance):
    """Keep missing groups visible, including zero-valued groups. Never net currencies."""
    rows, groups, records = [], [], []
    counts = Counter()
    observations = 0
    keys = sorted(set(a.totals) | set(b.totals))
    for key in keys:
        x, y = a.totals.get(key), b.totals.get(key)
        delta = (x or Decimal(0)) - (y or Decimal(0))
        label = " / ".join(key)
        if x is None or y is None:
            status = "仅" + (a.name if y is None else b.name)
        elif not delta:
            status = "一致"
        else:
            status = "容差内" if abs(delta) <= tolerance else "金额差异"
        left = a.members.get(key, [])
        right = b.members.get(key, [])
        notices = []
        for column, description in [("as_of", "报告日"), ("currency", "币种")]:
            if column not in a.dimensions and column not in b.dimensions:
                values = {r[column] for _, r, _ in left + right if column in r}
                if len(values) > 1:
                    if column == "currency":
                        raise ValueError("同一分组包含多种币种，请将 currency 加入分组维度，避免跨币种抵销")
                    notices.append(f"{description}混合，建议加入维度")
        if notices:
            observations += 1
            if status in ("一致", "容差内"):
                status = "口径待确认"
        counts[status] += 1
        left_value = f"{x:,.2f}" if x is not None else "—"
        right_value = f"{y:,.2f}" if y is not None else "—"
        rows.append([label, left_value, right_value, f"{delta:,.2f}", status])
        ratio = "—" if x is None or y is None or y == 0 else f"{delta / abs(y):.2%}"
        groups.append(
            [
                label,
                status,
                len(left),
                len(right),
                left_value,
                right_value,
                f"{delta:,.2f}",
                ratio,
                "、".join(notices) or "—",
            ]
        )
        for side, items in ((a, left), (b, right)):
            for i, row, value in items:
                records.append(
                    [
                        label,
                        status,
                        side.name,
                        i,
                        row.get("account_id") or "—",
                        row.get("as_of") or "—",
                        row.get("currency") or "—",
                        row[side.amount],
                        side.unit,
                        f"{value:,.2f}",
                    ]
                )
    order = {"一致": 2, "容差内": 1}
    rows.sort(key=lambda r: order.get(r[-1], 0))
    groups.sort(key=lambda r: order.get(r[1], 0))
    records.sort(key=lambda r: order.get(r[1], 0))
    issues = len(rows) - counts["一致"] - counts["容差内"]
    summary = (
        f"{a.name}与{b.name}按 {len(a.dimensions)} 个维度核对，共 {len(rows)} 组，发现 {issues} 组差异。"
    )
    if counts["容差内"]:
        summary += f" 另有 {counts['容差内']} 组金额不同但处于容差内。"
    if observations:
        summary += f" {observations} 组混合了多个报告日或币种，请复核分组口径。"
    config = [[x, y, "分组维度"] for x, y in zip(a.dimensions, b.dimensions)]
    config.extend(
        [
            [a.amount, b.amount, "金额字段"],
            [a.unit, b.unit, "原始单位，统一折算为元"],
            [f"{tolerance:.2f}", f"{tolerance:.2f}", "每组绝对容差（元）"],
        ]
    )
    sections = [
        section(
            "分组追踪",
            [
                "分组",
                "结论",
                a.name + "笔数",
                b.name + "笔数",
                a.name + "金额",
                b.name + "金额",
                "差额（元）",
                "差额 / 基准绝对值",
                "口径提示",
            ],
            groups,
        ),
        section(
            "来源明细",
            [
                "分组",
                "结论",
                "来源",
                "数据序号",
                "账户标识",
                "报告日",
                "币种",
                "原始金额",
                "原始单位",
                "金额（元）",
            ],
            records,
        ),
        section("比对口径", [a.name, b.name, "用途"], config),
    ]
    return summary, rows, issues, sections


def lineage(text):
    """Use the policy tool's parser to keep CSV lines and Excel coordinates consistent."""
    from .policy_enhanced import _mapping

    mappings = {}
    for row in _mapping(text):
        target = row["target"].strip().casefold()
        if not target or target in mappings:
            raise ValueError("请选用同一取数场景的映射，确保每个目标字段都有名称且只出现一次")
        source = ".".join(s for s in (row.get("table"), row["source"]) if s) or "无源字段"
        rule = row["transform"]
        if not rule or rule == "__MISSING_RULE__":
            rule = "加工逻辑待确认"
        if len(rule) > 160:
            rule = rule[:160] + "…"
        location = f"{row.get('sheet') or '映射'} 第 {row['row']} 行"
        mappings[target] = (source, rule, location)
    return mappings


def _delta(left, right, field):
    if field and field.casefold() != "balance":
        return "—"
    if "balance" not in left and "balance" not in right:
        return "—"
    x = left.get("balance", "0")
    y = right.get("balance", "0")
    if not MONEY.fullmatch(x) or not MONEY.fullmatch(y):
        return "余额格式异常"
    if left and right and left.get("currency") != right.get("currency"):
        return "币种不同"
    return f"{Decimal(x) - Decimal(y):,.2f}"


class Differences:
    def __init__(self, a, b):
        self.a = a
        self.b = b
        self.left_lines = {key: i for i, key in enumerate(a, 1)}
        self.right_lines = {key: i for i, key in enumerate(b, 1)}
        self.events = []
        self.records = []
        self.counts = Counter()

    def add(self, key, field, new, old, signal, advice, link, location):
        label = " / ".join(key)
        left, right = self.a.get(key, {}), self.b.get(key, {})
        item = field or "整条记录"
        self.counts[(item, signal, advice)] += 1
        self.events.append(
            [
                label,
                self.left_lines.get(key, "—"),
                self.right_lines.get(key, "—"),
                item,
                new or "∅",
                old or "∅",
                _delta(left, right, field),
                signal,
                link,
                location,
                advice,
            ]
        )
        if field is None:
            side = "初始化" if left else "历史报送"
            self.records.append(
                [
                    label,
                    side,
                    self.left_lines.get(key) or self.right_lines[key],
                    *[(left or right).get(f, "") or "∅" for f in next(iter(self.a.values()))],
                ]
            )

    def sections(self):
        items = [
            section(
                "差异追踪",
                [
                    "主键",
                    "初始化序号",
                    "历史序号",
                    "差异字段",
                    "初始化值",
                    "历史值",
                    "余额差额（元）",
                    "差异特征",
                    "字段血缘",
                    "映射位置",
                    "复核建议",
                ],
                self.events,
            ),
            section(
                "差异分布",
                ["字段", "特征", "差异数", "复核建议"],
                [[name, s, count, advice] for (name, s, advice), count in self.counts.most_common()],
            ),
        ]
        if self.records:
            items.append(
                section("单边记录", ["主键", "来源", "数据序号", *next(iter(self.a.values()))], self.records)
            )
        return items

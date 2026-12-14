"""Run explicit positive, negative and boundary examples in the same SQLite engine used for full audits."""

from __future__ import annotations

from contextlib import closing
from decimal import Decimal
from pathlib import Path
import sqlite3
import tempfile

from . import quality_core, rule_conditions, rule_order
from .reconciliation import required
from .workbench import checked

GOOD = "通过"
FAIL = "命中"
SKIP = "跳过"


def dependencies(rule):
    kind, arg = rule["check"], rule["arg"]
    if kind in ("sum", "unique_with"):
        return arg.split("|")
    if kind in ("equal", "not_after", *rule_order.OPERATIONS):
        return [arg]
    if kind in rule_conditions.CONDITIONAL:
        return rule_conditions.dependencies(rule)
    return []


def alternative(values):
    for i in range(len(values) + 1):
        value = "X" + str(i)
        if value not in values:
            return value


def fixtures(r):
    field, kind, arg = r["field"], r["check"], r["arg"]
    refs = dependencies(r)
    if field in refs:
        raise ValueError("检查字段不能再用于自身的条件或对照")
    items = []

    def add(label, v, expected=GOOD, others=()):
        values = {field: v, **dict(zip(refs, others, strict=True))}
        items.append(dict(name=label, values=values, want=expected, custom=False))

    if kind == "required":
        add("有值", "A01")
        add("空串", "", FAIL)
        add("只有空格", "   ", FAIL)
    elif kind == "blank":
        add("空串", "")
        add("只有空格", " ", FAIL)
        add("零", "0", FAIL)
        add("占位文本", "NULL", FAIL)
    elif kind in quality_core.UNIQUE:
        keys = ["B"] * len(refs)
        add("独立记录", "A", others=keys)
        if keys:
            add("同值不同组合", "A", others=["C", *keys[1:]])
        add("重复组第一行", "D", FAIL, keys)
        add("重复组第二行", "D", FAIL, keys)
    elif kind in ("money", "nonnegative"):
        add("零值", "0.00")
        add("负一分", "-0.01", FAIL if kind == "nonnegative" else GOOD)
        add("整数位上限", "9" * 16 + ".99")
        add("多一位小数", "10.001", FAIL)
        add("整数超限", "1" + "0" * 16, FAIL)
    elif kind == "decimal":
        p, s = map(int, arg.split("|"))
        add("零值", "0")
        add("精度上限", ("9" * (p - s) or "0") + ("." + "9" * s if s else ""))
        add("小数超限", "0." + "0" * s + "1", FAIL)
        add("整数超限", "1" + "0" * (p - s), FAIL)
        add("科学计数法", "1e2", FAIL)
    elif kind in ("date", "date8"):
        compact = kind == "date8"
        add("闰日", "20240229" if compact else "2024-02-29")
        add("不存在的闰日", "20250229" if compact else "2025-02-29", FAIL)
        add("错用格式", "2024-02-29" if compact else "20240229", FAIL)
    elif kind in ("enum", "is"):
        options = arg.split("|") if kind == "enum" else [arg]
        add("有效值", options[0])
        if len(options) > 1:
            add("最后一个允许值", options[-1])
        add("未列明值", alternative(set(options)), FAIL)
    elif kind == "equal":
        add("完全一致", "001", others=["001"])
        add("前导零不同", "001", FAIL, ["1"])
    elif kind in rule_order.OPERATIONS:
        lower = kind in ("number_lt", "number_le")
        inclusive = kind in ("number_le", "number_ge")
        add("相同数值，不同小数位", "01.00", GOOD if inclusive else FAIL, ["1"])
        add("仅低一分", "9999999999999999.98", GOOD if lower else FAIL, ["9999999999999999.99"])
        add("负数高一分", "-0.01", FAIL if lower else GOOD, ["-0.02"])
        add("检查列非十进制", "1E3", FAIL, ["2000"])
        add("对照列非十进制", "0", FAIL, ["NaN"])
        add("对照列为空", "1", FAIL, [""])
        add("数字超过 38 位", "9" * 39, FAIL, ["1"])
        if not r["skipBlank"]:
            add("检查列为空", "", FAIL, ["1"])
    elif kind == "not_after":
        add("先于", "2024-02-28", others=["2024-02-29"])
        add("同一天", "2024-02-29", others=["2024-02-29"])
        add("晚一天", "2024-03-01", FAIL, ["2024-02-29"])
        add("无效日期", "2025-02-29", FAIL, ["2025-03-01"])
    elif kind == "required_if":
        value = arg.partition("=")[2]
        add("条件成立有值", "A", others=[value])
        add("条件成立空白", " ", FAIL, [value])
        add("条件不成立空白", "", SKIP, [alternative({value})])
        add("触发字段为空", "", SKIP, [""])
        add("触发值首尾有空格", "A", SKIP, [" " + value + " "])
    elif kind in rule_conditions.COMPOUND:
        positive, negative = rule_conditions.compile_terms(r)
        baseline = [v[0] for _, v in positive]
        excluded = [v[0] for _, v in negative]
        normal = baseline + [alternative(set(v)) for _, v in negative]
        bad = "A" if kind == "blank_when" else ""
        if kind == "blank_when":
            add("适用且留空", "", GOOD, normal)
            add("适用但有值", bad, FAIL, normal)
            add("适用但有空格", " ", FAIL, normal)
            add("适用但填零", "0", FAIL, normal)
            add("适用但填占位文本", "NULL", FAIL, normal)
        else:
            add("适用且已填", "A", GOOD, normal)
            add("适用但为空", "", FAIL, normal)
        for i, (name, options) in enumerate(positive):

            def with_code(code):
                return normal[:i] + [code] + normal[i + 1 :]

            for extra in options[1:]:
                add(name + " 命中 " + extra, bad, FAIL, with_code(extra))
            add(name + " 不匹配", bad, SKIP, with_code(alternative(set(options))))
            add(name + " 未填写", bad, SKIP, with_code(""))
            if kind == "blank_when":
                add(name + " 码值前有空格", bad, SKIP, with_code(" " + options[0]))
        if negative:
            values = baseline + excluded
            add("全部例外条件成立", bad, SKIP, values)
            for i, (name, options) in enumerate(negative, len(positive)):

                def with_exception(code):
                    return values[:i] + [code] + values[i + 1 :]

                for extra in options[1:]:
                    add(name + " 例外码 " + extra, bad, SKIP, with_exception(extra))
                add(name + " 未确认例外", bad, SKIP, with_exception(""))
                add(name + " 例外不成立", bad, FAIL, with_exception(alternative(set(options))))
    elif kind == "length":
        n = int(arg)
        add("恰好等长", "甲" * n)
        add("多一个字符", "甲" * n + "乙", FAIL)
    elif kind == "range":
        left, right = map(Decimal, arg.split("|"))
        add("下限", format(left, "f"))
        add("上限", format(right, "f"))
        bump = Decimal("0.00000001")
        add("低于下限", format(left - bump, "f"), FAIL)
        add("高于上限", format(right + bump, "f"), FAIL)
    elif kind == "sum":
        parts = ["0.10", "0.20", *(["0"] * (len(refs) - 2))]
        add("精确相加", "0.30", others=parts)
        add("相差一分", "0.31", FAIL, parts)
        add("分项缺失", "0.30", FAIL, ["", *parts[1:]])
    else:
        raise ValueError("该项没有可验证的正反例")
    if r["skipBlank"]:
        add("按规则跳过空值", "", SKIP, [""] * len(refs))
    return items


def custom_examples(raw, headers):
    if not isinstance(raw, list) or len(raw) > 12:
        raise ValueError("每条规则最多增加 12 个自定义用例")
    result = []
    for item in raw:
        if not isinstance(item, dict) or item.get("want") not in (GOOD, FAIL, SKIP):
            raise ValueError("请填写用例的预期结果")
        values = item.get("values")
        if not isinstance(values, dict) or set(values) != set(headers):
            raise ValueError("用例列必须和当前规则字段一一对应")
        cells = {}
        for h in headers:
            v = values[h]
            checked(v, 300)
            if v and not v.isprintable():
                raise ValueError("用例仅限单行纯文本")
            cells[h] = v
        result.append(
            dict(
                name=required(item.get("name"), 60, "请描述用例目的"),
                values=cells,
                want=item["want"],
                custom=True,
            )
        )
    return result


def run(file, r, rows):
    headers = list(rows[0]["values"])
    records = [(i, [row["values"][h] for h in headers]) for i, row in enumerate(rows, 2)]
    summary = quality_core.execute(file, headers, records, dict(rules=[r], keys=[]), lambda *_: None)
    with closing(sqlite3.connect(file)) as db:
        reasons = dict(db.execute("SELECT line,reason FROM hits"))
    if summary["issues"] != len(reasons):
        raise ValueError("造数证据不一致")
    out = []
    trigger = rule_conditions.condition(r)
    for i, row in enumerate(rows, 2):
        state = trigger(row["values"]) if trigger else rule_conditions.APPLIES
        skipped = state != rule_conditions.APPLIES or (
            r["skipBlank"] and not row["values"][r["field"]].strip()
        )
        got = SKIP if skipped else FAIL if i in reasons else GOOD
        result = row | dict(
            actual=got,
            reason=reasons.get(i, state if state != rule_conditions.APPLIES else ""),
            passed=row["want"] == got,
        )
        if r["check"] == "length" and not row["custom"]:
            value = row["values"][r["field"]]
            if len(value) > 80:
                result["values"] = {r["field"]: f"共 {len(value):,} 个字符 · " + value[:4] + "…" + value[-2:]}
                result["size"] = len(value)
        out.append(result)
    return out


def suite(rules, custom):
    items = []
    total = failed = 0
    with tempfile.TemporaryDirectory(prefix="rp-rule-") as folder:
        for i, r in enumerate(rules):
            try:
                base = fixtures(r)
                extra = custom_examples(custom.get(r["id"], []), list(base[0]["values"]))
                results = run(Path(folder) / f"r{i}.sqlite", r, base)
                if extra:
                    results += run(Path(folder) / f"x{i}.sqlite", r, extra)
                misses = sum(not v["passed"] for v in results)
                total += len(results)
                failed += misses
                items.append(dict(id=r["id"], cases=results, failed=misses))
            except ValueError as exc:
                raise ValueError(f"{r['id']} · {exc}") from None
    return dict(items=items, total=total, failed=failed, passed=total - failed)

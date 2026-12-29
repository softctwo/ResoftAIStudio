"""一表通报送安排、可信区资源层规则和合成核对。"""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timedelta

from . import quality_core, regime_catalog as catalog

ORG_KIND = {"全国性银行": "national", "地方法人机构": "local", "national": "national", "local": "local"}
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
SLA = re.compile(r"T\+(\d+)")
DRILL_MARK = "合成演练 · 非正式核对，不能作为客户数据已核对依据"


def drill_fields():
    """合成机构、员工和地址核对结果必须带不可关闭的演练标记。"""
    return dict(drill=True, drillMark=DRILL_MARK, drillClosable=False)


def parse_day(value, label):
    text = (value or "").strip()
    if not DATE.fullmatch(text):
        raise ValueError(f"{label} 请使用 YYYY-MM-DD")
    return date.fromisoformat(text)


def read_csv(text):
    raw = text.lstrip("\ufeff")
    rows = list(csv.reader(io.StringIO(raw)))
    if not rows:
        raise ValueError("请提供带表头的 CSV")
    headers = [h.strip() for h in rows[0]]
    body = []
    for i, row in enumerate(rows[1:], 2):
        if not any(cell.strip() for cell in row):
            continue
        body.append((i, [row[n].strip() if n < len(row) else "" for n in range(len(headers))]))
    return headers, body


def schedule_check(rows, kind="全国性银行"):
    scope = ORG_KIND.get(kind)
    if not scope:
        raise ValueError("机构类型请选择全国性银行或地方法人机构")
    ybt = catalog.load("ybt-2.0")
    by_table = {t["table"]: t for t in ybt["tables"]}
    by_code = {t["code"]: t for t in ybt["tables"]}
    findings = []
    checked = 0
    for item in rows:
        checked += 1
        key = (item.get("table") or item.get("code") or "").strip()
        meta = by_table.get(key) or by_code.get(key)
        if not meta:
            findings.append(dict(table=key, level="阻断", message="口径目录中没有这张表"))
            continue
        plan = meta["schedule"][scope]
        load = (item.get("load") or plan["load"]).strip()
        freq = (item.get("freq") or plan["freq"]).strip()
        if plan["load"] in ("不报送", "暂不报送"):
            findings.append(dict(table=meta["table"], level="提示", message=f"{meta['label']} 当前安排为{plan['load']}"))
            continue
        if load and load != plan["load"]:
            findings.append(
                dict(table=meta["table"], level="阻断", message=f"报送方式应为{plan['load']}，实际为{load}")
            )
        if freq and freq != plan["freq"]:
            findings.append(dict(table=meta["table"], level="阻断", message=f"频度应为{plan['freq']}，实际为{freq}"))
        data_day = parse_day(item.get("dataDate"), "数据日期")
        submit_day = parse_day(item.get("submitDate"), "报送日期")
        if submit_day < data_day:
            findings.append(dict(table=meta["table"], level="阻断", message="报送日期早于数据日期"))
            continue
        matched = SLA.fullmatch(plan["sla"])
        if not matched:
            findings.append(dict(table=meta["table"], level="提示", message=f"时效 {plan['sla']} 需人工确认"))
            continue
        limit = int(matched.group(1))
        delay = (submit_day - data_day).days
        if delay > limit:
            findings.append(
                dict(
                    table=meta["table"],
                    level="阻断",
                    message=f"超过 {plan['sla']}：数据日期 {data_day.isoformat()}，报送日期 {submit_day.isoformat()}",
                )
            )
        if plan["freq"] == "按月" and data_day != (data_day.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1):
            findings.append(dict(table=meta["table"], level="提示", message="按月报表请确认数据日期为月末"))
    return dict(kind=kind, checked=checked, issues=len(findings), findings=findings, calendar="按日历日计算 T+N，节假日顺延需项目组另行确认")


def _quality_rules():
    rules = []
    for item in catalog.load("trusted-2.0")["rules"]["intra"]:
        kind = item["kind"]
        field = item["field"]
        level = "阻断" if item["level"].startswith("强制") else "提示"
        formula = item["formula"]
        rule = None
        if kind == "不为空":
            rule = ("required", "", False)
        elif kind == "唯一性" and "同一" not in formula:
            rule = ("unique", "", False)
        elif kind == "格式控制":
            length = re.search(r"长度不超过(\d+)位", formula)
            fixed = re.search(r"(?:定长|固定|长度)(\d+)位", formula)
            digits = "数字" in formula
            if "YYYY-MM-DD" in formula:
                rule = ("date", "", False)
            elif length:
                rule = ("length", length.group(1), True)
            elif fixed and digits:
                rule = ("enum_digits", fixed.group(1), True)
            elif fixed:
                rule = ("fixed_len", fixed.group(1), True)
        elif kind == "值域校验":
            found = re.search(r"字典值\(([^)]*)\)", formula)
            if found and found.group(1).endswith(tuple("0123456789")) and "," in found.group(1):
                codes = [c.strip() for c in found.group(1).split(",") if c.strip()]
                if codes and not found.group(1).endswith(","):
                    rule = ("enum", "|".join(codes), True)
        elif kind == "时序性":
            rule = ("not_after", "A010020", True)
        elif kind == "数值合理性" and "9999-12-31" in formula:
            rule = ("forbid", "9999-12-31", True)
        if not rule:
            rules.append(
                dict(
                    id=item["id"],
                    field=field,
                    check="manual",
                    arg="",
                    level=level,
                    skipBlank=True,
                    message=formula,
                    executable=False,
                )
            )
            continue
        check, arg, skip = rule
        rules.append(
            dict(
                id=item["id"],
                field=field,
                check=check,
                arg=arg,
                level=level,
                skipBlank=skip,
                message=formula,
                executable=True,
            )
        )
    return rules


def inspect_resource(org_csv, staff_csv=""):
    headers, rows = read_csv(org_csv)
    meta = catalog.table("ybt-2.0", "T_1_1")
    expected = [f[0] for f in meta["fields"]]
    missing = [name for name in expected if name not in headers]
    if missing:
        raise ValueError("机构信息样例缺少字段：" + "、".join(missing[:8]))
    findings = []
    index = {name: headers.index(name) for name in headers}
    staff_ids = set()
    if staff_csv:
        staff_headers, staff_rows = read_csv(staff_csv)
        if "A030001" not in staff_headers:
            raise ValueError("员工样例需包含员工ID 字段 A030001")
        staff_ids = {row[staff_headers.index("A030001")] for _, row in staff_rows if row[staff_headers.index("A030001")]}
    seen = {}
    for line, row in rows:
        values = {name: row[index[name]] if name in index else "" for name in expected}
        for rule in _quality_rules():
            if not rule["executable"]:
                continue
            value = values.get(rule["field"], "")
            if rule["skipBlank"] and not value:
                continue
            ok, message = True, ""
            check = rule["check"]
            if check == "required" and not value:
                ok, message = False, "不能为空"
            elif check == "unique":
                bucket = seen.setdefault(rule["field"], {})
                if value in bucket:
                    ok, message = False, f"与第 {bucket[value]} 行重复"
                else:
                    bucket[value] = line
            elif check == "length" and len(value) > int(rule["arg"]):
                ok, message = False, f"长度超过 {rule['arg']}"
            elif check == "fixed_len" and len(value) != int(rule["arg"]):
                ok, message = False, f"长度应为 {rule['arg']}"
            elif check == "enum_digits" and (not value.isdigit() or len(value) > int(rule["arg"])):
                ok, message = False, f"应为不超过 {rule['arg']} 位的数字"
            elif check == "date":
                try:
                    datetime.strptime(value, "%Y-%m-%d")
                except ValueError:
                    ok, message = False, "日期格式应为 YYYY-MM-DD"
            elif check == "enum" and value not in rule["arg"].split("|"):
                ok, message = False, "不在示例值域内"
            elif check == "not_after":
                other = values.get(rule["arg"], "")
                if value and other and value > other:
                    ok, message = False, "成立日期晚于采集日期"
            elif check == "forbid" and value == rule["arg"]:
                ok, message = False, "不能取 9999-12-31"
            if not ok:
                findings.append(
                    dict(rule=rule["id"], line=line, field=rule["field"], level=rule["level"], message=rule["message"] + " · " + message)
                )
        officer = values.get("A010018", "")
        if staff_ids and officer and officer not in staff_ids:
            findings.append(
                dict(rule="JYA01-38", line=line, field="A010018", level="阻断", message="负责人工号应能在员工表员工ID中找到")
            )
    quality_rules = [
        dict(id=r["id"], field=r["field"], check="required", arg="", message=r["message"], level=r["level"])
        for r in _quality_rules()
        if r["check"] == "required"
    ][: quality_core.MAX_RULES]
    return dict(
        table="T_1_1",
        rows=len(rows),
        issues=len(findings),
        findings=findings[:500],
        rules=_quality_rules(),
        qualityPlan=dict(name="可信区资源层机构信息示例规则", keys=["A010001", "A010020"], rules=quality_rules),
        note="规则来自《监管数据可信区建设规范（2.0版）》附件5示例，不是全量正式规则库。",
    )


def samples():
    org_header = [f[0] for f in catalog.table("ybt-2.0", "T_1_1")["fields"]]
    staff_header = [f[0] for f in catalog.table("ybt-2.0", "T_1_3")["fields"]]

    def org_row(**kwargs):
        row = {name: "" for name in org_header}
        row.update(
            A010001="ORG0001",
            A010002="BR0001",
            A010003="L00000000000001",
            A010004="SYNTHETIC000000001",
            A010005="示例法人机构",
            A010006="100000000001",
            A010007="01",
            A010008="01",
            A010009="0",
            A010010="0",
            A010011="0",
            A010012="0",
            A010013="110101",
            A010014="01",
            A010015="2010-01-01",
            A010016="示例路1号",
            A010017="示例负责人",
            A010018="EMP0001",
            A010019="",
            A010021="0",
            A010022="",
            A010023="01",
            SFJJGDM="",
            A010020="2026-11-30",
        )
        row.update(kwargs)
        return [row[name] for name in org_header]

    current = [org_header, org_row(), org_row(A010001="ORG0002", A010002="BR0002", A010005="示例分支机构", A010018="EMP0002")]
    broken = [
        org_header,
        org_row(A010003="", A010015="2026-12-31", A010018="EMP9999"),
        org_row(A010001="ORG0001", A010006="12A"),
    ]
    history = [org_header, org_row(A010005="示例法人机构旧称")]
    staff = [staff_header]
    staff_row = {name: "" for name in staff_header}
    for emp, name in (("EMP0001", "示例员工甲"), ("EMP0002", "示例员工乙")):
        item = dict(staff_row)
        item.update(A030001=emp, A030002="ORG0001", A030003=name, A030028="2026-11-30")
        staff.append([item[col] for col in staff_header])
    return dict(current=current, broken=broken, history=history, staff=staff, headers=dict(org=org_header, staff=staff_header))


def csv_text(rows):
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue()


def reconcile(current_csv, history_csv):
    cur_headers, cur_rows = read_csv(current_csv)
    old_headers, old_rows = read_csv(history_csv)
    keys = ["A010001", "A010020"]
    if any(k not in cur_headers or k not in old_headers for k in keys):
        raise ValueError("核对两侧都需要机构ID 和采集日期")
    def index(headers, rows):
        pos = [headers.index(k) for k in keys]
        data = {}
        for line, row in rows:
            data[tuple(row[i] for i in pos)] = (line, dict(zip(headers, row)))
        return data
    current, history = index(cur_headers, cur_rows), index(old_headers, old_rows)
    added = [dict(key=list(k), line=current[k][0]) for k in current.keys() - history.keys()]
    removed = [dict(key=list(k), line=history[k][0]) for k in history.keys() - current.keys()]
    changed = []
    shared = [h for h in cur_headers if h in old_headers and h not in keys]
    for key in current.keys() & history.keys():
        diffs = [f for f in shared if current[key][1].get(f, "") != history[key][1].get(f, "")]
        if diffs:
            changed.append(dict(key=list(key), fields=diffs, line=current[key][0]))
    return dict(
        keys=keys,
        current=len(cur_rows),
        history=len(old_rows),
        added=added,
        removed=removed,
        changed=changed,
        issues=len(added) + len(removed) + len(changed),
    )


def demo_mapping_rows():
    """构造可联调的合成机构信息映射，供源表联调到测试的回归路径使用。"""
    fields = [
        ("A010001", "VARCHAR(24)", "org_id"),
        ("A010005", "VARCHAR(200)", "org_name"),
        ("A010020", "VARCHAR(10)", "collect_dt"),
    ]
    rows = []
    for n, (target, dtype, source) in enumerate(fields, 1):
        rows.append(
            dict(
                sheet="字段映射",
                rowNo=n + 1,
                targetTable="T_1_1",
                targetField=target,
                targetType=dtype,
                sourceTable="SRC_ORG",
                sourceField=source,
                sourceType=dtype,
                rule="直取",
                key="Y" if target != "A010005" else "N",
            )
        )
    return rows

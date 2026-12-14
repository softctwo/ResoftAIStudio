"""Reviewed, editable audit plans derived from *definitions*, never from customer values."""

from __future__ import annotations

import csv
import io
import json
import re

from . import customer, intake, mapping_excel, materials, rule_order
from .analysis_tools import _table
from .handover import Download, _sheet
from .quality_core import MAX_RULES, normalize
from .workbench import checked

COLUMNS = ["规则编号", "检查字段", "检查项", "参数", "级别", "跳过空值", "口径说明"]
TYPES = [
    ("required", "必填", "留空", "空串和纯空白均不通过"),
    ("blank", "禁填", "留空", "仅空串通过，空格、0、NULL 字样均为有值。不得跳过空值。"),
    (
        "blank_when",
        "条件禁填",
        "状态=01|02&类型=A!核销=Y",
        "只在适用且不符合例外时要求空串。各列同时满足，同列多码任选，例外组全部满足才排除。",
    ),
    ("unique", "唯一", "留空", "每个值只能出现一次，包含空值"),
    ("unique_with", "组合唯一", "机构号|报送日", "检查字段与参数共同组成组合键"),
    ("money", "金额", "留空", "整数最多16位，小数最多2位"),
    ("nonnegative", "非负金额", "留空", "金额格式且大于等于零"),
    ("decimal", "数值精度", "18|2", "总位数和小数位，不做舍入"),
    ("date", "日期", "留空", "日历日期 YYYY-MM-DD"),
    ("date8", "八位日期", "留空", "日历日期 YYYYMMDD"),
    ("enum", "码值范围", "CNY|USD", "等于其中一个值"),
    ("is", "固定值", "CNY", "精确匹配"),
    ("equal", "字段相等", "另一个字段", "两个字段文本必须相同"),
    *(
        (k, title, ref, f"检查列 {sign} 对照列。{rule_order.NOTE}")
        for k, (title, _, sign, _, ref) in rule_order.OPERATIONS.items()
    ),
    ("not_after", "日期先后", "结束日期", "两个 YYYY-MM-DD 日期，检查字段不晚于参数列"),
    (
        "required_if",
        "条件必填",
        "状态=正常",
        "按原码精确匹配。触发列为空或首尾有空白时计入待核，条件不满足不算通过",
    ),
    (
        "required_when",
        "组合条件必填",
        "状态=01|02&类型=A!核销标志=Y",
        "同列任选用 |，各列同时满足用 &，! 后为例外组。例外组所有条件都满足才排除。",
    ),
    ("length", "最大长度", "32", "按字符数检查"),
    ("range", "数值范围", "0|100", "含上下限，最多18位整数和8位小数"),
    ("sum", "金额合计", "分项一|分项二", "检查字段等于所有分项金额的精确和"),
]
DEMO_RULES = [
    ("A01", "合同号", "required", "", "阻断", "否", "合同号不能为空"),
    ("A02", "合同号", "unique", "", "阻断", "否", "同日合同只出现一次"),
    ("A03", "币种", "enum", "CNY|USD", "阻断", "否", "核实允许报送的币种代码"),
    ("A04", "贷款余额", "sum", "本金|应收利息", "阻断", "否", "贷款余额应等于本金与应收利息之和"),
    ("A05", "起息日", "not_after", "到期日", "提示", "否", "起息日不得晚于到期日"),
    ("A06", "逾期天数", "required_if", "状态=逾期", "阻断", "否", "逾期贷款需填写逾期天数"),
    ("A07", "逾期天数", "range", "0|9999", "提示", "是", "核对逾期天数范围"),
]


def sample(stage):
    if type(stage) is not int or stage not in (1, 2, 3):
        raise ValueError("请选择演练轮次")
    stream = io.StringIO(newline="")
    w = csv.writer(stream)
    w.writerow(
        ["合同号", "机构号", "币种", "本金", "应收利息", "贷款余额", "起息日", "到期日", "状态", "逾期天数"]
    )
    for n in range(1, 61):
        principal = n * 5000
        late = n % 5 == 0
        row = [
            f"HT{n:05d}",
            f"01{n % 4:02d}",
            "USD" if n % 7 == 0 else "CNY",
            principal,
            "2.19",
            f"{principal + 2}.19",
            "2026-01-03",
            "2027-12-31",
            "逾期" if late else "正常",
            "6" if late else "",
        ]
        if stage == 1:
            if n in (1, 3, 7):
                row[2] = "RMB"
            if n in (1, 4, 8, 12):
                row[5] = str(principal)
            if n in (15, 20):
                row[9] = ""
            if n == 19:
                row[7] = "2025-12-31"
        if stage == 2:
            if n == 7:
                row[2] = "RMB"
            if n == 10:
                row[9] = ""
        w.writerow(row)
    return stream.getvalue().encode("utf-8-sig")


def rows(rules):
    return [
        [
            r["id"],
            r["field"],
            r["check"],
            r["arg"],
            r["level"],
            "是" if r["skipBlank"] else "否",
            r["message"],
        ]
        for r in rules
    ]


def rule_sheet(entries):
    return _sheet("检查规则", COLUMNS, entries, [16, 24, 18, 24, 10, 14, 55])


def xlsx(rules=None):
    workbook = mapping_excel.write_workbook(
        [
            rule_sheet(rows(rules) if rules else DEMO_RULES),
            _sheet("参数字典", ["检查项", "名称", "参数示例", "核验逻辑"], TYPES, [18, 18, 24, 64]),
            _sheet(
                "编写指南",
                ["填写项", "约定"],
                [
                    (
                        "导入范围",
                        "只导入「检查规则」工作表。表头第一行，列顺序可调。示例需按实际列名和业务口径调整。",
                    ),
                    (
                        "规则编号",
                        f"每份计划 1 至 {MAX_RULES} 条。编号不可重复，支持字母、数字、汉字、点、短横线和下划线。",
                    ),
                    ("检查项", "请使用参数字典第一列的英文标识，参数写明“留空”的单元格不要填字。"),
                    ("级别", "阻断或提示。全部异常进入问题台账，均需核对。"),
                    ("跳过空值", "是或否。必填、禁填（含条件检查）和唯一性不可跳过。跳过数量单独统计。"),
                    ("业务键", "在执行前从明细表头中选取。复测锁定业务键和全部规则。"),
                    ("格式", "所有单元格用文本保存。不要填写公式。此模板不代表任何监管制度的完整要求。"),
                ],
                [18, 96],
            ),
        ]
    )
    return Download(
        io.BytesIO(workbook),
        len(workbook),
        "quality-rules.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def decode(data):
    raw = []
    for n, values in enumerate(data, 2):
        if not any(str(x).strip() for x in values):
            continue
        if len(values) != len(COLUMNS):
            raise ValueError(f"检查规则第 {n} 行列数不正确")
        key, field, check, arg, level, optional, note = map(str.strip, values)
        if optional not in ("是", "否"):
            raise ValueError(f"检查规则第 {n} 行请明确是否跳过空值")
        raw.append(
            dict(
                id=key,
                field=field,
                check=check,
                arg=arg,
                level=level,
                skipBlank=optional == "是",
                message=note,
            )
        )
    return raw


def parse_excel(encoded, headers):
    if not isinstance(encoded, str) or len(encoded) > 4 * materials.MIB:
        raise ValueError("规则模板须为不超过 3 MiB 的 Excel 文件")
    data = mapping_excel.read_workbook("rules.xlsx", encoded)
    if mapping_excel._WARNING_FORMULAS in data["warnings"]:
        raise ValueError("规则表含公式，请全部转换为文本值")
    page = next((s for s in data["sheets"] if s["name"] == "检查规则" and not s.get("hidden")), None)
    if not page or not page["rows"]:
        raise ValueError("缺少可见的「检查规则」工作表")
    names, *records = page["rows"]
    names = [v.strip() for v in names]
    if sorted(names) != sorted(COLUMNS):
        raise ValueError("请保持「检查规则」的七列表头与模板一致")
    order = [names.index(v) for v in COLUMNS]
    raw = decode([[r[n] if n < len(r) else "" for n in order] for r in records])
    return normalize(raw, headers)


def demo(service, project, body):
    stage = body.get("stage", 1)
    example = body.get("example", "")
    if example == "blank":
        from . import rule_blank_lab, rule_scope

        content = rule_blank_lab.sample(stage)
        spec = {"kind": "demo", "example": "blank"}
        cases = rule_scope.build(None, project, {"source": spec, "target": spec})
        checks = [r for item in cases["items"] for r in item["hints"]["rules"]]
        name, key, label, scope = "合成客户分类", "记录号", "禁填与例外", "客户分类明细"
    elif not example:
        content = sample(stage)
        checks = decode(DEMO_RULES)
        name, key, label, scope = "合成信贷明细", "合同号", "贷款明细质量检查", "单日合同余额校验"
    else:
        raise ValueError("请选择已有合成演练")
    doc = materials.store(service, project, f"{name}-第{stage}轮.csv", len(content), io.BytesIO(content))
    data = materials.preview(service, project, dict(id=doc["id"]))
    return dict(
        doc=doc,
        preview=data,
        plan=dict(
            name="合成演练 · " + label,
            keys=[key],
            kind="test",
            scope="演练口径 · " + scope,
            rules=normalize(checks, data["headers"]),
        ),
    )


def choices(db, project, body):
    if body.get("asset"):
        asset = customer.version(db, project, body.get("asset"))
        term = checked(body.get("q", ""), 96).lower()
        return [
            dict(r)
            for r in db.execute(
                """SELECT table_name id, max(table_label) name,count(*) total FROM customer_fields
          WHERE asset=? AND status!='移除' AND instr(lower(table_name||' '||table_label),?)>0
          GROUP BY table_name ORDER BY table_name LIMIT 100""",
                (asset["id"], term),
            )
        ]
    if body.get("version"):
        return intake.outline(db, project, body)
    return dict(
        books=intake.outline(db, project, dict(op="books")),
        assets=[
            dict(r)
            for r in db.execute(
                "SELECT id,system,version FROM customer_versions WHERE project=? ORDER BY created DESC,rowid DESC",
                (project,),
            )
        ],
        library=[
            dict(r)
            for r in db.execute(
                """SELECT item id,version,json_extract(content,'$.title') name FROM adoption
          WHERE project=? AND json_extract(content,'$.kind')='测试规则' ORDER BY created DESC""",
                (project,),
            )
        ],
    )


def _defs(db, project, body, headers):
    if body.get("asset"):
        row = customer.version(db, project, body["asset"])
        name = checked(body.get("table", ""), 200)
        columns = [
            dict(
                field=r["field"],
                key=r["is_key"] == "Y",
                required=r["nullable"] == "N",
                datatype=r["datatype"],
            )
            for r in db.execute(
                """SELECT * FROM customer_fields WHERE asset=? AND table_name=? AND status!='移除' ORDER BY line""",
                (row["id"], name),
            )
        ]
        if not columns:
            raise ValueError("当前字典版本没有此表，请重新选择")
        return f"客户字典 · {row['system']} V{row['version']} · {name}", columns
    if body.get("version"):
        scene = checked(body.get("scene", ""), 200)
        book = intake._design(db, project, body)
        if scene not in book.scenes:
            raise ValueError("未找到所选取数场景")
        design = book.scene(scene)
        if design.info["errors"] or not design.plan:
            raise ValueError("选定场景还有阻断项，请先完成工作簿检查")
        typed = {f.target.casefold(): f for f in design.plan.fields}
        return f"工作簿 V{book.version} · {scene} · {design.info['target']}", [
            dict(
                field=r["targetField"],
                key=typed[r["targetField"].casefold()].key,
                required=typed[r["targetField"].casefold()].required,
                conditional=r["required"].upper() in ("C", "条件必填"),
                datatype=r["targetType"],
                choices=sorted(set(r["codes"].values())),
            )
            for r in design.rows
        ]
    return "按表头生成 · 需人工核对", [dict(field=h, key=False, required=False, datatype="") for h in headers]


def suggest(db, project, body, headers):
    if body.get("knowledge"):
        row = db.execute(
            "SELECT version,content FROM adoption WHERE project=? AND item=?",
            (project, checked(body["knowledge"], 40)),
        ).fetchone()
        if not row or row["version"] != body.get("edition"):
            raise ValueError("项目引用版本变化，请重新选择知识条目")
        snap = json.loads(row["content"])
        if snap.get("kind") != "测试规则":
            raise ValueError("请选择已引用的测试规则")
        rules = _table(snap["rules"], "共享测试规则", ("id", "field", "check", "arg", "message"), 48)
        for r in rules:
            if "skipBlank" in r:
                if r["skipBlank"] not in ("是", "否"):
                    raise ValueError("共享规则的跳过空值列请填是或否")
                r["skipBlank"] = r["skipBlank"] == "是"
        return dict(
            label=f"项目知识 · {snap['title']} V{row['version']}",
            rules=normalize(rules, headers),
            keys=[],
            warnings=[],
        )
    label, fields = _defs(db, project, body, headers)
    matches = {h.casefold(): h for h in headers if len(h) <= 64}
    auto = not body.get("asset") and not body.get("version")
    missing = [r["field"] for r in fields if r["field"].casefold() not in matches]
    warnings = []
    if missing:
        warnings.append(
            f"{len(missing)} 个定义未匹配或列名超过 64 字，已排除。示例 " + "、".join(missing[:4])
        )
    rules = []
    found = set()

    def add(field, check, message, arg="", optional=False):
        token = (field, check, arg)
        if token in found:
            return
        found.add(token)
        rules.append(
            dict(
                id=f"Q{len(rules) + 1:03d}",
                field=field,
                check=check,
                arg=arg,
                message=message[:200],
                level="阻断",
                skipBlank=optional,
            )
        )

    primary = [r["field"] for r in fields if r["key"]]
    keys = [matches[k.casefold()] for k in primary if k.casefold() in matches]
    if primary and (len(keys) != len(primary) or len(keys) > 8 or len(set(keys)) != len(keys)):
        warnings.append("主键无法完整对应，未建立组合唯一性检查")
        keys = []
    if keys:
        if len("|".join(keys[1:])) > 256 or any("|" in k for k in keys[1:]):
            warnings.append("组合主键名称不适于规则参数，请手工检查唯一性")
        else:
            add(
                keys[0],
                "unique_with" if len(keys) > 1 else "unique",
                "核验业务主键唯一性",
                "|".join(keys[1:]),
            )
    for r in fields:
        field = matches.get(r["field"].casefold())
        if not field:
            continue
        dt = re.sub(r"\s+", "", r["datatype"]).upper()
        required = r["key"] or r["required"]
        if r.get("conditional"):
            warnings.append(field + " 需要补充条件必填的触发条件")
        if required:
            add(field, "required", field + " 按字段定义必填")
        if auto:
            if re.search(
                r"编号$|主键$|合同号$|账号$|(?:^|_)(?:id|acct_no|account_id|contract_no)$", field, re.I
            ):
                add(field, "required", field + " 标识完整性")
            elif re.search(r"(金额|余额|本金|利息|(?:^|_)(?:amt|amount|balance))$", field, re.I):
                add(field, "money", field + " 金额格式", optional=True)
            elif re.search(r"(日期|到期日|起息日|报送日|(?:^|_)(?:dt|date))$", field, re.I):
                add(field, "date", field + " 日期格式需确认为 YYYY-MM-DD", optional=True)
            continue
        if re.fullmatch(r"(N?VARCHAR2?|N?CHAR)\([1-9][0-9]{0,4}\)", dt):
            add(field, "length", field + " 字符长度上限", dt.split("(")[1][:-1], True)
        num = re.fullmatch(r"(?:DECIMAL|NUMBER|NUMERIC)\(([1-9][0-9]?)(?:,([0-9]{1,2}))?\)", dt)
        if num and int(num[2] or 0) <= int(num[1]) <= 38:
            add(field, "decimal", field + " 核对精度 " + dt, f"{num[1]}|{int(num[2] or 0)}", True)
        if dt == "DATE":
            add(field, "date", field + " 日期格式需确认为 YYYY-MM-DD", optional=True)
        codes = r.get("choices", [])
        if codes:
            if len("|".join(codes)) <= 256 and all(c.strip() == c and c and "|" not in c for c in codes):
                add(field, "enum", field + " 目标标准码值", "|".join(codes), True)
            else:
                warnings.append(field + " 码表含特殊字符或过长，需另行确认")
    if len(rules) > MAX_RULES:
        warnings.append(f"共生成 {len(rules)} 条候选，此次仅列出前 {MAX_RULES} 条，请拆分测试计划")
    if not rules:
        warnings.append("没有可直接推导的规则，请添加规则或选用其他定义")
    return dict(
        label=label[:240],
        keys=keys,
        warnings=warnings[:30],
        rules=normalize(rules[:MAX_RULES], headers) if rules else [],
    )

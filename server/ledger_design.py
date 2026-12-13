"""Constrained, project-scoped supplemental registers and their business keys."""

from __future__ import annotations

import datetime as dt
import json
import re
import unicodedata
from decimal import Decimal

from . import batches, delta_store, materials, requirements, rule_scope, standard_spec
from .workbench import checked

MAX_FIELDS = 80
MAX_ROWS = 5000
MAX_DATA = 4_000_000
KINDS = ["文本", "代码", "整数", "小数", "金额", "日期", "数据日期", "枚举"]
STUB = ("记录编号", "原值标记", "原始凭据", "核实说明", "停用原因")
NUMBER = re.compile(r"[+-]?[0-9]{1,38}(?:\.[0-9]{1,10})?")
IDENT = re.compile(r"[a-f0-9]{32}")


def single(v, n, field="", *, needed=False):
    x = checked(v, n)
    if needed and not x:
        raise ValueError("请填写" + field)
    if not x.isprintable():
        raise ValueError((field or "字段") + "须为单行可打印文字")
    return x


def date(v, label="数据日期"):
    x = single(v, 10, label, needed=True)
    try:
        if dt.date.fromisoformat(x).isoformat() != x:
            raise ValueError
    except ValueError:
        raise ValueError(label + "请使用 YYYY-MM-DD 格式的有效日期") from None
    return x


def unique(s):
    return unicodedata.normalize("NFKC", s).casefold()


def names(fields):
    if not isinstance(fields, list) or not 2 <= len(fields) <= MAX_FIELDS:
        raise ValueError(f"台账限 2 至 {MAX_FIELDS} 个业务字段")
    seen = {unique(x) for x in STUB}
    result = []
    for f in fields:
        name = single(f, 128, "字段名称", needed=True)
        if name != f or unique(name) in seen or name.startswith(("=", "@", "+", "-")):
            raise ValueError("存在重复、保留、带首尾空白或格式无效的字段名 · " + name)
        seen.add(unique(name))
        result.append(name)
    return result


def columns(fields):
    if not isinstance(fields, list) or not all(isinstance(c, dict) for c in fields):
        raise ValueError("请填写台账字段")
    labels = names([c.get("field") for c in fields])
    out = []
    for c, name in zip(fields, labels):
        kind = c.get("kind", "文本")
        if kind not in KINDS or any(type(c.get(k, False)) is not bool for k in ("key", "required")):
            raise ValueError(name + " 的类型、主键或必填配置无效")
        key = c.get("key", False)
        if key and kind in ("小数", "金额", "整数"):
            raise ValueError(name + " 是业务键，请按代码、文本、日期或枚举处理，保留前导零")
        typ = kind in ("小数", "金额")
        scale = c.get("scale", 2) if typ else 0
        if type(scale) is not int or not 0 <= scale <= 10:
            raise ValueError(name + " 的小数位应在 0 到 10 之间")
        limit = c.get("length", 256)
        if type(limit) is not int or not 1 <= limit <= 1024:
            raise ValueError(name + " 的长度应在 1 到 1024 之间")
        options = []
        if kind == "枚举":
            choices = c.get("options", [])
            if not isinstance(choices, list) or not 1 <= len(choices) <= 120:
                raise ValueError(name + " 请填写 1 至 120 个枚举值")
            options = [single(v, min(120, limit), name + " 枚举值", needed=True) for v in choices]
            if len(set(options)) != len(options):
                raise ValueError(name + " 的枚举值存在重复")
        unit = single(c.get("unit", ""), 20, name + " 金额单位", needed=True) if kind == "金额" else ""
        out.append(
            dict(
                field=name,
                label=single(c.get("label", ""), 160),
                kind=kind,
                key=key,
                required=bool(key or kind == "数据日期" or c.get("required", False)),
                length=limit,
                scale=scale,
                options=options,
                unit=unit,
            )
        )
    if not 1 <= sum(v["key"] for v in out) <= 12:
        raise ValueError("请选择 1 至 12 个组成业务唯一键的字段")
    if sum(v["kind"] == "数据日期" for v in out) > 1:
        raise ValueError("至多设置一个与本期一致的数据日期字段")
    return out


def candidate(field, label="", typ="", key=False):
    """Proposals use definition metadata. Never infer ledger amounts from historical data."""
    tag = unique(field + " " + label)

    def has(p):
        return bool(re.search(p, tag))

    typ = typ.upper()
    periodic = has(r"数据日期|报送日期|统计日期|(?:^|_)(?:as_of_date|data_dt|data_date|report_date)\b")
    money = has(r"金额|余额|本金|利息|应收款|(?:^|_)(amt|amount|balance)\b")
    key_hint = has(
        r"合同号|业务编号|记录号|流水号|账号|机构号|币种|客户号|^(id|acct_no|account_no|contract_id|org_code|ccy|currency)\b"
    )
    if periodic:
        kind = "数据日期"
    elif "DATE" == typ or has(r"日期|_date\b"):
        kind = "日期"
    elif key or key_hint or has(r"编号|编码|代码|标识|证件"):
        kind = "代码"
    elif money:
        kind = "金额"
    elif re.search(r"DECIMAL|NUMERIC|NUMBER", typ):
        kind = "小数"
    elif "INT" in typ:
        kind = "整数"
    else:
        kind = "文本"
    matches = re.search(r"\(\s*\d+\s*,\s*(\d+)\s*\)", typ)
    size = re.fullmatch(r"(?:N?VARCHAR2?|N?CHAR)\s*\(\s*(\d+)\s*\)", typ)
    return dict(
        field=field,
        label=label or "",
        kind=kind,
        key=key,
        required=True,
        length=max(1, min(int(size[1]), 1024)) if size else 256,
        scale=min(10, int(matches[1])) if matches else 2,
        options=[],
        unit="元" if kind == "金额" else "",
    )


def cell(value, c, day):
    if not isinstance(value, str) or not value.isprintable():
        raise ValueError("只允许单行可打印文本")
    if value == "【清空】":
        raise ValueError("该内容为回填专用标记")
    if c["required"] and not value.strip():
        raise ValueError("必填")
    if not value:
        return ""
    if value != value.strip():
        raise ValueError("含首尾空白，请核对原值")
    if len(value) > c["length"]:
        raise ValueError("超过 " + str(c["length"]) + " 字符")
    kind = c["kind"]
    if kind == "代码" and any(x.isspace() for x in value):
        raise ValueError("代码不应含空白")
    if kind == "枚举" and value not in c["options"]:
        raise ValueError("不在批准值域内")
    if kind in ("金额", "整数", "小数"):
        if not NUMBER.fullmatch(value) or len(value.partition(".")[2]) > c["scale"]:
            raise ValueError(f"请填写十进制数，最多 38 位整数、{c['scale']} 位小数")
        d = Decimal(value)
        return "0" if not d else format(d, "f").rstrip("0").rstrip(".") if "." in value else str(d)
    if kind in ("日期", "数据日期"):
        date(value, "日期")
        if kind == "数据日期" and day != value:
            raise ValueError("与本期数据日期不一致")
    return value


def source(db, project, item):
    if item is None:
        return None, None
    if not isinstance(item, dict):
        raise ValueError("请选择本项目系统明细")
    doc = materials.get(db, project, item.get("id"))
    if db.execute(
        """SELECT 1 FROM ledger_releases l JOIN materials m ON m.id=l.material
        WHERE m.project=? AND m.sha=?""",
        (project, doc["sha"]),
    ).fetchone():
        raise ValueError("不能把含有台账结果的材料重新当作系统底数，请选择未补录的系统快照")
    return materials.select(doc, item), doc


def inquiry(db, project, ref):
    if not ref:
        return None, None
    if not isinstance(ref, dict):
        raise ValueError("请选择差异调查")
    report = delta_store.get(db, project, ref.get("id"))
    version = ref.get("revision", report["current"])
    if type(version) is not int or not 1 <= version <= report["current"] or report["state"] == "已作废":
        raise ValueError("调查已作废或指定的版本无效")
    info = delta_store.packet(db, report["id"], version)
    if "手工台账缺口" not in info["proof"]["form"]["causes"]:
        raise ValueError("请从存在手工台账缺口的差异调查建账")
    return dict(
        id=report["id"], revision=version, title=info["proof"]["form"]["title"], stamp=info["facts"]["stamp"]
    ), info


def origin(db, project, info):
    if not info:
        return None, None
    if not isinstance(info, dict) or info.get("kind") not in ("mapping", "dictionary"):
        raise ValueError("请选择本项目的映射表或客户字典")
    ref, table = rule_scope.layout(db, project, info)
    return ref | dict(label=table["label"], digest=table["digest"], version=table["version"]), table["fields"]


def design(db, project, form):
    if not isinstance(form, dict):
        raise ValueError("请填写台账设计")
    day = date(form.get("date"))
    expiry = date(form["expires"], "停止使用日") if form.get("expires") else ""
    if expiry and expiry < day:
        raise ValueError("停止使用日不能早于数据日期")
    cols = columns(form.get("columns"))
    fields = [c["field"] for c in cols]
    code = standard_spec.code(form.get("code"))
    spec = dict(code=code, date=day, expires=expiry, columns=cols)
    for k, n in dict(name=120, owner=60, purpose=600, exit=600, scope=600).items():
        spec[k] = single(form.get(k, ""), n)
    if not spec["name"]:
        raise ValueError("请填写台账名称")
    spec["source"], doc = source(db, project, form.get("source"))
    spec["origin"], schema = origin(db, project, form.get("origin"))
    if schema and (
        [c["field"] for c in schema] != fields or any(c["key"] and not v["key"] for c, v in zip(schema, cols))
    ):
        raise ValueError("关联定义与字段或主键不符，请核查 IT-Mapping 或字典的当前版本")
    ticket, info = inquiry(db, project, form.get("inquiry"))
    spec["inquiry"] = ticket
    demo = False
    if info:
        base = info["facts"]["run"]
        if day != base["date"]:
            raise ValueError("台账与关联调查必须属于同一数据日期")
        demo = base["demo"]
        if doc and base["docs"]["right"]["sha"] == doc["sha"]:
            cfg = json.loads(batches._run(db, project, base["id"], True)["config"])
            if spec["source"]["sheet"] == cfg["right"]["sheet"]:
                raise ValueError("历史基准不能用作补录前的系统快照")
        if base["grain"] == "明细" and doc:
            expected = [p["left"] for p in base["fields"]]
            if set(expected) != {c["field"] for c in cols if c["key"]}:
                raise ValueError("关联原批次时须使用相同的业务键")
            money = next((c for c in cols if c["field"] == base["value"]["left"]), None)
            if not money or money["kind"] != "金额" or money["unit"] != base["units"]["left"]:
                raise ValueError("关联调查须保留原本次数据的金额列、类型和单位")
    spec["demo"] = bool(demo or doc and materials.is_exercise(db, project, doc["sha"]))
    return spec, doc


def propose(service, db, project, body):
    """Initialize from metadata or a file. For an inquiry copy only definite missing keys."""
    ticket, info = inquiry(db, project, body.get("inquiry"))
    origin_ref, schema = origin(db, project, body.get("origin"))
    source_ref = body.get("source")
    day = requirements.today()
    code = name = owner = scope = purpose = exit = ""
    key_names = []
    alerts = []
    prefill = []
    if info:
        data = info["facts"]
        run = data["run"]
        day = run["date"]
        form = info["proof"]["form"]
        name = ("补录 · " + run["name"])[:120]
        owner = form["owner"]
        purpose = form["finding"][:600].replace("\n", " ")
        exit = form["control"][:600].replace("\n", " ")
        if run["grain"] == "明细":
            source_ref = json.loads(batches._run(db, project, run["id"], True)["config"])["left"]
            key_names = [c["left"] for c in run["fields"]]
            prefill = [x for x in data["items"] if x["reason"] == "本次缺失" and all(x["key"])]
            alerts.append("仅带入本次缺失项的业务键。请从独立台账核实各列，不从历史报送复制金额。")
        else:
            alerts.append("指标和汇总缺口不能反推业务明细，请选择台账字段并按单据登记。")
    src, doc = source(db, project, source_ref)
    headers = []
    if doc:
        with materials.table(service, project, doc, src) as (h, iterator):
            headers = names(h)
            next(iterator)
    if schema:
        cols = [candidate(c["field"], c["name"], c["type"], c["key"]) for c in schema]
        if headers and headers != [c["field"] for c in cols]:
            raise ValueError("系统明细与目标字段定义的列名或顺序不一致")
        names([c["field"] for c in cols])
        name = name or origin_ref["label"][:120]
    else:
        cols = [candidate(h, key=h in key_names) for h in headers]
    if info and data["run"]["grain"] == "明细":
        for col in cols:
            if col["field"] == data["run"]["value"]["left"] and not col["key"]:
                col.update(kind="金额", unit=data["run"]["units"]["left"])
    if not cols:
        cols = [candidate("业务编号", key=True), candidate("数据日期"), candidate("金额")]
    if not any(c["key"] for c in cols):
        alerts.append("尚无已确认的主键，请选择业务唯一键。机构、日期和币种可能参与组合。")
    alerts.append("字段类型、必填和金额单位为建议，请逐列核实后使用。")
    rows = []
    for fact in prefill:
        key = dict(zip(key_names, fact["key"], strict=True))
        rows.append(
            dict(
                id=standard_spec.digest([project, ticket["id"], fact["ref"]])[:32],
                values=[key.get(h, "") for h in headers],
                receipt="",
                note="来自调查项 " + fact["ref"],
                stop="",
            )
        )
    return dict(
        form=dict(
            code=code,
            name=name,
            owner=owner,
            date=day,
            expires="",
            scope=scope,
            purpose=purpose,
            exit=exit,
            columns=cols,
            origin=origin_ref,
            source=src,
            inquiry=ticket,
        ),
        rows=rows,
        alerts=alerts,
    )

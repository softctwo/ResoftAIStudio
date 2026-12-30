"""A sealed file-to-file reporting contract independent of the number of amount columns."""

from __future__ import annotations
import datetime
import json
from . import batch_filing, materials, reconciliation as rec, wire_formats as fmt
from .standard_spec import digest
from .workbench import checked

KINDS = {
    "key": "业务键",
    "text": "原文",
    "trim": "去首尾空白",
    "upper": "英文大写",
    "number": "数值",
    "calendar": "日期",
    "day": "报告日",
    "money": "主金额",
    "currency": "币种",
    "omit": "不比较",
}
NOTES = {
    "day": "两侧所有记录必须是同一报告日。",
    "text": "逐字符比较，保留前导零、空格及大小写。",
    "calendar": "按有效公历日期比较，支持 YYYYMMDD、YYYY-MM-DD、YYYY/MM/DD。",
    "number": "按十进制比较，不能解析的非空数值记为异常。",
    "trim": "仅忽略首尾空白。清理后一致时仍记录原文差别。",
    "upper": "仅转换英文字母大小写，保留空白。",
    "money": "主金额仅选一项，指定两侧单位后换算到元。",
    "key": "联合键逐列精确匹配。重复或缺失不配对。",
    "currency": "币种不同禁止比较金额。",
    "omit": "该列必须列明排除依据。",
}


def rules(raw, headers):
    if not isinstance(raw, list) or not 2 <= len(raw) <= 1024:
        raise ValueError("请逐列确认报文字段")
    used = {s: set() for s in rec.SIDES}
    result = []
    for i, r in enumerate(raw, 1):
        if not isinstance(r, dict):
            raise ValueError("请核对报文字段设置")
        kind = checked(r.get("kind"), 20)
        if kind not in KINDS:
            raise ValueError(f"第 {i} 项请指定核对方式")
        p = {s: checked(r.get(s, ""), 128) for s in rec.SIDES}
        if not any(p.values()) or kind != "omit" and not all(p.values()):
            raise ValueError(f"第 {i} 项请完整对应两侧字段，确认无需核对的列须注明原因")
        for s, key in p.items():
            if not key:
                continue
            if key in used[s] or key not in headers[s]:
                raise ValueError(f"{rec.NAMES[s]} · {key} 重复选择或不存在，请核实表头")
            used[s].add(key)
            if (
                rec._canonical(key) in rec.DATES | {"报告日", "报送日", "数据日", "asof", "bizdate"}
                and kind != "day"
            ):
                raise ValueError(f"请将 {key} 设为报告日")
            if rec._canonical(key) in rec.CURRENCY and kind not in ("key", "currency"):
                raise ValueError(f"请将 {key} 设为币种或业务键")
        note = rec.required(r.get("note", ""), 250, "请填写不比较该列的依据") if kind == "omit" else ""
        required = kind in ("key", "money", "day", "currency") or kind != "omit" and r.get("required") is True
        result.append(p | dict(kind=kind, note=note, required=required))
    for s in rec.SIDES:
        extra = [h for h in headers[s] if h not in used[s]]
        if extra:
            raise ValueError(f"{rec.NAMES[s]}有 {len(extra)} 个字段未指定用途 · " + "、".join(extra[:4]))
    roles = [r["kind"] for r in result]
    if not 1 <= roles.count("key") <= 10:
        raise ValueError("请指定 1 至 10 列业务键")
    if roles.count("money") > 1 or roles.count("day") > 1 or roles.count("currency") > 1:
        raise ValueError("主金额、报告日、币种分别最多一列，其余金额可按数值核对")
    if not set(roles) - {"key", "day", "omit"}:
        raise ValueError("请至少保留一个业务核对字段")
    return result


def metadata(plan):
    name = rec.required(plan.get("name"), 96, "请填写批次名称")
    when = checked(plan.get("date"), 10)
    try:
        if datetime.date.fromisoformat(when).isoformat() != when:
            raise ValueError
    except ValueError:
        raise ValueError("请指定有效报告日期") from None
    scheme = plan.get("scheme")
    if scheme not in ("双轨并行", "历史报送", "跨制度"):
        raise ValueError("请选择报文核对场景")
    return dict(name=name, date=when, scheme=scheme)


def form(project, plan, reads):
    base = metadata(plan)
    headers = {k: reads[k]["headers"] for k in rec.SIDES}
    specs = {k: reads[k]["source"] for k in rec.SIDES}
    info = rules(plan.get("columns"), headers)

    def pairs(*kinds):
        return [{k: r[k] for k in rec.SIDES} for r in info if r["kind"] in kinds]

    empty = dict(left="", right="")
    money = pairs("money")
    units = rec._pair(plan.get("units")) if money else dict(left="元", right="元")
    if any(u not in rec.UNITS for u in units.values()):
        raise ValueError("请核对金额单位")
    docs = {k: reads[k]["sha"] for k in rec.SIDES}
    same = docs["left"] == docs["right"] and specs["left"]["sheet"] == specs["right"]["sheet"]
    if same and specs["left"]["id"] == specs["right"]["id"]:
        raise ValueError("请分别提供独立的报文数据")
    config = dict(
        **base,
        mode="detail",
        keys=pairs("key"),
        groups=pairs("currency"),
        value=(money or [empty])[0],
        fields=pairs("text", "trim", "upper", "calendar", "number", "day"),
        dates=(pairs("day") or [empty])[0],
        units=units,
        sameSource=same,
        tolerance="0",
        groupTolerance="0",
        rules=[],
        wire=dict(version=1, headers=headers, columns=info, docs=docs),
        **specs,
    )
    return batch_filing.copy_fields(config, plan)


def dated(cfg):
    return all(cfg["dates"][s] or cfg[s].get("xml", {}).get("day") for s in rec.SIDES)


def prepare(service, project, body):
    parent = checked(body.get("parent", ""), 40)
    with service.db() as db:
        if parent:
            from . import batches

            row = batches._run(db, project, parent, True)
            batches._latest(db, row)
            if body.get("filing") == "重报" or body.get("replaces") or (
                isinstance(body.get("plan"), dict)
                and (body["plan"].get("filing") == "重报" or body["plan"].get("replaces"))
            ):
                raise ValueError("重报须另开批次并引用被替换批次，不能作为原批复测覆盖验收结论")
            if set(body) - {"op", "parent", "actor", "project", "stamp", "confirmed", "left"}:
                raise ValueError("复测已锁定报文对应关系与基准")
            prior = json.loads(row["config"])
            if not prior.get("wire"):
                raise ValueError("请使用原批次的复测入口")
            new = body.get("left")
            if not isinstance(new, dict) or set(new) != {"id"}:
                raise ValueError("复测仅可更换本次报文文件")
            plan = prior | dict(left=prior["left"] | new, columns=prior["wire"]["columns"])
        else:
            plan = body.get("plan")
            if not isinstance(plan, dict):
                raise ValueError("请配置报文依据")
        docs = {}
        for s in rec.SIDES:
            if not isinstance(plan.get(s), dict):
                raise ValueError("请选择两份材料")
            docs[s] = materials.get(db, project, plan[s].get("id"))
        cases = [materials.is_exercise(db, project, d["sha"]) for d in docs.values()]
        if len(set(cases)) != 1 or parent and bool(row["demo"]) != bool(cases[0]):
            raise ValueError("请分开处理演练和项目报文")
        for s in rec.SIDES:
            materials.require_current(db, project, plan[s], plan.get("date"))
    reads = {}
    for s in rec.SIDES:
        try:
            reads[s] = fmt.peek(service, project, docs[s], plan[s], date=plan.get("date", ""))
        except ValueError as e:
            raise ValueError(rec.NAMES[s] + " · " + str(e)) from None
    cfg = form(project, plan, reads)
    w = cfg["wire"]
    if parent:
        for side in rec.SIDES:
            previous = prior[side]
            if previous.get("method") == "xml" and (
                previous["xml"] != cfg[side].get("xml")
                or previous.get("encoding") != cfg[side].get("encoding")
            ):
                raise ValueError("复测仅可更换本次同结构、同编码的 XML 报文")
            if previous.get("method") == "fixed" and previous["fixed"] != cfg[side].get("fixed"):
                raise ValueError("复测的定长报文结构已变化，请用原批次格式")
        if prior["wire"]["headers"] != w["headers"]:
            raise ValueError("复测报文表头或列序变化，请核对版本")
        if prior["wire"]["docs"]["left"] == w["docs"]["left"]:
            raise ValueError("本次报文与上一版相同")
        if prior["wire"]["docs"]["right"] != w["docs"]["right"]:
            raise ValueError("基准报文已变化")
    token = digest([project, parent, cfg, bool(cases[0])])
    checks = []
    for side in rec.SIDES:
        sample = reads[side]["sample"]
        indices = [w["headers"][side].index(pair[side]) for pair in cfg["keys"]]
        checks.append(
            dict(
                side=side, keys=[dict(line=r["line"], key=[r["values"][n] for n in indices]) for r in sample]
            )
        )
    return cfg, dict(
        stamp=token,
        demo=bool(cases[0]),
        same=cfg["sameSource"],
        keys=checks,
        count=len(cfg["keys"]),
        fields=sum(c["kind"] not in ("omit", "key", "day") for c in w["columns"]),
        omitted=sum(c["kind"] == "omit" for c in w["columns"]),
        hasDay=dated(cfg),
    )


def handle(service, project, body, op):
    if op == "wireSchema":
        from . import wire_xml

        return wire_xml.schema(service, project, body)
    if op == "wireInspect":
        return fmt.inspect(service, project, body)
    if op == "wireDemo":
        from . import wire_sample

        return wire_sample.opening(service, project, body)
    if op in ("wireCells", "wireStats", "wireSlice", "wireRecord"):
        from . import wire_read

        return wire_read.handle(service, project, body, op)
    if op not in ("wireCheck", "wireSubmit"):
        raise ValueError("未知报文操作")
    if "parent" in body and body.get("parent") != checked(body["parent"], 40):
        raise ValueError("请核对原批次编号")
    cfg, preview = prepare(service, project, body)
    if op == "wireCheck":
        return preview
    if body.get("stamp") != preview["stamp"] or body.get("confirmed") is not True:
        raise ValueError("请重新核对报文结构和预检依据")
    from . import batches

    parent = body.get("parent", "")
    request = dict(actor=body.get("actor"), parent=parent)
    return batches.submit(service, project, request, wire=cfg, demo=4 if preview["demo"] else 0)

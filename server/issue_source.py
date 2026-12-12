"""Column bindings, lossless issue identity and value normalization for tracker spreadsheets."""

from __future__ import annotations

import datetime as dt
import re
import unicodedata

from .workbench import checked

# A tracker ID must be supplied. Row position, owner or title alone is never a stable business key.
FIELDS = {
    "external": (
        "外部编号",
        100,
        "问题编号,缺陷编号,问题ID,缺陷ID,编号,工单号,工单编号,单号,ID,key,issue key,bug id",
    ),
    "title": ("问题标题", 140, "标题,缺陷标题,问题描述摘要,摘要,问题名称,summary,title,subject"),
    "category": ("问题分类", 15, "分类,类型,问题类型,缺陷类型,类别,category"),
    "priority": ("优先级", 10, "问题等级,严重程度,级别,priority,severity"),
    "status": ("处理状态", 12, "进展,状态,进度,缺陷状态,当前状态,问题状态,status,state"),
    "owner": ("责任人", 40, "指派给,处理人,负责人,当前责任人,解决人,assignee,owner"),
    "due": ("截止日期", 10, "要求完成日期,计划完成日期,到期日,预计解决日期,due,due date,deadline"),
    "evidence": ("原始证据", 4000, "问题描述,详细描述,描述,复现步骤,证据,现象,问题现象,description,evidence"),
    "note": (
        "处理说明",
        2000,
        "修复方案,解决方案,处理意见,解决情况,复测结论,进展说明,处理结果,备注,note,resolution",
    ),
    "area": ("所属模块", 100, "产品模块,报表,报表编号,业务模块,模块名称,模块,component,module"),
    "opened": ("发现日期", 10, "发现时间,提出日期,登记日期,创建日期,创建时间,created,opened"),
    "cause": ("问题根因", 1000, "原因分析,原因,根因,原因定位,问题原因,root cause"),
    "release": ("产品版本", 80, "影响版本,发现版本,软件版本,版本,version,affects version"),
    "round": ("测试轮次", 60, "测试阶段,阶段,轮次,测试批次,round,phase"),
}
REQUIRED = {"external", "title", "category"}
META = ("area", "opened", "cause", "release", "round")
MUTABLE = ("title", "category", "priority", "owner", "due", "status", "note")
DEFAULT = dict(status="待处理", owner="待分派", priority="中", due="", evidence="", note="")
OPTIONS = {
    "status": {
        "待处理": "待确认,待分配,已提交,未解决,未处理,新建,打开,已打开,open,new,to do,reopened",
        "修复中": "处理中,解决中,进行中,开发中,in progress",
        "待复测": "待验证,已解决,已修复,已修改,待回归,待测试,resolved,fixed,ready for test",
        "已关闭": "已验证,验证通过,复测通过,关闭,closed",
    },
    "priority": {
        "高": "P0,P1,严重,紧急,致命,high,critical,blocker",
        "中": "P2,一般,中等,medium,normal",
        "低": "P3,P4,轻微,low,minor",
    },
    "category": {
        "数据问题": "数据,源数据问题,源数据,数据质量问题,data",
        "产品问题": "产品,程序问题,系统缺陷,产品缺陷,程序缺陷,产品bug,product",
        "实施问题": "实施,配置问题,环境问题,ETL问题,implementation",
        "口径问题": "口径,业务口径,监管口径,业务口径问题,definition",
    },
}


def _key(value):
    return re.sub(r"[\s*_\-]+", "", unicodedata.normalize("NFKC", value)).casefold()


def fields(headers=()):
    result = []
    for key, (label, limit, aliases) in FIELDS.items():
        allowed = {_key(v) for v in [key, label, *aliases.split(",")]}
        found = [h for h in headers if _key(h) in allowed]
        result.append(
            dict(
                key=key,
                label=label,
                required=key in REQUIRED,
                limit=limit,
                header=found[0] if len(found) == 1 else "",
                matches=found,
            )
        )
    return result


def bind(headers, selection):
    if not isinstance(selection, dict) or selection.keys() - FIELDS.keys():
        raise ValueError("请核对导入列对应关系")
    selected = {k: checked(h, 128) for k, h in selection.items() if h != ""}
    if not REQUIRED.issubset(selected):
        raise ValueError("请指定外部编号、问题标题与问题分类")
    if not set(selected.values()).issubset(headers) or len(set(selected.values())) != len(selected):
        raise ValueError("列名无效或已重复使用")
    return selected


def normalize(key, value):
    label, limit, _ = FIELDS[key]
    value = value.strip()
    if not value:
        if key in REQUIRED:
            raise ValueError(label + "不能为空")
        return ""
    if key in OPTIONS:
        for canonical, aliases in OPTIONS[key].items():
            if _key(value) in {_key(v) for v in [canonical, *aliases.split(",")]}:
                return canonical
        raise ValueError(label + "仅支持" + "、".join(OPTIONS[key]) + "或对应别名")
    if key in ("due", "opened"):
        # Explicit year-first dates only, no guessing Excel serials or month/day ordering.
        match = re.fullmatch(
            r"(\d{4})([./-])(\d{1,2})\2(\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?", value
        )
        try:
            if match:
                y, _, m, d, h, minute, s = match.groups()
                return (
                    dt.datetime(int(y), int(m), int(d), int(h or 0), int(minute or 0), int(s or 0))
                    .date()
                    .isoformat()
                )
            if re.fullmatch(r"\d{8}", value):
                return dt.datetime.strptime(value, "%Y%m%d").date().isoformat()
        except ValueError:
            pass
        raise ValueError(label + "需填写有效日期，如 2026-09-30")
    if key in ("external", "owner", "area", "round", "release", "title") and re.search(r"[\t\r\n]", value):
        raise ValueError(label + "不支持换行或制表符")
    if key == "external" and re.fullmatch(r"[+-]?\d+(?:\.\d+)?[Ee][+-]?\d+", value):
        raise ValueError("编号疑似科学计数法，请使用文本原值")
    if len(value) > limit:
        raise ValueError(f"{label}最多 {limit} 字")
    return value


def mappings(raw):
    if not isinstance(raw, list) or len(raw) > 120:
        raise ValueError("最多自定义 120 个分类、优先级和进度值")
    result = {}
    for r in raw:
        if not isinstance(r, dict):
            raise ValueError("值转换格式有误")
        key, source, target = (checked(r.get(k), 60) for k in ("key", "raw", "value"))
        if (
            not source
            or target not in OPTIONS.get(key, {})
            or source in OPTIONS[key]
            or (key, source) in result
        ):
            raise ValueError("仅可将不重复的外部取值对应到标准选项")
        result[(key, source)] = target
    return result


def rows(headers, records, selection, mappings, codes):
    indices = {k: headers.index(h) for k, h in selection.items()}
    seen = {}
    volume = 0
    for number, (line, cells) in enumerate(records, 1):
        if number > 5000:
            raise ValueError("单次最多 5,000 条问题，请按阶段分批导入")
        values = {}
        errors = []
        for key, i in indices.items():
            try:
                raw = cells[i].strip()
                if key in OPTIONS and raw and raw not in OPTIONS[key]:
                    if len(raw) > 60 or (len(codes) >= 120 and (key, raw) not in codes):
                        raise ValueError(FIELDS[key][0] + "的取值过长或种类过多，请核对对应列")
                    stat = codes.setdefault(
                        (key, raw), dict(key=key, raw=raw, count=0, value="", custom=(key, raw) in mappings)
                    )
                    stat["count"] += 1
                    value = mappings.get((key, raw)) or normalize(key, raw)
                    stat["value"] = value
                else:
                    value = normalize(key, raw)
                if value:
                    values[key] = value
            except ValueError as exc:
                errors.append(str(exc))
        external = values.get("external", "")
        if external in seen:
            errors.append(f"外部编号与第 {seen[external]} 行重复")
        elif external:
            seen[external] = line
        if values.get("status") == "已关闭" and not values.get("note"):
            errors.append("关闭问题须有复测结论或处理说明")
        volume += sum(map(len, values.values()))
        if volume > 5_000_000:
            raise ValueError("导入内容超过 500 万字，请按阶段分批导入")
        yield line, values, errors

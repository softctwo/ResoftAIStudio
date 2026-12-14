"""Independent reading aids from the actual sentence, with no access to the selected rules or their parameters."""

from __future__ import annotations
import re
import unicodedata

from . import rule_parse, rule_order


def read(text, fields, options, typed=None):
    items = [dict(field=k, name=v) for k, v in fields.items()]
    normalized = unicodedata.normalize("NFKC", text)
    marked, _, _ = rule_parse.tokenise(items)(normalized)

    def show(raw):
        return re.sub(rule_parse.TOKEN, lambda m: "[" + items[int(m[1])]["field"] + "]", raw).strip(" ，,。")

    main = marked
    before = excepted = ""
    conditions = re.match(r"(.+?(?:时|情况下))\s*[,，]?\s*(?:则)?\s*(" + rule_parse.PART + r".+)", main)
    if conditions:
        before, main = conditions[1], conditions[2]
    split = re.search(r"[,，]\s*((?:但|除非|除外|经批准|特殊情况|其中).+|.+?除外)\s*[。;；]?\s*$", main)
    if split:
        excepted = split[1]
        main = main[: split.start()]
    clauses = [
        (label, show(raw)) for label, raw in [("触发", before), ("要求", main), ("例外", excepted)] if raw
    ]
    mentioned = [items[int(i)]["field"] for i in re.findall(rule_parse.TOKEN, main)]
    plain = re.sub(rule_parse.TOKEN, "#", main)
    required = "required" in options.values()
    allow = set(options.values())
    facts = []
    subjects = list(dict.fromkeys(mentioned))
    if re.search(r"#\s*" + rule_parse.BLANK + r"\s*[。;；]?\s*$", plain):
        allow = {"blank_when" if before else "blank"}
        facts.append(("触发且未豁免时" if before else "") + "只允许空串，0 和空格也需核对")
    elif before and required:
        many = bool(excepted) or bool(re.search(r"或|、|且|并且", before))
        facts.append("前提有多值、多个条件或例外" if many else "前提中只有一个触发值")
        allow = {"required_when"} if many else {"required_if"}
    elif date := re.search(r"YYYY-?MM-?DD", plain, re.I):
        facts.append("原文格式 " + date[0])
        allow = {"date"} if "-" in date[0] else {"date8"}
    elif size := re.search(r"(?:DECIMAL|NUMBER|NUMERIC)\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)", plain, re.I):
        facts.append("总位数 " + size[1] + "，小数位 " + size[2])
        allow = {"decimal"}
    elif "unique" in allow and re.search("唯一|重复", plain):
        multi = bool(re.search(r"组合|联合", plain))
        allow = {"unique_with"} if multi else {"unique", "required"}
        facts.append("键涉及 " + str(len(mentioned)) + " 列")
    elif (
        len(mentioned) == 2
        and typed
        and (bound := re.search(r"#\s*(?:应当|应|须|必须|需)?\s*(" + rule_order.PATTERN + r")\s*#", plain))
        and all(rule_order.numeric(typed[f]) for f in mentioned)
    ):
        code = rule_order.kind(bound[1])
        sign = rule_order.OPERATIONS[code][2]
        subjects = mentioned[:1]
        allow = {code}
        facts.append(f"检查 {mentioned[0]} {sign} {mentioned[1]}，核实币种和单位")
    elif "not_after" in allow and len(mentioned) > 1 and re.search(r"(?:于|<=|≤)\s*#", plain):
        facts.append("按出现顺序核实前后日期")
        allow = {"not_after"}
    elif "sum" in allow and len(mentioned) >= 3:
        if re.search(r"#\s*(?:应当|应|须|必须)?\s*(?:等于|=|为)\s*#", plain):
            subjects = mentioned[:1]
        facts.append("合计列 " + mentioned[0] + "，另有 " + str(len(mentioned) - 1) + " 个分项待核对")
        allow = {"sum"}
    elif "equal" in allow and len(mentioned) == 2:
        facts.append("两列按原始值核对")
        allow = {"equal"}
    elif "nonnegative" in allow and re.search(
        r"负|(?:不小于|不得小于|>=|≥|大于等于)\s*0\s*[。;；]?\s*$", plain
    ):
        facts.append("包含零，另核实金额位数限制")
        allow = {"nonnegative"}
    choices = {label: code for label, code in options.items() if code in allow}
    return dict(
        clauses=[dict(role=k, text=v) for k, v in clauses], fields=mentioned, subjects=subjects, facts=facts
    ), choices

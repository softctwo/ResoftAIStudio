"""Trace policy excerpts to candidate fields, retaining evidence and review gaps.

All joins and text matches are local. A candidate is an aid to review only.
No wording here asserts applicability, legal interpretation or compliance.
"""

from __future__ import annotations

import csv
import datetime
import io
import json
import re
from collections import defaultdict

from .rule_conditions import BLANK_HINT
from .analysis_tools import _TRANSFORMS, _md, _report, _sample, _table
from . import volume_limits

_SIGNALS = (
    ("适用范围", r"适用|覆盖|范围|生效|施行|执行之日", "核对适用机构、起始批次和存量数据范围"),
    (
        "字段约束",
        r"标识|字段|唯一|必填|非空|为空|代码|缺失|取值|枚举|" + BLANK_HINT,
        "核实必填和禁填条件、代码表与唯一键范围",
    ),
    ("金额口径", r"金额|余额|小数|币种|单位|折算|汇率", "核实币种、换算单位及小数精度"),
    ("制度勾稽", r"核对|勾稽|一致|跨制度|比对", "按同一报告日和关联维度核对汇总值"),
    ("时限与交付", r"截止|日前|提交|完成|报送时间|时限", "落实交付物、负责人和复核日期"),
    ("变更影响", r"修订|调整|新增|废止|取消|变更|删除|替换", "定位受影响报表、数据映射和回归用例"),
)
_DATE = re.compile(r"(?<!\d)(\d{4})\s*[-年/]\s*(\d{1,2})\s*[-月/]\s*(\d{1,2})(?!\d)(?:\s*日)?")
_ARTICLE = re.compile(r"第[一二三四五六七八九十百千万零〇两0-9]+条(?:之[一二三四五六七八九十0-9]+)?")
_TOKEN = re.compile(r"[a-zA-Z_][a-zA-Z_0-9$#]*")
_CHECKS = (
    (
        "非空",
        r"(?<![非不])必填|不得为空|不能为空|不应为空|不允许为空|不得缺失|非空",
        "验证空值、空串和缺省值",
    ),
    ("禁填", BLANK_HINT, "按触发码和例外检查空串、空格、0 与占位文本，确认空值表示"),
    ("唯一", r"(?<!不)唯一|不得重复", "构造同键重复记录，核对唯一键粒度"),
    ("分转元", r"分(?:转换为|转为|转)元|以分为单位.*换算.*元", "用 1 分、100 分和负值复算单位转换"),
    ("精度", r"小数|精度|四舍五入", "核实舍入方式与边界小数"),
    ("枚举", r"限定为|枚举|取值范围|代码表", "验证合法值、未知码与失效码"),
    ("勾稽", r"勾稽|跨制度|汇总.+一致", "对齐报告期、维度和币种后复算"),
)
_HINTS = ("机构代码", "项目代码", "账户标识", "客户标识", "余额", "金额", "币种", "报告日", "业务日期")
_FIELDS = {
    "field": ("field", "字段名", "源字段", "字段英文名"),
    "label": ("label", "业务含义", "字段中文名", "中文名称"),
    "type": ("type", "字段类型", "源类型", "源字段类型"),
    "nullable": ("nullable", "是否可空", "可空"),
    "table": ("table", "sourceTable", "表名", "源表"),
    "aliases": ("aliases", "别名"),
}
_MAPPINGS = {
    "source": ("source", "sourceField", "源字段", "来源字段"),
    "target": ("target", "targetField", "目标字段", "目标字段英文名"),
    "type": ("type", "sourceType", "源类型", "源字段类型"),
    "transform": ("transform", "rule", "转换", "转换规则", "转换逻辑", "加工规则"),
    "label": ("label", "targetLabel", "目标字段中文名", "目标中文名"),
    "table": ("sourceTable", "源表", "来源表"),
    "destination": ("targetTable", "目标表"),
    "targetType": ("targetType", "目标字段类型", "目标类型"),
    "required": ("required", "必填", "是否必填"),
}


def _csv_records(text, name, schema, required, limit):
    data = _table(text, name, max_rows=limit)
    headers = {key: next((alt for alt in aliases if alt in data[0]), "") for key, aliases in schema.items()}
    missing = [key for key in required if not headers[key]]
    if missing:
        raise ValueError(f"{name} 缺少列 {', '.join(missing)}")
    # Keep real CSV start lines even when a quoted field contains a newline.
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff"), newline=""), strict=True)
    next(reader)
    index = 0
    start = reader.line_num + 1
    for values in reader:
        if values:
            row = data[index]
            yield {key: row.get(column, "").strip() for key, column in headers.items()} | {"row": start}
            index += 1
        start = reader.line_num + 1


def _dictionary(text):
    entries = defaultdict(list)
    names = set()
    for item in _csv_records(text, "数据字典", _FIELDS, ("field", "type", "label", "nullable"), 1500):
        key = item["table"].casefold(), item["field"].casefold()
        if not key[1] or key in names:
            raise ValueError(f"数据字典第 {item['row']} 行字段为空或在同一表内重复")
        names.add(key)
        if item["nullable"] not in ("是", "否", "待确认"):
            raise ValueError(f"数据字典第 {item['row']} 行 nullable 请填写是或否")
        entries[key[1]].append(item)
    return entries


def _mapping(text):
    if not text.lstrip().startswith("{"):
        return list(
            _csv_records(
                text,
                "IT-Mapping",
                _MAPPINGS,
                ("source", "target", "type", "transform"),
                volume_limits.scene_fields(),
            )
        )
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ValueError("工作簿映射快照不是有效的 JSON") from exc
    if not isinstance(data, dict) or data.get("format") != "mapping-v1":
        raise ValueError("不支持的映射快照格式")
    from .mapping_store import prepare

    rows = prepare(data.get("rows"))
    return [
        {
            "source": row.get("sourceField", ""),
            "target": row.get("targetField", ""),
            "type": row.get("sourceType", ""),
            "targetType": row.get("targetType", ""),
            "required": row.get("required", ""),
            "table": row.get("sourceTable", ""),
            "destination": row.get("targetTable", ""),
            "transform": row.get("rule", ""),
            "label": row.get("targetLabel", "") or row.get("targetName", ""),
            "sheet": row.get("sheet", ""),
            "row": row["rowNo"],
        }
        for row in rows
    ]


def _warning(code, message, action, **refs):
    return dict(code=code, message=message, action=action, **refs)


def _qualified(table, field):
    return f"{table}.{field}" if table and field else field


def _lineage(dictionary, mapping):
    targets = set()
    result = []
    for m in mapping:
        source = _qualified(m["table"], m["source"])
        target = _qualified(m["destination"], m["target"])
        if not target or target.casefold() in targets:
            raise ValueError(f"IT-Mapping 第 {m['row']} 行目标字段为空或重复")
        targets.add(target.casefold())
        candidates = dictionary.get(m["source"].casefold(), [])
        if m["table"]:
            scoped = [r for r in candidates if r["table"].casefold() == m["table"].casefold()]
            candidates = scoped or [r for r in candidates if not r["table"]]
        record = candidates[0] if len(candidates) == 1 else {}
        operation = m["transform"]
        derived = not m["source"] and operation.upper() in {
            "当期日期",
            "常量",
            "固定值",
            "置空",
            "NULL",
            "CONSTANT",
            "CURRENT_DATE",
        }
        issues = []
        if derived:
            if operation.upper() in {"置空", "NULL"} and m["required"].upper() in {"Y", "是", "必填", "1"}:
                issues.append(_warning("null_required", "必填目标字段被置空", "补充取值或核实必填条件"))
        elif len(candidates) > 1:
            issues.append(_warning("ambiguous_source", "多张表含同名源字段", "补充源表名以消除歧义"))
        elif not record:
            issues.append(_warning("missing_source", "字典缺失，需补录", "补全源字段的表名、类型和业务含义"))
        else:
            if not m["type"] or record["type"].upper() != m["type"].upper():
                issues.append(
                    _warning(
                        "type_mismatch",
                        f"类型不符，应核实 {m['type'] or '源类型'}",
                        "核对源表 DDL 及转换前类型",
                    )
                )
            if record["nullable"] == "待确认":
                issues.append(_warning("unknown_nullable", "可空性待确认", "请向数据提供方核对是否允许空值"))
            if record["nullable"] == "是":
                issues.append(
                    _warning("nullable", "源字段可空，需确认缺省处理", "核查是否允许缺失并补充空值测试")
                )
            if not record["label"]:
                issues.append(_warning("missing_label", "缺少业务定义", "补录字段含义后重查条款"))
        if operation in ("", "__MISSING_RULE__"):
            issues.append(_warning("missing_rule", "缺少转换口径", "填写取数或默认值规则"))
        if (
            operation.upper() == "CENTS"
            and m["type"]
            and not re.match(r"^(?:INT|BIGINT|SMALLINT|NUMBER|DECIMAL|NUMERIC)", m["type"], re.I)
        ):
            issues.append(_warning("unit_type", "分转元的源类型不是数值", "核实转换前的单位与类型"))
        result.append(
            dict(
                source=source,
                target=target,
                sourceField=m["source"],
                targetField=m["target"],
                sourceType=record.get("type", ""),
                mappedType=m["type"],
                nullable=record.get("nullable", ""),
                label=record.get("label", ""),
                aliases=record.get("aliases", ""),
                targetLabel=m["label"],
                targetType=m["targetType"],
                required=m["required"],
                derived=derived,
                transform=_TRANSFORMS.get(operation.upper(), operation),
                dictionaryRow=record.get("row"),
                mappingRow=m["row"],
                sheet=m.get("sheet", ""),
                warnings=issues,
                clauseIds=[],
            )
        )
    return result


def _dates(text):
    found = []
    for m in _DATE.finditer(text):
        raw = re.sub(r"\s+", "", m.group())
        try:
            date = datetime.date(*map(int, m.groups())).isoformat()
        except ValueError:
            date = None
        prefix = text[max(0, m.start() - 6) : m.start()]
        suffix = text[m.end() : m.end() + 6].strip()
        if suffix.startswith(("前", "之前", "截止")) or "截止" in prefix:
            role = "截止"
        elif suffix.startswith(("起", "生效", "施行")) or "生效" in prefix:
            role = "生效"
        else:
            role = "日期"
        found.append(dict(text=raw, date=date, role=role))
    return found


def _clauses(document):
    if len(document) > 50000:
        raise ValueError("请分批解读，每批最多 50000 个字符")
    clauses = []
    article = ""
    for line_no, line in enumerate(document.splitlines(), 1):
        for piece in re.split(r"(?<=[。！？；])", line):
            text = piece.strip()
            if not text:
                continue
            if match := _ARTICLE.match(text):
                article = match.group()
            topics = [(label, action) for label, regex, action in _SIGNALS if re.search(regex, text)]
            checks = [(label, action) for label, regex, action in _CHECKS if re.search(regex, text)]
            clauses.append(
                dict(
                    id=f"P{len(clauses) + 1:03}",
                    line=line_no,
                    article=article,
                    text=text,
                    dates=_dates(text),
                    topics=[label for label, _ in topics],
                    constraints=[label for label, _ in checks],
                    action="。".join(action for _, action in topics) or "人工确认业务范围和实施要求",
                    tests=[action for _, action in checks],
                    targets=[],
                )
            )
            if len(clauses) > 500:
                raise ValueError("每批最多解析 500 个条款片段，请分批处理")
    if not clauses:
        raise ValueError("发文正文不能为空")
    return clauses


def _terms(field):
    for key, reason in (
        ("targetField", "目标字段名"),
        ("sourceField", "源字段名"),
        ("label", "字典业务含义"),
        ("targetLabel", "目标业务含义"),
    ):
        word = field[key].strip()
        if word:
            yield word, reason
    for alias in field["aliases"].split("|"):
        if alias.strip():
            yield alias.strip(), "字典别名"
    label = field["label"]
    for hint in _HINTS:
        if hint in label:
            yield hint, "业务词线索"


def _scope_checks(text, links):
    """Associate comma-separated requirements with their nearest named fields."""
    if not links:
        return
    groups = re.split(r"[，,]", text)
    if len(groups) > 256:
        # An unusually long enumeration cannot be reliably assigned to fields.
        return
    owners = []
    for group in groups:
        tokens = {t.casefold() for t in _TOKEN.findall(group)}
        owners.append(
            [
                edge
                for edge in links
                if (
                    edge["matched"].casefold() in tokens
                    if _TOKEN.fullmatch(edge["matched"])
                    else edge["matched"] in group
                )
            ]
        )
    current = []
    for group, matches in zip(groups, owners):
        if matches:
            current = matches
        if re.search("关键字段|以上字段|上述字段|所有字段", group):
            current = links
        for label, pattern, action in _CHECKS:
            if re.search(pattern, group):
                selected = current
                if label == "禁填" and re.search(r"(?:当|若).+?时", group):
                    # Never mark the antecedent as prohibited in a clause without a comma.
                    subject = re.split(r"(?:当|若).+?时", group, maxsplit=1)[1]
                    selected = [edge for edge in current if edge["matched"].casefold() in subject.casefold()]
                for edge in selected:
                    if label not in edge["constraints"]:
                        edge["constraints"].append(label)
                        edge["tests"].append(action)


def _link(clauses, fields):
    impact = []
    warnings = []
    lookup = [list(_terms(field)) for field in fields]
    for clause in clauses:
        first = len(impact)
        raw = clause["text"]
        tokens = {name.casefold() for name in _TOKEN.findall(raw)}
        for field, terms in zip(fields, lookup):
            for term, basis in terms:
                match = (
                    term.casefold() in tokens if _TOKEN.fullmatch(term) else len(term) >= 2 and term in raw
                )
                if match:
                    break
            else:
                continue
            if len(impact) >= 4000:
                raise ValueError("候选条款关联超过 4000 条，请缩小映射或文档范围")
            field["clauseIds"].append(clause["id"])
            clause["targets"].append(field["target"])
            impact.append(
                dict(
                    clauseId=clause["id"],
                    line=clause["line"],
                    source=field["source"],
                    target=field["target"],
                    derived=field["derived"],
                    basis=basis,
                    matched=term,
                    mappingRow=field["mappingRow"],
                    dictionaryRow=field["dictionaryRow"],
                    sheet=field["sheet"],
                    transform=field["transform"],
                    constraints=[],
                    tests=[],
                )
            )
        _scope_checks(raw, impact[first:])
        affects_field = bool(clause["targets"] or {"字段约束", "金额口径"}.intersection(clause["topics"]))
        clause["fieldRelated"] = affects_field
        refs = dict(clauseId=clause["id"], line=clause["line"])
        if not clause["topics"] and not clause["targets"]:
            warnings.append(
                _warning("unclassified", "未识别实施主题", "核对是否为标题或需单独分派的条款", **refs)
            )
        if affects_field and not clause["targets"]:
            warnings.append(
                _warning(
                    "unmapped_clause",
                    "字段要求未关联到映射",
                    "核查字段别名、缺失映射或缺少的字典记录",
                    **refs,
                )
            )
        if any(date["date"] is None for date in clause["dates"]):
            warnings.append(_warning("invalid_date", "存在无效日历日期", "核对原文日期和批次安排", **refs))
    return impact, warnings


def _matrix(impact, clauses, fields, warnings):
    relevant = [c for c in clauses if c["fieldRelated"]]
    linked = sum(bool(c["targets"]) for c in relevant)
    attributed = sum(bool(f["dictionaryRow"]) for f in fields)
    inputs = sum(not f["derived"] for f in fields)
    referenced = sum(bool(f["clauseIds"]) for f in fields)
    clean = sum(not f["warnings"] for f in fields)
    coverage = dict(
        fieldClauses=len(relevant),
        linkedClauses=linked,
        targets=len(fields),
        dictionaryHits=attributed,
        sourceRequired=inputs,
        referencedTargets=referenced,
        cleanTargets=clean,
    )
    counts = [
        ("字段条款关联", linked, len(relevant), "至少关联一个候选目标字段"),
        ("字典可追溯", attributed, inputs, "仅统计需查找源字段的映射，剔除常量和系统取值"),
        ("目标字段有条款线索", referenced, len(fields), "在当前原文中命中名称或业务词"),
        ("字典核查无提示", clean, len(fields), "类型、含义及可空性等基础核查"),
    ]
    yield coverage
    yield (
        "覆盖情况",
        ["检查范围", "命中", "总数", "覆盖率", "口径"],
        [
            [label, str(count), str(total), f"{count / total:.1%}" if total else "—", note]
            for label, count, total, note in counts
        ],
    )
    index = {c["id"]: c for c in clauses}
    links = []
    for edge in impact:
        clause = index[edge["clauseId"]]
        link = f"{edge['sheet'] or '映射'} 第 {edge['mappingRow']} 行"
        location = f"{edge['clauseId']} · 第 {edge['line']} 行"
        if clause["article"]:
            location += " · " + clause["article"]
        links.append(
            [
                location,
                f"{edge['basis']}「{edge['matched']}」",
                edge["target"],
                edge["source"] or "—",
                f"第 {edge['dictionaryRow']} 行"
                if edge["dictionaryRow"]
                else ("无需源字段" if edge["derived"] else "待核实"),
                link,
                edge["transform"] or "—",
                "。".join(edge["tests"]) or ("核实字段适用范围" if clause["tests"] else clause["action"]),
            ]
        )
    for c in relevant:
        if not c["targets"]:
            links.append([f"{c['id']} · 第 {c['line']} 行", "未关联", "—", "—", "—", "—", "—", c["action"]])
    yield (
        "条款与字段影响矩阵",
        ["条款位置", "匹配依据", "目标字段", "源字段", "字典定位", "映射定位", "转换口径", "建议复核"],
        links,
    )
    yield (
        "复核事项",
        ["位置", "核查提示", "跟进动作"],
        [
            [
                f"{w['clauseId']} · 第 {w['line']} 行"
                if w.get("clauseId")
                else (f"{w['target']} · 映射第 {w['mappingRow']} 行" if w.get("target") else "输入材料"),
                w["message"],
                w["action"],
            ]
            for w in warnings
        ],
    )
    yield (
        "时点清单",
        ["条款", "位置", "日期原文", "日历日期", "用途线索"],
        [
            [c["id"], f"第 {c['line']} 行", d["text"], d["date"] or "日期无效", d["role"]]
            for c in clauses
            for d in c["dates"]
        ],
    )


def _append(result, sections):
    def line(values):
        return "| " + " | ".join(_md(x) for x in values) + " |"

    content = []
    result["sections"] = []
    for title, columns, rows in sections:
        if not rows:
            continue
        result["sections"].append(dict(title=title, columns=columns, rows=rows[:100], total=len(rows)))
        content.extend(["", f"## {title}", "", line(columns), line(["---"] * len(columns))])
        content.extend(line(row) for row in rows)
    result["content"] += "\n" + "\n".join(content) + "\n"


def run(kind, params):
    policy = kind == "policy"
    document = params.get("document", _sample("policy.txt"))
    mapping = params.get("mapping", _sample("mapping.csv"))
    dictionary = params.get("dictionary", _sample("dictionary.csv"))
    sample_doc = document.strip() == _sample("policy.txt")
    sample_inputs = mapping.strip() == _sample("mapping.csv") and dictionary.strip() == _sample(
        "dictionary.csv"
    )
    notices = []
    if policy and not dictionary.strip() and not mapping.strip():
        notices.append(
            _warning("document_only", "仅解读原文，未关联源字段", "核对需求时选择本项目的字典和取数场景")
        )
        fields = []
    elif policy and not (dictionary.strip() and mapping.strip()):
        raise ValueError("请一起提供字典和映射，或同时留空仅解读原文")
    elif policy and not sample_doc and sample_inputs:
        notices.append(
            _warning("sample_fields", "字典与映射仍为演练样例，已跳过关联", "导入项目字典和映射后重新解读")
        )
        fields = []
    else:
        fields = _lineage(_dictionary(dictionary), _mapping(mapping))
    if not policy and not document.strip():
        clauses = []
    elif not policy and sample_doc and not sample_inputs:
        notices.append(_warning("sample_policy", "发文仍为演练稿，已跳过条款关联", "导入项目发文后重新分析"))
        clauses = []
    else:
        clauses = _clauses(document)
    if not sample_inputs and (
        mapping.strip() == _sample("mapping.csv") or dictionary.strip() == _sample("dictionary.csv")
    ):
        notices.append(
            _warning(
                "mixed_sample",
                "项目材料中仍有一份演练字典或映射",
                "请核对输入来源，避免将演练字段用于项目决策",
            )
        )
    impact, gaps = _link(clauses, fields)
    by_target = {f["target"]: f for f in fields}
    for edge in impact:
        field = by_target[edge["target"]]
        mismatch = None
        if "分转元" in edge["constraints"] and field["transform"] in {"原值映射", "直取", "直接映射"}:
            mismatch = _warning(
                "unit_conflict", "发文提及分转元，当前映射为直取", "核实源字段实际单位与转换逻辑"
            )
        elif "非空" in edge["constraints"] and field["transform"].upper() in {"NULL", "置空"}:
            mismatch = _warning("null_conflict", "发文提及非空，当前映射为置空", "确认适用条件并补充取数规则")
        elif "禁填" in edge["constraints"] and (
            field["required"].upper() in {"Y", "是", "必填", "1"}
            or field["transform"].upper() in {"常量", "固定值", "当期日期", "CURRENT_DATE", "CONSTANT"}
        ):
            mismatch = _warning(
                "blank_conflict",
                "发文提及禁填，当前映射要求必填或固定赋值",
                "核实适用场景、触发码、授权例外和接口空值表示，按同一业务键试算",
            )
        if mismatch and not any(w["code"] == mismatch["code"] for w in field["warnings"]):
            field["warnings"].append(mismatch | {"clauseId": edge["clauseId"], "line": edge["line"]})
    warnings = (
        notices
        + gaps
        + [
            w
            | dict(
                target=f["target"],
                source=f["source"],
                dictionaryRow=f["dictionaryRow"],
                mappingRow=f["mappingRow"],
            )
            for f in fields
            for w in f["warnings"]
        ]
    )
    sections = _matrix(impact, clauses, fields, warnings)
    coverage = next(sections)
    disclaimer = "关联来自字段名、字典含义和业务词，需逐条确认。覆盖率只描述输入材料中的候选关系。"
    if policy:
        topics = {topic for c in clauses for topic in c["topics"]}
        dates = {d["text"] for c in clauses for d in c["dates"]}
        review = len({w["clauseId"] for w in gaps})
        rows = [
            [
                f"第 {c['line']} 行",
                "、".join(c["topics"]) or ("字段线索" if c["targets"] else "待研判"),
                c["text"],
                "、".join(d["text"] for d in c["dates"]) or "—",
                c["action"],
                c["id"],
                "、".join(c["targets"]) or ("待关联" if c["fieldRelated"] else "—"),
            ]
            for c in clauses
        ]
        result = _report(
            kind,
            "监管发文实施解读",
            f"按原文定位 {len(rows)} 个片段，{coverage['fieldClauses']} 个涉及字段，"
            f"其中 {coverage['linkedClauses']} 个有关联线索。{review} 个片段待研判。",
            [("条款片段", len(rows)), ("实施主题", len(topics)), ("日期线索", len(dates))],
            ["原文位置", "主题", "条款原文", "日期线索", "实施建议", "编号", "候选目标字段"],
            rows,
            [
                "按原文行号和条号定位片段",
                "提取约束、识别时限并校验日历日期",
                "关联字典和映射，列出未覆盖条款",
            ],
            review,
            disclaimer,
        )
    else:
        review = len(fields) - coverage["cleanTargets"]
        rows = [
            [
                f["target"],
                f["source"] or "—",
                f["label"] or "—",
                f["sourceType"] or "—",
                f["transform"] or "—",
                "、".join(f["clauseIds"]) or "—",
                f"第 {f['mappingRow']} 行",
                "，".join(w["message"] for w in f["warnings"]) or "匹配",
            ]
            for f in fields
        ]
        result = _report(
            kind,
            "元数据业务分析",
            f"{len(fields)} 个目标字段中有 {coverage['sourceRequired']} 个需要源字典，{coverage['dictionaryHits']} 个可追溯，"
            f"{coverage['referencedTargets']} 个有关联条款，{review} 个需业务确认。",
            [("目标字段", len(rows)), ("字典命中", coverage["dictionaryHits"]), ("待确认", review)],
            ["目标字段", "源字段", "业务含义", "源类型", "转换口径", "关联条款", "映射定位", "核查意见"],
            rows,
            ["按源表和字段关联字典", "核对类型、可空性及业务定义", "追溯条款并生成复核清单"],
            review,
            disclaimer,
        )
    _append(result, sections)
    if not policy and clauses:
        _appendix = [(f"{c['id']} · 第 {c['line']} 行", c["text"]) for c in clauses]
        result["content"] += (
            "\n## 条款原文索引\n\n" + "\n".join(f"- {key}　{_md(text)}" for key, text in _appendix) + "\n"
        )
    result.update(impact=impact, clauses=clauses, lineage=fields, coverage=coverage, warnings=warnings)
    return result

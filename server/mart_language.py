"""Evidence for Chinese questions over one approved view.

Keep physical names separate from literal codes. Comparisons are recognized before
intent classification. A local model can propose an operation but cannot add a
condition or use an unmentioned dimension.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from .workbench import checked

HELP = "未能无歧义地解析。可试“按机构和币种汇总余额”“统计笔数”“查重复借据号”或用本机模型解析，范围请在上方选择"
MAX_FILTERS = 4

# Literal codes are kept in the original case. Only a spoken zero is normalized.
CODE = r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,47}"
SLOT = r"@([0-9]+)@"

WORD = {
    "大于等于": ">=",
    "大于或等于": ">=",
    "小于或等于": "<=",
    "不高于": "<=",
    "不少于": ">=",
    "不多于": "<=",
    "不大于": "<=",
    "多于": ">",
    "少于": "<",
    "不低于": ">=",
    "不小于": ">=",
    "至少": ">=",
    "小于等于": "<=",
    "不超过": "<=",
    "至多": "<=",
    "大于": ">",
    "超过": ">",
    "高于": ">",
    "小于": "<",
    "低于": "<",
    "不等于": "!=",
    "等于": "=",
    "为": "=",
    "是": "=",
    "≥": ">=",
    "≤": "<=",
    "≠": "!=",
    "等于或大于": ">=",
    "等于或小于": "<=",
}
COMPARISON = "(" + "|".join(sorted(WORD, key=len, reverse=True)) + r"|>=|<=|!=|=|>|<)"
OPERAND = (
    rf"(-[0-9]+(?:\.[0-9]+)?|{CODE}|"
    r"(?!空|哪|多少|零|负数|正数|已填|未填|缺失|[零一二三四五六七八九十百千万]+元)[\u4e00-\u9fff]{1,16}?(?=的|且|并且|[?？。]?$))"
)
UNIT = r"(亿元|万元|千元|元|分(?!组)|万|亿|%)?"


@dataclass(frozen=True)
class Evidence:
    prompt: str
    tagged: str
    filters: list[dict[str, str]]
    mentions: tuple[str, ...]


def question(raw):
    text = checked(raw, 240)
    if not text or re.search(
        r"删除|清空|新增|插入|建表|变更|修改|更改|更新|写入|授权|覆盖|重置|执行|导入|导出|绕过|忽略|上传|下载|口令|密码|脚本|改成|改为|删掉|移除|清除|撤销|设为|覆盖|替换|"
        r"今天|昨天|去年|明天|本月|上月|下月|本季|上季|上期|今年|昨晚|全年|近[一二三四五六七八九十0-9]|最近|跨期|全部批次|所有批次|其他机构|[0-9]{4}[-年/]|[0-9]{8}(?:这天|日|那天)|"
        r"[@§;；'\"{}()\[\]#\\]|--|/\*|[0-9][,，][0-9]|不是|不要|排除|之外|不属于|不含|去掉|除了|不考虑|剔除|"
        r"(?i:\b(?:select|update|delete|insert|merge|drop|alter|create|truncate|grant|execute|union|with|pragma|attach|sql)\b)",
        text,
    ):
        raise ValueError(
            "仅支持当前报告日、机构和批次的只读中文查询，不能执行 SQL、修改、导出或变更范围"
        )
    if re.search(
        r"或者|或是|二选一|模糊|包含|开头|结尾|之间|区间|范围内|环比|同比|相差|相同|多少次|过一次|仅一次|前缀|后缀|最多|最少|(?<!空值)占比",
        text,
    ):
        raise ValueError(
            "当前问法涉及范围、比例、模糊匹配或组合计算，请改用明确的单项统计"
        )
    return text


def spoken(prompt):
    """Idioms that have an explicit operation or a clear subject."""
    s = re.sub(
        r"本批次|当前批次|本次跑批|这批数据|这次跑批|这次的?数据|本次", "", prompt
    )
    s = re.sub(
        r"(?:每|各)(?:一)?(?:个|家|种|类)?(?=机构|产品|币种|货币|风险分类|五级分类)",
        "按",
        s,
    )
    s = re.sub(r"贷款总余额|本金总余额|总的贷款余额|(?<!汇)总余额", "余额合计", s)
    s = re.sub(r"有?多少张借据", "多少笔借据", s)
    s = re.sub(r"(?<!一)共有?(?=多少[笔条行])", "", s)
    s = re.sub(r"不为空值?|非空值?|有值|已填写|已填报", "已填", s)
    s = re.sub(r"填报率|填写率|已填(?:的?比例|占比)", "已填率", s)
    s = re.sub(
        r"总贷款笔数|贷款笔数|借据笔数|借据数|贷款数量|贷款总笔数|贷款数(?!据)|记录总数|总笔数",
        "笔数",
        s,
    )
    s = re.sub(r"未填写|没填(?:写)?|没有填(?:写)?|没填上|没有录入", "未填", s)
    s = re.sub(
        r"缺失比例|未填比例|空值比例|为空的?占比|缺失率|空白率|未填率|空值占比",
        "空值率",
        s,
    )
    s = re.sub(r"多少个不同的?|多少个不重复的?", "多少种", s)
    s = re.sub(r"有重复的?吗|有没有重复(?:的)?|是否重复|有没有重号|重复了", "重复", s)
    s = re.sub(r"加起来是?多少", "合计", s)
    s = re.sub(r"前\s*([0-9一二两三四五六七八九十]+)\s*名", r"前\1笔", s)
    return s


def _zero(s, value):
    if not value:
        return s
    pattern = re.escape(value)
    s = re.sub(pattern + r"(?:为|是)?负(?:数|值|(?=的|[?？。]|$))", value + "<0", s)
    s = re.sub(pattern + r"(?:为|是)?正(?:数|值|(?=的|[?？。]|$))", value + ">0", s)
    return re.sub(
        pattern + COMPARISON + "零(?=[元分的，,。?？]|$)",
        lambda m: value + m[1] + "0",
        s,
    )


def _abbr(s, markers):
    """Allow '机构001', '001机构' and named business codes, never bare numbers."""
    for role in ("org", "key", "second", "product", "currency", "state"):
        slot = markers.get(role)
        if not slot:
            continue
        tail = r"(?=\s*(?:$|[\u4e00-\u9fff，,？?。]))"
        s = re.sub(re.escape(slot) + f"({CODE})" + tail, lambda m: slot + "=" + m[1], s)
        if role == "org":
            s = re.sub(
                r"(?<![A-Za-z0-9_@.=<>≥≤≠-])([0-9]{1,16})" + re.escape(slot),
                lambda m: slot + "=" + m[1],
                s,
            )
    return s


def evidence(view, roles, text, tagged):
    names = view["columns"]
    tagged = re.sub(r"以(@\d+@)为单位", r"按\1", tagged)
    # A repeated code is one group, not a count of excess rows. Never
    # silently answer a row-level request with grouped identifiers.
    if re.search(r"(?<!不)重复|重号", tagged) and re.search(
        r"几[笔条行]|多少[笔条行]|[笔条行]数|明细|记录|详情|数量|前[0-9一二两三四五六七八九十]+[笔条行]",
        tagged,
    ):
        raise ValueError(
            "请明确重复口径。用“查重复借据号”列出重复编号和各自笔数，再选择一组查看明细"
        )
    if re.search(
        r"(?:哪些|哪些个|哪几家|哪个)@\d+@的?@\d+@(?:[=<>]|为|是|超过|大于|小于|高于|低于)",
        tagged,
    ):
        raise ValueError(
            "请明确是筛选单笔明细还是比较分组合计。查单笔可用“余额小于0的明细”"
        )
    markers = {role: f"@{names.index(col)}@" for role, col in roles.items()}
    s = re.sub(r"(?<=@)\s+|\s+(?=@)", "", tagged)
    s = re.sub(r"(?<=[0-9])\s+(?=亿元|万元|千元|元|分|万|亿|%)", "", s)
    s = _zero(s, markers.get("value"))
    # Allow padding around a comparator. Never join two words or adjacent numbers.
    s = re.sub(SLOT + r"\s*" + COMPARISON + r"\s*", lambda m: f"@{m[1]}@{m[2]}", s)
    s = _abbr(s, markers)
    matches = list(re.finditer(SLOT + COMPARISON + OPERAND + UNIT, s))
    if len(matches) > MAX_FILTERS:
        raise ValueError(f"一次至多支持 {MAX_FILTERS} 个同时成立的筛选条件")
    filters = []
    for i, m in enumerate(matches):
        col, op, val, unit = names[int(m[1])], WORD.get(m[2], m[2]), m[3], m[4]
        if i and not re.fullmatch(
            r"\s*(?:并且|而且|且|同时|并|，|,)\s*", s[matches[i - 1].end() : m.start()]
        ):
            raise ValueError("多个条件请用“且”连接，不支持或条件")
        if col in (roles["day"], roles["batch"]):
            raise ValueError("请使用上方的报告日和 ETL 批次选择范围")
        if re.search(
            r"或|且|超过|小于|大于|合计|汇总|等于|低于|筛选|包含|统计|排除", val
        ):
            raise ValueError("筛选值含有歧义，请明确列、方向和值")
        if unit and (view["unit"] != unit or col != roles.get("value")):
            raise ValueError("请使用视图原始金额单位进行筛选")
        filters.append(dict(field=col, operator=op, operand=val))
    if matches:
        tail = s[matches[-1].end() :]
        # A final blank check is the requested statistic. Its denominator
        # is all records satisfying the preceding predicates.
        tail = re.sub(
            r"^\s*(?:并且|且|同时)\s*(?=@\d+@(?:为空|空值|未填|已填|缺失))", "", tail
        )
        s = s[: matches[0].start()] + "的" + tail
    if re.search(
        r"[>=<≥≤≠]|或者|或|而且|[且并]|至少|至多|以上|以下|超过|少于|多于|低于|高于|小于|大于|等于|负数|正数|[0-9]+(?:万|亿|千|元|分|%)",
        s,
    ):
        raise ValueError("请明确各筛选列、比较方向和阈值，多个条件用“且”连接")
    mentions = tuple(names[int(i)] for i in re.findall(SLOT, s))
    return Evidence(text, s, filters, mentions)


def first(filters):
    return filters[0] if filters else dict(field="", operator="", operand="")


def permit_model(proof):
    """Reject unexpressed conditions and unknown field names before local inference."""
    if "已填" in proof.tagged:
        raise ValueError(
            "请使用“按机构统计风险分类已填率”或“风险分类非空的笔数”等明确问法"
        )
    if len(proof.filters) > 1:
        raise ValueError("请用“机构为001 且 产品为P1 的明细”一类写法")
    residue = re.sub(SLOT, "列", proof.tagged)
    if re.search(
        r"[A-Za-z0-9]|前[一二三四五六七八九十]|未识别|不计|不包括|只要|不算|之外|以外|人民币|美元|欧元|外币|本币|正好",
        residue,
    ):
        raise ValueError("问题包含未能绑定的代码、数量或范围，请明确字段和筛选条件")
    if re.search(r"(?:按照|按(?!照)|根据|以)(?!列|下|上)", re.sub(r"\s+", "", residue)):
        raise ValueError("分组条件包含未授权或未识别字段，请核对视图列名")
    if re.search(r"笔数和列|列和笔数", residue):
        raise ValueError("请明确要统计笔数还是汇总金额")
    # Free phrasing is allowed around a fixed business vocabulary, but an
    # unknown population or dimension must never disappear into a suggestion.
    words = (
        "想知道|想了解|能不能|可不可以|帮忙|显示|告诉|知道|给我|同事|领导|想看|分析|看看|看一下|看下|列出|查询|"
        "检查|查下|看到|找出|找一下|帮我|查看|希望|麻烦|请问|获取|提供|清单|那些|哪些|哪几条|是多少|到底|"
        "多少|什么|总共|一共|总计|全体|全部|所有|合计|汇总|平均|最大|最小|最高|最低|均值|求和|记了|"
        "加起来|合起来|多大|不重复|重复|去重|空值率|为空|空值|未填|缺失|有几|重号|一笔|情况|当前|"
        "按照|按|根据|分组|维度|分别|排序|排一下|逐笔|统计|分布|计算|分开|分成|笔数|数量|明细|记录|列表|"
        "业务|数据|贷款|借据|报表|这里|这些|当中|怎么|一览|是多少|需要|是不是|是否|看看|然后|"
        "[列我请这的有几条笔行个种各每吗啊了呢吧么与和能否给想是查看把、?？。！，,\\s]"
    )
    if re.sub(words, "", residue):
        raise ValueError("问题包含未识别业务口径，请用已授权字段明确描述，未调用模型")


def check_model(view, roles, proof, result):
    """A proposed operation must preserve both the field inventory and comparison direction."""
    f = first(proof.filters)
    if (result["filterField"], result["operator"], result["operand"]) != (
        f["field"],
        f["operator"],
        f["operand"],
    ):
        raise ValueError("条件列、比较方向或阈值与原问题不一致，已阻止执行")
    field, groups, kind = result["field"], result["groups"], result["operation"]
    if (
        not isinstance(groups, list)
        or not isinstance(kind, str)
        or not isinstance(field, str)
        or any(not isinstance(g, str) for g in groups)
        or result["limit"] != 100
    ):
        raise ValueError("模型改变了操作、范围或展示上限，请明确问法")
    used = set(groups)
    if field:
        used.add(field)
    if set(proof.mentions) != used:
        raise ValueError("模型所选的字段与问题不一致，请核对视图列和统计口径")
    tagged = proof.tagged
    if groups and not re.search(r"按|根据|分组|分开|维度|分布|每|各", tagged):
        raise ValueError("问题没有明确要求该分组")
    if re.search(r"按照?@|根据@|分组|维度|分开|分布", tagged) and not groups:
        raise ValueError("未保留问题中的分组，请使用“按机构统计笔数”等写法")
    # A total, blank count and list of empty records answer different questions.
    operations = [
        ("nullRate", r"空值率|缺失率|未填率|空白率|空值占比"),
        ("nullCount", r"(?:未填|为空|缺失|空值).*?(?:多少|几|笔数|记录数|数量)"),
        ("empty", r"未填|为空|缺失|空值"),
        ("distinct", r"去重|不重复|几种|多少种"),
        ("duplicate", r"重复|重号"),
        ("avg", r"平均|均值"),
        ("sum", r"合计|汇总|加起来|总额|总和|合起来|求和"),
        ("max", r"最高|最大"),
        ("min", r"最低|最小"),
        ("count", r"多少[笔条行]|几[笔条行]|笔数|记录数|数量"),
        ("detail", r"明细|记录|逐笔|清单|列表|列出|哪些"),
    ]
    expected = next(
        (op for op, pattern in operations if re.search(pattern, tagged)), None
    )
    if kind != expected:
        raise ValueError("模型建议与问题中的统计方式不一致，请明确操作")
    for marker in re.finditer(r"(?:按照?|根据)(@\d+@(?:(?:和|与|、)@\d+@)*)", tagged):
        mentioned = [view["columns"][int(i)] for i in re.findall(SLOT, marker[1])]
        if not set(mentioned) <= set(groups):
            raise ValueError("模型遗漏了问题中的分组列，请核实统计口径")
    if kind in ("avg", "sum", "min", "max") and field != roles.get("value"):
        raise ValueError("请核实统计目标金额列")

"""Explainable triage based on verified tool signals and a small vocabulary of implementation faults."""

from __future__ import annotations
import json
from collections import Counter

from . import local_model

# The model may order observed categories. Project strings and source values never enter its prompt.
GUIDES = {
    "重复与粒度": (
        "主键重复|唯一|重复|多对多|一对多|去重|重复键|重复装载|粒度|幂等",
        "按最小业务粒度回查相同键的全部源行，比较关联前后行数和重跑前后的装载批号。",
        "明确主键及版本选择条件，约束维表关联基数，复核重复装载的撤销与重跑策略。",
        "覆盖同键多版本、关联表多条和重复装载，验证重复键可定位，合法分户明细不被误删。",
    ),
    "禁填字段带值": (
        "禁填|不得填报|多余填报|应留空|应为空|禁止填写",
        "对照触发码、例外和原始报文，检查空格、零、占位值和不适用业务被默认赋值的情况。",
        "核实填报说明及业务凭据，定位默认值、转换或人工带入环节。保留原始数据和处理依据。",
        "用触发、未触发、例外与条件未知四类样本复测，确认合法值没有被错误清空。",
    ),
    "关键值缺失": (
        "必填|缺失主键|主键缺失|缺少主键|非空|为空|空值|缺少必填|空键|不能为空",
        "按源行检查空串、空格和空值，区分源系统缺失、左关联未命中和条件必填口径。",
        "保留缺值标记，记录关联未命中的业务键，按确认条件配置必填校验。",
        "分别使用有值、缺值、纯空格和条件不适用的样本验证，输出错误行及条件依据。",
    ),
    "码值与字典": (
        "字典|码值|码表|枚举|转码|映射值|编码转换|币种代码|机构代码|旧代码|前导零|未换码",
        "核对源代码、字典有效期和目标值，区分未命中、跨期变动、列被转成数值三种情况。",
        "按报告日选择生效字典，以文本处理代码，单独登记未命中与同键多义。",
        "覆盖有效值、无效值、前导零、新旧代码边界和一对多映射，未命中记录均可追溯。",
    ),
    "单位与方向": (
        "单位偏差|符号相反|金额单位|分转元|万元|倍数|倍率|借贷方向|符号|反向|冲销",
        "比较差异绝对值比例及方向，逐步核对源单位、转换表达式、借贷标记和目标单位。",
        "统一计量单位与方向转换位置，将异常比例和符号反转按业务键单列。",
        "核对分、元、万元及正负、零值和冲销样本，确认转换只执行一次。",
    ),
    "金额与加总": (
        "汇总|舍入|尾差|金额差异|金额无效|加总|余额|金额|不平|精度|小数位|合计|漏计|抵销",
        "按机构、报告日和币种拆解差额，逐笔比较加总表达式、舍入时点及正负抵销。",
        "统一精度与舍入阶段，校验分项完整性，在总额一致时仍保留逐笔差异。",
        "使用尾差、漏项和等额反向差异样本，逐笔金额、组内笔数和汇总金额均可对账。",
    ),
    "日期与时点": (
        "报告日|日期|营业日|到期日|起息日|时点|自然日|跨期|月末|节假日|截止日|时间戳|过账日",
        "对照业务日期、系统日期、日终批次和自然日边界，确认历史快照是否处于同一时点。",
        "显式传递报告日与日历版本，对跨期、节假日和日切前后的交易逐项留痕。",
        "覆盖闰年、月末、节假日以及日终两侧的记录，验证日期格式和纳入期间。",
    ),
    "范围与漏数": (
        "本次缺失|基准缺失|仅历史报送|仅本次|范围|遗漏|漏报|漏数|多报|未报|过滤|增量|撤销|销户|终止|未抽取|多出",
        "对比源表至报表各阶段的键集合和排除条件，回看增量边界、撤销交易和状态变更。",
        "保留每个筛选条件的进出笔数及例外明细，复核补数和增量去重策略。",
        "验证应入、应出、跨批次变更、撤销和重复补数样本，任一缺失均能回溯过滤步骤。",
    ),
    "结构与类型": (
        "类型|列宽|长度|超长|截断|字段变更|移除|元数据|列名|类型转换|结构变更|字段不存在",
        "逐版核对源字段类型、长度和可空性，检查受影响的映射、关联键及下游字段。",
        "更新字典及工作簿版本，增加转换前的长度、类型和溢出检查并保留异常行。",
        "覆盖边界长度、超长、类型变化、列缺失及历史版本，验证下游输出及错误提示。",
    ),
    "发布与运行": (
        "部署|回退|启动|健康检查|运行环境|制品|安装|回滚|环境差异|运行失败",
        "对照预检版本、制品摘要、运行日志和健康回执，核实变更前的可用版本。",
        "复核前置条件及回退路径，区分应用健康、数据完整性和业务验证。",
        "在隔离环境验证正常发布、失败回退及重新验证，保留每步回执和业务抽样结论。",
    ),
    "业务口径": (
        "口径|条款|制度|勾稽|定义|监管要求|归属|分类依据|适用条件",
        "对照适用条款版本、业务定义、豁免条件及两个制度统计范围，明确需确认的差别。",
        "记录业务确认结论、生效期间和适用范围，关联到映射版本与校验依据。",
        "覆盖口径内外及边界记录，按已确认条款复测，保留实际依据和例外说明。",
    ),
    "待研判": (
        "",
        "先核对原始证据与复现步骤，定位最早出现差异的处理阶段。",
        "记录可重复的核查步骤和处理前后结果。",
        "同一组样本完成修复前后对照，列明待确认的范围及例外。",
    ),
}
LAYERS = ["源系统数据", "采集与传输", "数据仓库", "取数与映射", "报送产品", "测试与环境", "业务口径", "其他"]
CHECKS = {
    "跨表勾稽": "业务口径",
    "required": "关键值缺失",
    "required_if": "关键值缺失",
    "required_when": "关键值缺失",
    "blank": "禁填字段带值",
    "blank_when": "禁填字段带值",
    "unique": "重复与粒度",
    "unique_with": "重复与粒度",
    "money": "金额与加总",
    "nonnegative": "单位与方向",
    **{k: "单位与方向" for k in ("number_le", "number_ge", "number_lt", "number_gt")},
    "decimal": "金额与加总",
    "sum": "金额与加总",
    "date": "日期与时点",
    "date8": "日期与时点",
    "not_after": "日期与时点",
    "enum": "码值与字典",
    "length": "结构与类型",
}
NAMES = list(GUIDES)


def info(theme):
    _, check, action, test = GUIDES[theme]
    return dict(theme=theme, check=check, action=action, test=test)


def classify(row):
    reason = row["batch"] or row["extract"] or ""
    values = [(reason, 10), (row["title"], 5), (row["cause"] or "", 4), (row["area"] or "", 1)]
    scores = Counter()
    hits = {}
    fixed = CHECKS.get(row["rule"])
    if fixed:
        scores[fixed] += 16
        hits[fixed] = ["测试规则"]
    if row["metadata"]:
        scores["结构与类型"] += 8
        hits["结构与类型"] = ["字典变更"]
    if row["kind"] in ("deploy", "ssh", "package"):
        scores["发布与运行"] += 10
        hits["发布与运行"] = ["发布记录"]
    for theme, entry in GUIDES.items():
        if theme == "待研判":
            continue
        for text, weight in values:
            if not text:
                continue
            found = next((k for k in entry[0].split("|") if k in text), None)
            if found:
                scores[theme] += weight
                hits.setdefault(theme, []).append(found)
    if not scores and row["category"] == "口径问题":
        hits["业务口径"] = ["问题分类"]
        scores["业务口径"] = 1
    if not scores:
        return "待研判", []
    winner = scores.most_common(1)[0][0]
    return winner, list(dict.fromkeys(hits[winner]))


def source(db, project, where="", params=()):
    # Join one hint per test, respecting the initial run and rule identity.
    return db.execute(
        """SELECT c.id,c.version,c.created,c.updated,
      json_extract(c.content,'$.title') title,json_extract(c.content,'$.status') status,
      json_extract(c.content,'$.category') category,json_extract(c.content,'$.priority') priority,
      json_extract(c.content,'$.owner') owner,json_extract(c.content,'$.due') due,
      coalesce(json_extract(c.content,'$.task'),'') task,
      b.reason batch, t.kind,h.asset metadata,k.external,
      json_extract(k.base,'$.area') area,json_extract(k.base,'$.cause') cause,
      (SELECT json_extract(e.signature,'$[2]') FROM extract_hits e WHERE e.ticket=c.id ORDER BY e.rowid ASC LIMIT 1) extract,
      (SELECT json_extract(j.value,'$.check') FROM quality_hits q JOIN quality_runs u ON u.id=q.run
       JOIN json_each(u.config,'$.plan.rules') j WHERE q.ticket=c.id AND u.project=c.project
       AND json_extract(j.value,'$.id')=q.rule ORDER BY u.revision LIMIT 1) rule,
      (SELECT coalesce(min(e.key) FILTER (WHERE json_extract(e.value,'$.status')='已关闭')
                     <max(e.key) FILTER (WHERE json_extract(e.value,'$.status')!='已关闭'),0)
                     FROM json_each(c.content,'$.history') e) reopened
       FROM cases c LEFT JOIN tasks t ON t.project=c.project AND t.id=json_extract(c.content,'$.task')
       LEFT JOIN batch_issues b ON b.ticket=c.id LEFT JOIN issue_keys k ON k.ticket=c.id AND k.project=c.project
       LEFT JOIN customer_cases h ON h.ticket=c.id WHERE c.project=? """
        + where
        + " ORDER BY c.updated DESC,c.rowid DESC",
        (project, *params),
    )


def outline(row):
    theme, hits = classify(row)
    return {
        k: row[k]
        for k in (
            "id",
            "version",
            "title",
            "category",
            "status",
            "owner",
            "due",
            "priority",
            "external",
            "area",
            "task",
            "reopened",
            "updated",
        )
    } | dict(theme=theme, hints=hits)


def rank(rows, use_model):
    counts = Counter(r["theme"] for r in rows)
    unknown = counts.pop("待研判", 0)
    options = [info(t) | dict(count=n) for t, n in counts.most_common()]
    mode = "证据匹配"
    notice = ""
    if use_model and len(options) > 1:
        try:
            summary = [
                dict(
                    信号=o["theme"],
                    问题数=o["count"],
                    高优先级未关闭=sum(
                        1
                        for r in rows
                        if r["theme"] == o["theme"] and r["priority"] == "高" and r["status"] != "已关闭"
                    ),
                )
                for o in options
            ]
            chosen = local_model._generate(
                "根据现有问题的信号类型和影响数量，选择最应先排查的一类。仅从候选名称中选择，优先考虑会影响后续验证的范围与粒度问题。",
                {"待排查": summary},
                {"theme": {"type": "string", "enum": list(counts)}},
                48,
            )["theme"]
            if chosen not in counts:
                raise ValueError("无效类型")
            options.sort(key=lambda r: r["theme"] != chosen)
            mode = local_model.status()["model"] + " · 本地排序"
        except (ValueError, TypeError, KeyError):
            notice = "本地模型不可用或输出无效，已按匹配数量排列。"
    elif use_model:
        notice = "有效候选信号少于两类，无需模型排序。"
    if unknown:
        options.append(info("待研判") | dict(count=unknown))
    return dict(options=options, mode=mode, notice=notice)


def related(db, project, theme):
    if theme == "待研判":
        return []
    result = []
    for item in db.execute(
        "SELECT id,version,content FROM knowledge WHERE json_extract(content,'$.kind')='解决方案' ORDER BY updated DESC,rowid DESC"
    ):
        content = json.loads(item["content"])
        text = content["title"] + " " + content["context"] + " " + content["solution"]
        if theme in text or any(k in text for k in GUIDES[theme][0].split("|")):
            result.append(
                dict(
                    id=item["id"],
                    version=item["version"],
                    title=content["title"],
                    solution=content["solution"],
                    acceptance=content["acceptance"],
                )
            )
            if len(result) == 4:
                break
    return result

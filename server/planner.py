"""Offline intent routing. Plans contain tool names only and never execute tasks."""

import math
import re
import unicodedata
from collections import Counter

# Workflow order also breaks ties in compound requests. Releases are deliberately
# absent from the trainable classes. Only the explicit release gate may plan one.
_EXAMPLES = {
    "policy": (
        "解读监管文件",
        "提取通知中的填报要求",
        "梳理新规要点",
        "解析监管发文",
        "提炼监管条款及实施影响",
        "总结监管政策变化",
    ),
    "metadata": (
        "用元数据做业务分析",
        "梳理字段关系",
        "根据数据字典分析字段",
        "核实源表字段的业务含义",
        "查找字段血缘关系",
        "核对源字段与目标字段的映射",
    ),
    "etl": (
        "根据ITMapping开发ETL程序",
        "编写数据转换脚本",
        "生成造数脚本",
        "模拟一批测试数据",
        "按映射生成SQL",
        "生成样本数据进行验证",
    ),
    "test": (
        "监管数据测试",
        "检查数据完整性",
        "验证数据质量",
        "检查账号的重复值和空值",
        "执行数据测试规则",
        "验证报送字段的非空和唯一约束",
    ),
    "compare": (
        "初始化报表和历史报送数据比对",
        "对照上次报送的汇总金额",
        "比较两个版本的报表余额",
        "核对原报和重报结果",
        "重新汇总与旧版报表对账",
    ),
    "detail": (
        "逐笔核对账户明细",
        "找出发生变化的记录",
        "按主键检查字段差异",
        "找出新增和缺失的账户",
        "比对明细数据",
    ),
    "cause": (
        "定位数据问题原因",
        "分析异常的成因",
        "排查差额是怎么产生的",
        "追踪误差来源",
        "调查金额不一致的原因",
    ),
    "compliance": (
        "分析监管数据合规性",
        "检查报送数据是否符合规定",
        "筛查违规记录",
        "根据监管清单核验数据",
        "审查报送口径是否达标",
    ),
    "cross": (
        "校验跨监管制度数据",
        "1104和east勾稽核对",
        "核验两套制度的余额是否一致",
        "对齐不同制度的汇总口径",
        "跨制度校验",
    ),
    "weekly": (
        "编写项目周报",
        "汇报一周的进展",
        "整理本周工作总结",
        "汇总本周进度与下周计划",
        "撰写周度工作报告",
    ),
    "delivery": (
        "生成实施交付文档",
        "整理项目验收材料",
        "编制项目交接清单",
        "输出项目实施报告",
        "汇编验收资料",
    ),
}


def _terms(text):
    # Character n-grams do not require a Chinese word segmentation dictionary.
    return Counter(text[i : i + n] for n in (2, 3) for i in range(len(text) - n + 1))


def _unit_vector(terms, idf):
    # Retain unseen terms in the norm, so stray matches in off-topic text are weak.
    weights = {t: (1 + math.log(n)) * idf.get(t, 4.0) for t, n in terms.items()}
    norm = math.sqrt(sum(w * w for w in weights.values()))
    return {t: w / norm for t, w in weights.items()}


def _train():
    documents = [(kind, _terms(s.lower())) for kind, texts in _EXAMPLES.items() for s in texts]
    freq = Counter(t for _, doc in documents for t in doc)
    idf = {t: 1.0 + math.log((len(documents) + 1) / (n + 1)) for t, n in freq.items()}
    return idf, [(kind, _unit_vector(doc, idf)) for kind, doc in documents]


_IDF, _TRAINING = _train()


def _predict(text):
    if len(text) < 5:
        return None
    terms = _terms(text)
    if sum(1 for t in terms if len(t) == 2 and t in _IDF) < 2:
        return None
    query = _unit_vector(terms, _IDF)
    scores = {}
    for kind, vector in _TRAINING:
        similarity = sum(query.get(t, 0) * weight for t, weight in vector.items())
        scores[kind] = max(scores.get(kind, 0.0), similarity)
    best, runner_up = sorted(scores, key=scores.get, reverse=True)[:2]
    if scores[best] >= 0.38 and scores[best] - scores[runner_up] >= 0.09:
        return best
    return None


_NEGATED = re.compile(
    r"不要|禁止|取消|无需|不用|不必|跳过|不需要|暂不|先不|停止|请勿|请别|不执行|不部署|不发布|不想|^别"
)
_RELEASE = re.compile(r"部署|发布应用|应用发布|发布版本|发布到|发行版本|发布v?[0-9]|回滚|上线应用|应用上线")
_REMOTE = re.compile(r"ssh|远程|远端|服务器|主机|目标机|uat|生产环境|测试环境")
# Accept only release vocabulary. Any other words, such as a question about
# deployment or a second task, prevent a release suggestion.
_RELEASE_WORDS = re.compile(
    r"请|帮我|帮忙|我要|执行|运行|启动|开始|现在|立即|一次|使用|通过|进行|到|将|把|在|上线|上|用|的|"
    r"智能|一键|自动|ai|ssh|本机|本地|沙箱|演示|远程|远端|服务器|主机|目标机|"
    r"测试环境|生产环境|uat|项目|应用|产品|服务|系统|当前|最新|版本|新版|v?[0-9.]+|"
    r"部署|发布|回滚|[。!()]"
)


def _release(text):
    """Do not turn mentions of releases, questions or chained requests into actions."""
    if not _RELEASE.search(text) or _NEGATED.search(text):
        return []
    if _RELEASE_WORDS.sub("", text) or len(set(re.findall(r"部署|发布|回滚|上线", text))) != 1:
        return []
    if _REMOTE.search(text):
        # The remote receiver only supports publishing.
        if re.search(r"回滚|本地|本机|沙箱", text):
            return []
        return ["ssh"]
    return ["deploy"]


def _intents(text):
    def has(pattern):
        return re.search(pattern, text) is not None

    kinds = set()
    if has(r"发文|新规|监管政策|监管条款|监管文件|监管函|解读.{0,8}(通知|制度|法规)|通知解读|制度解读"):
        kinds.add("policy")
    etl = has(r"etl|造数|造[0-9]+条数据|生成.{0,6}(测试数据|模拟数据|合成数据|样本数据|sql)|开发.{0,5}sql")
    if etl:
        kinds.add("etl")
    if has(r"元数据|数据字典|字段字典|字段血缘|数据血缘|业务分析|字段映射分析") or (
        has(r"itmapping") and not etl and has(r"核对|检查|分析|梳理")
    ):
        kinds.add("metadata")
    if has(r"数据测试|监管测试|数据质量|测试.{0,6}(报送|监管)数据|规则测试|质量校验|非空校验"):
        kinds.add("test")

    # A single comparison clause selects a granularity. EAST and G01 take
    # priority over the words “明细” and “历史” when both regimes are named.
    cross = has(r"跨监管制度|跨制度|多制度|不同制度|两套制度|跨监管校验") or (
        has(r"east") and has(r"1104|g01")
    )
    comparison = has(r"对比|比对|比较|核对|对账|对照|差异|变化|核查|不一致|核验")
    if cross:
        kinds.add("cross")
    elif has(r"明细|逐行|逐笔|逐条|逐字段|主键|字段级") and comparison:
        kinds.add("detail")
    elif (
        (has(r"历史|已报|原报|重报|初始化|报表|汇总额") and comparison)
        or has(r"比历史.{0,8}(多|少)")
        or (has(r"初始化") and has(r"历史|已报"))
    ):
        kinds.add("compare")
    if has(
        r"归因|根因|溯因|成因|追因|定位.{0,8}原因|查明.{0,8}原因|分析.{0,8}原因|"
        r"原因分析|问题定位|排查.{0,6}(异常|差异|原因)|为何.{0,8}不一致|为什么.{0,8}(差异|不一致)"
    ):
        kinds.add("cause")
    if has(r"合规|违规|符合.{0,6}(监管|规定|制度要求)"):
        kinds.add("compliance")
    if has(r"周报|周总结|周度报告|本周.{0,6}(总结|进展|进度|工作报告)"):
        kinds.add("weekly")
    if has(
        r"交付文档|交付材料|交付资料|项目交付|实施文档|项目实施报告|验收.{0,4}(材料|文档|清单|报告|资料)|交接清单"
    ):
        kinds.add("delivery")
    return kinds


def suggest(prompt: str) -> list[str]:
    """Return at most four distinct, ordered tools. Uncertain requests abstain."""
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 4000:
        return []
    text = re.sub(r"[ \t_\-]+", "", unicodedata.normalize("NFKC", prompt).lower())
    intents = set()
    separator = r"[,;。!\n]|然后|之后|接着|随后|最后|并且|同时|并|再(?=做|生成|核对|比对|检查|分析|定位|测试)|、(?=明细|逐笔|跨制度)"
    for clause in re.split(separator, text):
        if not clause or _NEGATED.search(clause):
            continue
        found = _intents(clause)
        if not found and not _RELEASE.search(clause):
            prediction = _predict(clause)
            if prediction:
                found.add(prediction)
        intents.update(found)
    if intents:
        return [kind for kind in _EXAMPLES if kind in intents][:4]
    return _release(text)

"""Financial qualifiers for rank-only suggestions, independent of any project."""

from __future__ import annotations

import re

from . import source_rank as rank

# Do not equate concepts that merely have a common suffix (e.g. start/end dates).
ALIASES = (
    ("全球法人识别编码", "lei编码"),
    ("全球法人识别码", "lei编码"),
    ("法人机构识别编码", "lei编码"),
    ("基本存款账户", "基本户"),
    ("基本存款账号", "基本户账号"),
    ("基本账户", "基本户"),
    ("帐号", "账号"),
    ("账户号", "账号"),
    ("账户编号", "账号"),
    ("开户行名称", "开户行"),
    ("身份证件", "证件"),
    ("身份证明文件", "证件"),
    ("证件号码", "证件号"),
    ("证明文件号码", "证件号"),
    ("联系电话", "电话"),
    ("通讯电话", "电话"),
    ("财务部电话", "财务电话"),
    ("注册资金", "注册资本"),
    ("持股份额比例", "持股比例"),
    ("农村城市", "城乡"),
    ("城市农村", "城乡"),
    ("原始币种", "原币种"),
    ("基准币种", "原币种"),
    ("源币种", "原币种"),
    ("折算币种", "目标币种"),
    ("货币代码", "币种"),
    ("币别", "币种"),
    ("记帐", "记账"),
    ("借记发生额", "借方发生额"),
    ("贷记发生额", "贷方发生额"),
    ("会计科目", "科目"),
    ("科目编号", "科目号"),
    ("科目代码", "科目号"),
    ("财务报表", "财报"),
    ("事务所名称", "单位"),
    ("组织机构代码证号", "组织机构代码"),
)
PERIODS = (
    ("半年", "半年|半年度|半年度累计|半年度发生"),
    ("季", "本季|当季|季度|季频|季累计|季发生额"),
    ("月", "本月|当月|月度|月频|月累计|月发生额"),
    ("年", "本年|当年|年度|年频|年累计|年发生额"),
    ("日", "当天|当日|本日|日频|日累计|日发生额"),
)
FREQUENCY = tuple((k, re.compile(p)) for k, p in PERIODS)
ROLE = re.compile(
    "^(?:非同业|同业|小微|网络|线上|线下|零售|一般|个人|企业|对公|公司|对私|境内|境外|自营|委托|表内|表外)"
)
GENERIC = re.compile(
    r"^(?:数据来源|来源系统|系统来源|源系统|归属部门|数据日期|机构号|机构编码|机构编号|机构代码|币种|币种编号|客户编号|客户号|数据日期|报告日期)$"
)
SUBJECT = re.compile(r"(?:^|业务|账户|资金|支付|账务|存款|贷款)(交易|分录|流水)")
PEOPLE = re.compile("代表人|控制人|关系人|负责人|受益人|经办人")
PARTY = re.compile("证件号|姓名|联系电话|手机号")
DIRECTION = re.compile(r"原币种|目标币种")


def core(s):
    s = rank.SEPARATOR.sub("", rank.label(s))
    for old, new in ALIASES:
        s = s.replace(old, new)
    return rank.aliases("", s)[1]


def period(text):
    return next((k for k, p in FREQUENCY if p.search(text)), "")


def family(a, b):
    """Neighboring physical tables with a common namespace (not sufficient to infer a join)."""
    return a[0] == b[0] and "_" in a[1] and a[1].rsplit("_", 1)[0] == b[1].rsplit("_", 1)[0]


PRODUCT_SUFFIX = re.compile(r"(?:借据|主档|台账|明细|汇总|余额|快照|关系|账户)$")
BROAD = {
    "贷款借据",
    "贷款余额",
    "借据余额",
    "贷款明细",
    "存款余额",
    "账户余额",
    "贷款业务",
    "存款业务",
    "客户账户",
}


def normalized_product(label):
    return label.replace("对公", "公司").replace("企业贷款", "公司贷款")


def product_scope(goal, best):
    """Keep a concrete product shared by target and source.

    The same physical loan schema is often copied to many products. Mere
    equality of keys and measures does not make them all valid row sources.
    Keep generic targets (e.g. 贷款余额) open to parallel systems.
    """
    goal = normalized_product(goal)
    label = normalized_product(best)
    while len(label) >= 3:
        if label in goal and label not in BROAD:
            return label
        shorter = PRODUCT_SUFFIX.sub("", label)
        if shorter == label:
            break
        label = shorter
    return ""


# Ubiquitous identifiers and housekeeping columns do not establish a common
# business population across unrelated systems.
ADMIN = re.compile(
    r"(?:账号|账户编号|客户标识|状态|记录状态|开户日期|销户日期|创建时间|更新时间|修改时间|录入时间|"
    r"业务流水号|币种代码|报告日期|报送日期|批次日期|批次号|统计日期|会计日期)$"
)


# Different systems can identify the same person without contributing
# independent business records. Names and ID cards alone cannot establish scope.
IDENTITY = re.compile(
    r"(?:客户编号|客户姓名|客户名称|姓名|电话|手机号|手机号码|证件号|证件类型|证件种类|证件类别|性别|出生日期)$"
)


FORM_WORDS = re.compile(r"明细|信息|清单|记录|数据|台账|汇总|快照|业务|情况|统计|报表|资料|要素|流水")


# A keyed payment or posting can repeat the same loan many times. A
# transaction identifier and a matching table purpose must support the
# mismatch together. Do not infer this from "明细" or a surrogate ID alone.
EVENT_TABLE = re.compile(
    r"流水|分录|冲正|分期|交易(?:$|明细|日志|记录|数据)"
    r"|(?:还款|回款|放款|计息|付息|扣款|结息|收付|偿付)(?:记录|明细|计划)"
)
EVENT_KEY = re.compile(
    r"(?:流水(?:号|编号|编码|标识)|(?:交易|还款|回款|分录|分期|明细)(?:编号|序号)|(?:还款|分期)?期次)$"
)


def subject_overlap(a, b):
    """A generic report format word alone does not identify a business subject."""

    def phrases(label):
        for token in FORM_WORDS.split(normalized_product(label)):
            for i in range(len(token) - 1):
                yield token[i : i + 2]

    return not set(phrases(a)).isdisjoint(phrases(b))


def distinctive(text):
    return bool(text and not GENERIC.fullmatch(text) and not ADMIN.fullmatch(text))


def parallel(first, second, a, b, shared, goal, terms):
    if not shared:
        return False
    if a and a == b and subject_overlap(a, b):
        return True
    anchor = product_scope(goal, a)
    if anchor and b and anchor not in normalized_product(b) and not product_scope(goal, b):
        return False
    base = ROLE.sub("", a)
    if base and base == ROLE.sub("", b) and subject_overlap(base, base):
        return True
    if first.key[0] != second.key[0]:
        common = first.strong & second.strong
        # Only a strong match for the same target identifier supports
        # proposing another row source. Other fields may merely be joined.
        if not (first.keys & second.keys & common):
            return False
        if not any(distinctive(terms[i].core) and not IDENTITY.fullmatch(terms[i].core) for i in common):
            return False
        if first.topic and second.topic and subject_overlap(goal, a) and subject_overlap(goal, b):
            return True
        return len(common) >= max(2, 0.6 * len(first.strong))
    return False


# Dimensions are compared at the leaf. '注册资本' and '注册资本币种', for
# example, share a prefix but have different reporting roles.
LEAVES = tuple(
    (name, re.compile(expr + "$"))
    for name, expr in (
        ("币种", r"(?:币种|币种编号|币种编码|币种标识)"),
        ("证件", r"(?:证件号|证明文件号)"),
        ("名称", r"(?:姓名|户名|名称)"),
        ("日期", r"(?:日期|时间|年月|年月日)"),
        ("数值", r"(?:金额|本金|发生额|余额|数额|资本|利率)"),
        ("类别", r"(?:类别|类型|种类|分类|标志|状态)"),
        ("编码", r"(?:编号|编码|账号|代码|序号)"),
    )
)
RELATION = re.compile("关联|关系")
ROLE_ID = re.compile(
    r"(?:相关|关联|关系|交易对手|对方|担保|委托)(?:人|方|企业|客户)?(?:代码|编号|编码|号|标识码)$"
)
ID_SUFFIX = re.compile(r"(?:编号|编码|代码|序号|id|号)$")


def leaf(s):
    return next((k for k, rex in LEAVES if rex.search(s)), "")


def concepts(text):
    # Alternate expressions can supply search candidates, never a confirmed rule.
    for expr, concept in (
        (r"办公地址|通讯地址|联系地址", "联系地址"),
        (r"^(?:客户|关系人|关联人|法定代表人)?姓名$", "人员姓名"),
        (r"注册(?:资本|资金)?币种", "注册币种"),
        (r"(?:是否上市|上市(?:公司|企业)?标志)", "上市标志"),
        (r"(?:员工|从业|职工|在职)人数", "人员数"),
        (r"建立.*关系日期", "建立关系日"),
        (r"(?:年度?)?(?:销售额|营业收入|销售收入)$", "营业收入"),
        (r"存单号|存款协议编号", "存款凭证"),
        (r"证件(?:号码|号)$|证明文件(?:号码|号)$", "证件号"),
    ):
        if re.search(expr, text):
            yield concept


# Fallback for catalogs missing descriptions. Only standalone industry tokens
# are expanded. Never label these as exact Chinese matches.
GLOSS = {
    "客户": "customer client cust cif clt custmr cus",
    "账户": "account acct acc acnt",
    "机构": "org organization branch brch",
    "贷款": "loan ln lending",
    "存款": "deposit dep",
    "交易": "txn trans transaction",
    "合同": "contract ctrt contr",
    "借据": "iou drawdown",
    "订单": "order",
    "业务": "biz business",
    "借方": "dr debit dbt",
    "贷方": "cr credit crdt",
    "余额": "bal balance",
    "发生额": "turnover occurrence",
    "金额": "amt amount",
    "利息": "int interest intrst",
    "本金": "principal prin prcp principalamount",
    "利率": "rate intrate",
    "币种": "ccy curr currency cur",
    "日期": "date dt",
    "时间": "time tm",
    "开户": "open opening opn",
    "销户": "close closing clos cls",
    "到期": "maturity due",
    "交易对手": "counterparty cp",
    "账务": "accounting",
    "科目": "subject subj glaccount",
    "证件": "cert certificate idcard credential",
    "类型": "type typ category",
    "姓名": "fullname",
    "名称": "name nm",
    "编号": "no num nbr number id identifier",
    "编码": "code cd",
    "财务": "financial finance fin",
    "报表": "report rpt",
    "审计": "audit auditor",
    "地址": "address addr",
    "办公": "office",
    "注册": "reg register registered",
    "资本": "capital",
    "电话": "tel phone telephone",
    "手机": "mobile cell",
    "行业": "industry",
    "国家": "country",
    "汇率": "exrate fxrate",
    "员工": "emp staff employee",
    "产品": "product prod prdt",
    "状态": "status sts",
    "标志": "flag flg ind",
    "序号": "seq sequence",
    "法人": "legal",
    "总额": "total",
    "价格": "price",
    "数量": "cnt count qty",
    "比例": "ratio pct percent",
    "日频": "daily day dtd",
    "月频": "monthly month mth mtd",
    "年频": "yearly year yr ytd",
    "季频": "quarter quarterly qtr qtd",
    "半年": "halfyear halfyr",
    "个人": "personal individual",
    "公司": "corporate corp",
    "同业": "interbank",
    "非同业": "nonbank",
    "基本": "basic base",
    "小微": "micro smb sme",
    "线上": "online",
    "线下": "offline",
}
ABBREVIATIONS = {t: label for label, words in GLOSS.items() for t in words.split()}
TEMPORAL = {**ABBREVIATIONS, "opac": "开户", "opacct": "开户", "clac": "销户", "clacct": "销户"}


def gloss(word):
    parts = re.split(r"[^a-z]+", re.sub(r"([a-z])([A-Z])", r"\1_\2", word).lower())
    # Account lifecycle abbreviations are ambiguous outside temporal fields.
    vocab = TEMPORAL if any(p in ("date", "dt", "time", "tm") for p in parts) else ABBREVIATIONS
    tokens = [vocab[s] for s in parts if s in vocab]
    if not tokens or (
        len(tokens) == 1
        and tokens[0]
        in ("名称", "编号", "编码", "类型", "日期", "状态", "标志", "金额", "余额", "利息", "总额")
    ):
        return ""
    return "".join(tokens).replace("开户账户", "开户").replace("销户账户", "销户")

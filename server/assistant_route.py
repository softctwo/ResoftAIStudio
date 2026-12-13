"""Project questions route to read-only, evidence-grounded tools. Operations still use their own forms."""

import re
import unicodedata

SCOPES = {
    "overview": "项目风险",
    "issues": "问题盘点",
    "tests": "测试复盘",
    "governance": "整改跟进",
    "register": "逐表核验",
    "delivery": "交付缺口",
    "knowledge": "经验检索",
    "tools": "实施工具",
}
FILTERS = {
    "all": "全部未结",
    "high": "高优先级",
    "late": "已逾期",
    "unassigned": "待分派",
    "product": "产品问题",
    "data": "数据问题",
    "mine": "我负责的",
    "retest": "待复测",
}
TOOLS = {
    "rerun": (
        "批量复测",
        "按修正文件联动复测，同步沿用上轮基准与规则",
        r"批量复测|一键复测|批量回归|批量重跑|成组复测|复测一组",
    ),
    "schedule": (
        "实施计划",
        "核对七个阶段的里程碑、负责人和完成期限",
        r"里程碑|甘特图|实施计划|项目排期|进度计划",
    ),
    "portfolio": (
        "多项目概览",
        "查看本人可访问项目的进展、逾期与未结风险",
        r"多项目|跨项目进度|所有项目进度",
    ),
    "dictionary": (
        "客户元数据",
        "归档客户字典，分析差异与受影响的字段",
        r"客户元数据|客户字典|元数据变更|数据字典|源系统字典",
    ),
    "standard": (
        "标准接口库",
        "从产品标准建立项目工作簿，预检版本变化和受影响的取数场景",
        r"标准接口|接口标准|标准建表|接口模板",
    ),
    "pg": (
        "工程回执",
        "核对 PostgreSQL 输出、外部执行回执和同源联调记录",
        r"工程回执|取数回执|postgresql.*回执",
    ),
    "ledger": (
        "补录台账",
        "从缺失业务键编制台账，核实系统覆盖、复核发布再复测",
        r"补录台[账帐]|补录表|专用台[账帐]|手工台[账帐]|账外补录|受控补录|入账冲突",
    ),
    "delta": (
        "差异调查",
        "从核对原行独立复算，核实历史、加工、调整及账外数据并跟踪验证",
        r"差异调查|逐笔复算|历史错报|历史报送差错|人工调账|调前调后|差额分解|调查差异",
    ),
    "rulebook": (
        "质量规则",
        "从发文和接口生成候选检查项，用正反例核实后发布，跟踪数据问题",
        r"质量规则|质量校验规则|发文校验|规则版本|条文转规则|生成校验规则|发文.*生成.*规则",
    ),
    "meeting": (
        "需求访谈",
        "从业务原话逐字段核实取数，保留追问与复核依据并生成工作簿",
        r"需求访谈|访谈纪要|访谈原话|业务访谈|访谈确认|取数访谈|整理访谈",
    ),
    "interview": (
        "访谈协同",
        "发放 Excel 访谈表，校对业务答复并保存新版本",
        r"访谈协同|访谈表|访谈问卷|三方回填|批量回填|^访谈$",
    ),
    "extract": (
        "源表联调",
        "检查取数场景、绑定真实文件和核实联调结果",
        r"源表联调|真实源表|离线工程|全簿检查",
    ),
    "cross": (
        "跨表勾稽",
        "绑定多个来源，按机构和币种追溯差额",
        r"跨表勾稽|多表勾稽|跨制度勾稽|跨监管制度勾稽",
    ),
    "batch": (
        "交付批次",
        "选择本次材料和固定基准，追溯历史核对结果",
        r"交付批次|批次核对|历史报送核对|批量比对",
    ),
    "diagnosis": ("归因复盘", "按问题线索整理证据、复核原因并沉淀解决方案", r"归因复盘|复盘问题|问题防复发"),
    "issues": (
        "问题台账",
        "导入历史问题、分派经办人和维护复测结论",
        r"导入.*问题|历史问题|问题台账|批量分派",
    ),
    "knowledge": (
        "交付经验库",
        "检索已发布的经验，并按版本引用至当前项目",
        r"交付经验库|公司知识库|离线交换|共享知识|知识共享",
    ),
    "product": (
        "产品需求池",
        "汇总产品问题，推动版本迭代并跟踪项目回访",
        r"需求池|产品迭代|研发迭代|研发需求|产品回访",
    ),
    "policy": ("要求追踪", "分派发文条款，关联取数和验证依据", r"监管要求追踪|要求追踪|条款验收|需求追踪"),
    "test": (
        "单表批量测试",
        "使用已归档口径或 Excel 规则检查单表数据",
        r"单表批量测试|单表测试|批量数据测试",
    ),
    "compliance": ("合规校验", "按规则复核项目材料并跟进异常", r"批量合规校验|单表合规"),
    "handover": (
        "交接清单",
        "按阶段整理依据、提交复核并登记回执",
        r"交接清单|交接单|客户回执|交付回执|交接底稿",
    ),
    "source": (
        "智能对源",
        "比较候选源表与取数字段，预检字典补录对联调的影响",
        r"智能对源|候选源表|来源比选|匹配源表",
    ),
    "mapping": ("IT-Mapping", "维护目标字段、场景、指标口径和源表关联", r"映射工作簿|取数设计|映射编辑"),
    "release": (
        "发布记录",
        "检查发布批次、预检结论与健康回执",
        r"部署记录|发布记录|回滚演练|部署回执|发布演练",
    ),
}


def normal(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).lower())


def plan(prompt, scope="", selected="", term=""):
    if scope and scope not in SCOPES:
        raise ValueError("请选择项目研判范围")
    if selected and selected not in FILTERS:
        raise ValueError("问题筛选条件无效")
    q = normal(prompt)

    def has(pattern):
        return re.search(pattern, q)

    # Never turn a deploy instruction into a project request or bypass the existing remote preview gate.
    if not scope and has(
        r"ssh|远程(服务器)?部署|一键部署|执行部署|上线应用|生成.*(周报|交付文档|测试报告)|编写.*周报"
    ):
        return None
    matches = [k for k, (_, _, expr) in TOOLS.items() if has(expr)]
    which = [
        k
        for k, pattern in [
            ("mine", "我负责|分给我|分派给我|我的问题"),
            ("late", "逾期|超期|过期"),
            ("high", "高优|紧急|严重问题|阻断问题"),
            ("unassigned", "待分派|未分派|未分配|没人负责|无负责人"),
            ("retest", "待复测|待回归"),
            ("product", "产品问题|产品缺陷|产品bug|产品工单"),
            ("data", "数据问题|数据缺陷|数据工单"),
        ]
        if has(pattern)
    ]
    if "data" in which and "product" in which:
        which = [k for k in which if k not in ("data", "product")]
    if not scope:
        if has(
            "案例|经验|有没有.*(方案|可复用|知识)|搜索知识|查找知识|以往项目|别的项目|其他项目.*(怎么|如何|处理|解决)"
        ):
            scope = "knowledge"
        elif has(
            r"逐表(核验|核对|进度)|报表(范围|覆盖|缺口|齐备|核验|完整度|实施进度)|哪些(报)?表.*(还没|没有|未核验|没做|逾期|缺|受阻|重验)|哪些(报)?表.*没.*(验收|测试|做完)"
        ):
            scope = "register"
        elif has(
            r"分组整改|整改(反馈|清单|情况|任务|跟进|计划|复测|状态|分派|进度|逾期|工作簿)|数据(质量)?治理(情况|问题|进度|简报|跟进|复盘)|哪些(支行|机构|部门).*整改"
        ):
            scope = "governance"
        elif has("批量复测|一键复测|批量回归|批量重跑|成组复测|复测一组") and not has("结果|情况|进度"):
            scope = "tools"
        elif has(
            "能否.*(验收|交付|交接)|可以.*(交付|验收)了|交付缺|交接缺|验收缺|还缺.*(材料|证据|依据|成果)|交付风险|验收风险|交付准备|交付还差|距离验收|离验收|交付条件|上线条件|还差.*交付|哪些.*未验收"
        ):
            scope = "delivery"
        elif has(
            "(测试|联调|批次|复测|比对|勾稽|校验).*(复盘|进展|进度|失败|异常|风险|结果|情况|还差|未通过|过关|通过了|不通过|覆盖)|哪些.*(要复测|要重测|测试未|测试没|测试没过|需要复测)|还有哪些差异"
        ):
            scope = "tests"
        elif has(
            "(问题|缺陷|工单|bug).*(盘点|有多少|还剩|多少|分布|进展|统计|状态|逾期|未关|待复测|清单|情况|哪些|优先|还没|处理完)|未结|未关闭|还剩.*(问题|缺陷)|哪些.*(问题|缺陷|工单)|多少.*(问题|缺陷|工单)"
        ) or (which and has("问题|缺陷|工单|bug")):
            scope = "issues"
        elif has(
            "项目研判|项目风险|项目进展|项目进度|项目状态|项目情况|晨会|早会|站会|今天.*(优先|处理|关注|做|风险|跟进|安排|待办)|优先.*(做|处理|关注|解决)|卡在|卡点|项目.*(阻塞|阻碍|诊断|怎么样|如何|哪里|到哪|怎么推进)|下一步.*做|有哪些风险|当前风险|交付进度|我的待办"
        ):
            scope = "overview"
        elif matches or has("有什么工具|功能入口|可以做什么"):
            scope = "tools"
        else:
            return None
    if scope == "knowledge" and not term:
        text = re.sub(
            "请|帮我|查找|查一下|搜一下|检索|搜索|交付经验库|公司知识库|知识库|相似|适用|其他项目|别的项目|以往项目|历史项目|怎么|如何|处理过|处理|相关的|关于|我们|已有|有没有|是否有|哪些|可以|可复用|经验|案例|解决方案|遇到过|的|知识|吗|可借鉴|分享|类似|[？?，,。:：]",
            " ",
            prompt,
        )
        term = " ".join(text.split())[:80]
    return dict(
        scope=scope,
        filters=([selected] if selected != "all" else [])
        if selected
        else (which if scope == "issues" else []),
        term=term if scope == "knowledge" else "",
        tools=matches if scope == "tools" else [],
    )

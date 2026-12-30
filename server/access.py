"""Single authorization map shared by all HTTP entry points."""

from __future__ import annotations

import re
from . import team, agent_blind, scenario_routes
from .workbench import checked

READS = {"/api/catalog", "/api/cases", "/api/tasks", "/api/task", "/api/inventory", "/api/preview"}
POSTS = {
    "/api/worklist": ("read", ""),
    "/api/case-detail": ("read", ""),
    "/api/case-list": ("read", ""),
    "/api/cases": ("issue", "保存问题"),
    "/api/mapping/combine": ("read", ""),
    "/api/mapping/matrix": ("read", ""),
    "/api/mapping/matrixSheet": ("internal", "导出目标表取数矩阵"),
    "/api/mapping/matrixAdd": ("mapping", "创建同一目标表的取数场景草稿"),
    "/api/mapping/load": ("read", ""),
    "/api/mapping/sample": ("read", ""),
    "/api/intake": ("analysis", ""),
    "/api/mapping/check": ("read", ""),
    "/api/mapping/read": ("mapping", "读取映射材料"),
    "/api/mapping/suggest": ("mapping", "映射复核"),
    "/api/mapping/save": ("mapping", "保存工作簿"),
    "/api/mapping/review": ("accept", "复核工作簿版本"),
    "/api/mapping/export": ("internal", "导出映射工作簿"),
    "/api/batches/upload": ("batch", "上传核对材料"),
    "/api/review": ("accept", "复核任务"),
    "/api/confirm": ("confirm", "确认远程发布"),
}
BOOK_LABELS = ("保存工作簿", "复核工作簿版本")
BATCHES = {
    "index": ("read", ""),
    "detail": ("read", ""),
    "records": ("read", ""),
    "evidence": ("read", ""),
    "analyze": ("read", "研判核对异常"),
    "materials": ("read", ""),
    "preview": ("read", ""),
    "submit": ("batch", "提交核对"),
    "exercise": ("batch", "提交合成演练"),
    "wireSchema": ("batch", ""),
    "wireRecord": ("batch", "查看 XML 报文记录位置"),
    "wireInspect": ("batch", ""),
    "wireCheck": ("batch", ""),
    "wireDemo": ("batch", "装入合成报文"),
    "wireSubmit": ("batch", "提交逐字段报文核对"),
    "wireCells": ("read", ""),
    "wireSlice": ("batch", "定位定长报文原行"),
    "wireStats": ("read", ""),
    "gridAxis": ("batch", "检查明细分类与报表行码"),
    "gridAxisList": ("batch", ""),
    "gridAxisRecord": ("batch", "查阅已归档的指标复算底稿"),
    "gridAxisSave": ("batch", "归档分项口径和复算结果"),
    "gridAxisRecall": ("batch", "核实已归档口径与本期的变化"),
    "gridAxisRun": ("batch", "复算一列报表分项"),
    "gridAxisArchiveFile": ("internal", "导出归档分项复算底稿"),
    "gridAxisFile": ("internal", "导出报表分项复算底稿"),
    "gridMembers": ("batch", ""),
    "gridSample": ("batch", "创建表样配套明细演练"),
    "gridExplain": ("batch", "核算报表指标与明细贡献"),
    "gridContributions": ("internal", "导出指标核算明细底稿"),
    "gridInspect": ("batch", ""),
    "gridTrace": ("batch", "查看报表原格"),
    "gridDemo": ("batch", "装入报表表样演练"),
    "gridCheck": ("batch", ""),
    "gridSubmit": ("batch", "提交报表指标核对"),
    "stop": ("batch", "停止核对"),
    "drop": ("batch", "移除未引用材料"),
    "close": ("issue", "确认复测结论"),
    "review": ("accept", "签收批次"),
}
ASSISTANT = {
    "ask": ("read", ""),
    "history": ("read", ""),
    "detail": ("read", ""),
    "save": ("analysis", "归档项目研判"),
    "export": ("internal", "导出项目研判"),
}
RERUNS = {
    "index": ("read", ""),
    "detail": ("read", ""),
    "check": ("batch", ""),
    "submit": ("batch", "提交批量复测"),
    "stop": ("batch", "停止后续复测"),
    "export": ("internal", "导出复测记录"),
}
SCHEDULE = {
    **{k: ("read", "") for k in ("board", "portfolio", "detail", "history", "draft")},
    "save": ("schedule", "保存实施计划"),
    "export": ("internal", "导出实施计划"),
}
DOSSIERS = {
    **{
        op: ("read", "")
        for op in ("scopeBoard", "scopeRow", "scopeAudit", "scopeOptions", "scopeArchived", "scopeTemplate")
    },
    "scopePreview": ("schedule", ""),
    "scopePublish": ("schedule", "发布报表范围清单"),
    "scopeAssist": ("analysis", "研判范围缺口"),
    "scopeAdopt": ("analysis", "采纳范围证据建议"),
    "scopeBind": ("analysis", "调整逐表依据"),
    "scopeSubmit": ("analysis", "提交报表核验"),
    "scopeSign": ("accept", "核验报表范围"),
    "scopeReturn": ("accept", "退回报表范围"),
    "scopeReopen": ("accept", "重新核验报表"),
    "scopeExcel": ("internal", "导出报表范围及缺口"),
    "volumePlan": ("analysis", "研判交付文档范围"),
    "volumeRead": ("analysis", "核对文档编排模板"),
    "volumeExcel": ("internal", "导出内部编排模板"),
    "draftZip": ("internal", "导出待审内部文档校样"),
    "draft": ("analysis", ""),
    "saveDraft": ("analysis", "保存个人文档草稿"),
    "receipt": ("handover", "登记客户回执"),
    "advise": ("analysis", "研判交接范围"),
    "index": ("read", ""),
    "detail": ("read", ""),
    "prepare": ("analysis", ""),
    "submit": ("analysis", "提交交接清单"),
    "withdraw": ("analysis", "撤回交接清单"),
    "sign": ("accept", "复核交接清单"),
    "return": ("accept", "退回交接清单"),
    "revoke": ("accept", "作废交接清单"),
    "internal": ("internal", "下载项目交接底稿"),
    "client": ("handover", "下载项目交接摘要"),
}
STANDARDS = {
    **{k: ("read", "") for k in ("index", "detail", "usage", "example")},
    "prepare": ("share", ""),
    "propose": ("share", "登记标准接口版本"),
    "resolve": ("publish", "复核标准接口"),
    "withdraw": ("share", "撤回标准接口"),
    "preview": ("mapping", ""),
    "apply": ("mapping", "采纳标准接口"),
    "download": ("internal", "下载标准接口"),
    "report": ("internal", "导出标准对照表"),
}
REGIME = {
    **{k: ("read", "") for k in ("index", "table", "schedule", "inspect", "reconcile", "journey", "status")},
    "download": ("internal", "下载监管口径样板"),
    "import": ("mapping", "导入正式口径包"),
}
LEDGERS = {
    **{v: ("read", "") for v in ("index", "list", "tables", "detail", "launch")},
    "advise": ("analysis", "比选台账业务键"),
    "check": ("batch", ""),
    "plan": ("batch", "提取台账字段与缺口"),
    "preview": ("batch", "台账逐笔查重"),
    "save": ("batch", "保存项目台账"),
    "submit": ("batch", "提交台账复核"),
    "withdraw": ("batch", "撤回台账"),
    "approve": ("accept", "确认台账并生成项目材料"),
    "reject": ("accept", "退回台账"),
    "stop": ("accept", "停用台账"),
    "template": ("internal", "导出台账回填表"),
    "import": ("batch", "核对台账回填"),
    "excel": ("internal", "导出项目内部台账底稿"),
}
DELTAS = {
    **{
        v: ("read", "")
        for v in (
            "index",
            "list",
            "detail",
            "assigned",
            "corrected",
            "patterns",
            "patternRows",
            "patternPairs",
        )
    },
    "advise": ("analysis", "差异调查优先级建议"),
    "analyze": ("analysis", "核对差异原始依据"),
    "preview": ("analysis", "分解本次与基准差额"),
    "import": ("analysis", "核对调查回填表"),
    "reusePlan": ("analysis", "整理已验证原因与复用范围"),
    "reuseDraft": ("analysis", "生成脱敏回归用例和验收草稿"),
    "reusePublish": ("share", "提报已验证调查复用稿"),
    "reuseLink": ("share", "将调查原因关联已有条目"),
    "sourceChoices": ("batch", "核对取数字段候选"),
    "sourceTrial": ("batch", "沙箱试算取数字段"),
    "trialPatch": ("mapping", "预检补访变更"),
    "trialRetestPlan": ("batch", "预检转版复测与历史更正"),
    "trialRetest": ("batch", "提交转版复测与历史更正"),
    "trialApply": ("mapping", "按复核答复归档取数并联调"),
    "trialIntake": ("batch", "核对业务补访答复"),
    "trialQuestions": ("internal", "导出取数补访任务"),
    "trialReviewSheet": ("internal", "按试算生成内部核实单"),
    "trialRemoveReply": ("analysis", "解除取数补访答复"),
    "sourceAttach": ("batch", "关联取数试算"),
    "sourceDetach": ("analysis", "解除取数试算"),
    "sourceSheet": ("internal", "导出取数补访核实单"),
    "replayPlan": ("batch", "查看回放计划"),
    "replayTemplate": ("internal", "导出同源回放表"),
    "replayParts": ("internal", "导出组合回放原行"),
    "replayCheck": ("batch", "按版本回放取数"),
    "replayApply": ("batch", "关联沙箱取数回放"),
    "replayDetach": ("analysis", "解除回放依据"),
    "mapIndex": ("analysis", "按差异定位项目内的 Mapping"),
    "mapCheck": ("analysis", "反查访谈、取数和版本变化"),
    "mapApply": ("analysis", "核实反查依据与版本范围"),
    "mapDetach": ("analysis", "解除取数版本引用"),
    "fieldMenu": ("analysis", "查看可核对的差异字段"),
    "fieldSheet": ("internal", "导出独立字段底稿"),
    "fieldBundle": ("analysis", "识别字段核查工作表"),
    "fieldScan": ("analysis", "按环节匹配字段证据"),
    "fieldApply": ("analysis", "核实字段原值和差异环节"),
    "fieldDetach": ("analysis", "解除字段底稿引用"),
    "proofSetScan": ("analysis", "多列复算底稿匹配"),
    "proofSetApply": ("analysis", "核实多列金额并带回原行"),
    "proofScan": ("analysis", "按业务键匹配独立底稿"),
    "proofLines": ("analysis", "逐行核对汇总流水"),
    "proofTrail": ("internal", "导出项目内部已引用流水"),
    "proofApply": ("analysis", "带入核实金额与原始行号"),
    "proofDetach": ("analysis", "解除编制区底稿关联"),
    "partSheet": ("internal", "导出分段归因回填表"),
    "partCheck": ("analysis", "核实归因分段与凭据"),
    "save": ("issue", "保存差异调查"),
    "submit": ("issue", "提交差异调查"),
    "withdraw": ("issue", "撤回差异调查"),
    "void": ("issue", "作废差异调查"),
    "approve": ("accept", "复核差异调查"),
    "verify": ("accept", "验证差异处置"),
    "reject": ("accept", "退回差异调查"),
    "template": ("internal", "导出内部调查回填表"),
    "excel": ("internal", "导出差异调查底稿"),
    "word": ("internal", "导出差异调查说明"),
}
RULEBOOKS = {
    **{k: ("read", "") for k in ("index", "list", "detail", "tables")},
    "analyze": ("analysis", ""),
    "readings": ("analysis", "按原文拆解约束与例外"),
    "advise": ("analysis", "请求本机规则比选"),
    "preview": ("analysis", "运行规则正反例"),
    "save": ("analysis", "保存校验规则草稿"),
    "submit": ("analysis", "提交质量规则复核"),
    "withdraw": ("analysis", "撤回质量规则"),
    "reject": ("accept", "退回质量规则"),
    "approve": ("accept", "发布项目质量规则"),
    "stop": ("accept", "停用项目质量规则"),
    "use": ("batch", "选择规则版本"),
    "excel": ("internal", "导出规则核验表"),
    "word": ("internal", "导出规则说明书"),
    "template": ("internal", "导出已发布规则清单"),
}
MEETINGS = {
    "fieldReview": ("analysis", ""),
    "fieldAdvice": ("analysis", "请求本机核对访谈风险"),
    "briefList": ("read", ""),
    "briefPool": ("read", ""),
    "briefDispatchPlan": ("analysis", "预检跨场分岗范围"),
    "briefDispatchSave": ("analysis", "冻结访谈分岗批次"),
    "briefDispatchFile": ("internal", "导出分岗答复工作簿"),
    "briefDispatches": ("read", ""),
    "briefDispatch": ("read", ""),
    "briefDispatchStop": ("analysis", "停止分发并停用该批回收"),
    "briefReceive": ("analysis", "预检多份访谈答复表"),
    "briefAdopt": ("analysis", "批量采纳访谈答复与登记依据"),
    "briefReceipts": ("read", ""),
    "briefReceipt": ("read", ""),
    "briefDeferredFile": ("internal", "导出分岗暂缓核实清单"),
    "briefSurvey": ("analysis", "盘点工作簿与访谈安排"),
    "briefReplyBoard": ("analysis", "核对各场景的访谈答复"),
    "briefReplyRows": ("analysis", "查阅现场口径和原答复"),
    "briefReplySheet": ("internal", "导出访谈答复核对底稿"),
    "briefPeers": ("analysis", "核对跨场景字段"),
    "briefSurveySheet": ("internal", "导出访谈盘点底稿"),
    "briefPlan": ("analysis", "预检多场景提纲"),
    "briefPlanSave": ("analysis", "按场景建立独立提纲"),
    "briefDetail": ("read", ""),
    "briefCompose": ("analysis", "生成访谈提纲"),
    "briefSave": ("analysis", "保存访谈提纲"),
    "briefSchedule": ("analysis", "编排会前访谈议题"),
    "briefNote": ("analysis", "登记会前答复"),
    "briefCheck": ("analysis", "核对会前访谈答复"),
    "briefMerge": ("analysis", "回收访谈提纲"),
    "briefForm": ("internal", "按岗位导出会前问题"),
    "briefPreview": ("analysis", "预检提纲答复"),
    "bridgeIndex": ("analysis", "查看待换版访谈草稿"),
    "bridgePlan": ("analysis", "核对两版访谈草稿依据"),
    "bridgeSave": ("analysis", "将访谈草稿衔接到最新工作簿"),
    "briefLaunch": ("analysis", "转为访谈草稿"),
    "briefDraftPlan": ("analysis", "预检多场答复的取数候选"),
    "briefDraftRows": ("analysis", "核实答复与取数候选"),
    "briefDraftSheet": ("internal", "导出多场访谈核实清单"),
    "briefDraftSave": ("analysis", "将多场答复整理为独立访谈草稿"),
    "briefCarryIndex": ("analysis", "查看待换版提纲分布"),
    "briefCarryPlan": ("analysis", "核对可批量衔接的提纲"),
    "briefCarrySave": ("analysis", "衔接两版一致的访谈提纲"),
    "briefSyncPreview": ("analysis", "核对提纲版本变化"),
    "briefSync": ("analysis", "衔接新版提纲和答复"),
    "briefNamePreview": ("mapping", "核对目标字段名称影响"),
    "briefNameSubmit": ("mapping", "提交目标字段核名"),
    "briefNameWithdraw": ("mapping", "撤回目标字段核名"),
    "briefNameApprove": ("accept", "独立复核目标名称并生成工作簿"),
    "briefNameReturn": ("accept", "退回目标字段核名"),
    "trialCases": ("read", ""),
    "trialCheck": ("read", ""),
    "trialResolve": ("accept", "核实验算问题并登记复测或变更"),
    "rangeReview": ("analysis", "核对访谈取数范围"),
    "rangeExcel": ("internal", "导出筛选范围差异底稿"),
    "trialSupplement": ("analysis", "准备未覆盖场景的补测输入"),
    "trialSupplementFile": ("internal", "导出补测输入和原有样例"),
    "trialProbe": ("analysis", "验证样例能否发现取数错误"),
    "trialProbeFile": ("internal", "导出业务样例补测清单"),
    "trialSeed": ("analysis", "规划验算输入"),
    "trialSeedFile": ("internal", "导出验算输入方案"),
    "trialTemplate": ("internal", "导出业务验算模板"),
    "trialInspect": ("analysis", "核对业务验算样例"),
    "trialRun": ("analysis", "验算待审映射并留存访谈草稿"),
    "trialDetail": ("read", ""),
    "trialList": ("read", ""),
    "trialData": ("internal", "导出内部验算样例"),
    "trialReport": ("internal", "导出业务验算底稿"),
    "trialGuide": ("analysis", "研判验算缺口"),
    **{name: ("read", "") for name in ("index", "list", "detail", "sample", "tables", "template")},
    **{name: ("analysis", "") for name in ("file", "target", "analyze", "preview")},
    "questions": ("internal", "导出限本轮范围的追问表"),
    "answers": ("analysis", "校核追问答复"),
    "append": ("analysis", "归档追问答复为补访草稿"),
    "advise": ("analysis", "请求本机访谈取证"),
    "draft": ("analysis", "归档需求访谈草稿"),
    "submit": ("mapping", "提交访谈取数复核"),
    "withdraw": ("mapping", "撤回访谈取数"),
    "sign": ("accept", "独立复核访谈并生成工作簿"),
    "return": ("accept", "退回访谈取数"),
    "word": ("internal", "导出需求确认纪要"),
    "excel": ("internal", "导出需求核实表"),
}
INTERVIEWS = {
    **agent_blind.RIGHTS,
    **scenario_routes.RIGHTS,
    "priorMatch": ("analysis", "匹配已验收取法"),
    "priorIndex": ("share", ""),
    "priorPreview": ("share", ""),
    "priorView": ("share", ""),
    "priorSubmit": ("share", "提报验收参考"),
    "priorDecide": ("publish", "复核验收参考"),
    "priorStop": ("share", "停用验收参考"),
    "agentProbePlan": ("read", ""),
    "agentProbe": ("batch", "在样本中核实初稿候选"),
    "agentProbeFile": ("internal", "下载初稿核样证据"),
    "agentProbePractice": ("read", ""),
    "agentProbeRead": ("read", ""),
    "agentProbeModel": ("analysis", "研判核样追问顺序"),
    "agentBlendCheck": ("batch", "执行组合评审样本核验"),
    "agentBlendCheckForm": ("internal", "下载组合核验空白凭据"),
    "agentBlendCheckPlan": ("batch", ""),
    "agentBlendCheckList": ("read", ""),
    "agentBlendCheckRead": ("read", ""),
    "agentBlendCheckAsk": ("analysis", "整理组合核实方向"),
    "agentBlendCheckFile": ("internal", "下载组合核验统计"),
    "agentReview": ("accept", "提交 Mapping 专家评审"),
    "agentPreview": ("read", ""),
    "agentHistory": ("read", ""),
    "agentApply": ("mapping", "按评审结果转入 Mapping 新版"),
    "agentScan": ("analysis", "分析跨系统候选表"),
    "agentDraft": ("mapping", "生成初版 Mapping"),
    "agentOpinion": ("analysis", "本机复核来源假设"),
    "agentDetail": ("read", ""),
    "agentList": ("read", ""),
    "agentSheet": ("internal", "导出 Mapping 评审稿"),
    **{name: ("read", "") for name in ("sourceTables", "sourceFields", "sourceCheck")},
    "sourceImpact": ("mapping", ""),
    "sourceDraft": ("mapping", "暂存对源草稿"),
    "sourceResume": ("mapping", "查看对源草稿"),
    "sourceAdvice": ("mapping", "请求本机对源比选"),
    "sourceReport": ("internal", "导出对源核对表"),
    "sourceApply": ("mapping", "归档智能对源方案"),
    **{name: ("read", "") for name in ("index", "history", "change")},
    "split": ("mapping", ""),
    "create": ("mapping", "创建访谈批次"),
    "toggle": ("mapping", "调整访谈进度"),
    "preview": ("mapping", ""),
    "impact": ("mapping", ""),
    "apply": ("mapping", "归档访谈及字典补录"),
    "draftPreview": ("mapping", ""),
    "draftSave": ("mapping", "保存访谈修订草稿"),
    "todos": ("read", ""),
    "download": ("internal", "导出项目访谈表"),
}
LIBRARY = {
    "history": ("read", ""),
    "preview": ("publish", ""),
    "export": ("publish", "导出脱敏知识包"),
    "inspect": ("share", ""),
    "receive": ("share", "接收离线知识"),
}
KNOWLEDGE = {
    "rehearse": ("analysis", ""),
    "rehearsalPack": ("internal", "导出合成回归用例"),
    "list": ("read", ""),
    "publish": ("publish", "发布知识或需求"),
    "adopt": ("share", "引用知识版本"),
}
REQUIREMENTS = {
    "delta": ("read", ""),
    "deltaSave": ("analysis", "记录发文修订研判"),
    "deltaAdvice": ("analysis", ""),
    "deltaExport": ("internal", "导出发文修订底稿"),
    **{op: ("read", "") for op in ("index", "matrix", "detail", "snapshot", "mappings", "options")},
    "check": ("analysis", ""),
    "suggest": ("analysis", ""),
    "reuse": ("analysis", "沿用监管要求方案"),
    "assign": ("analysis", "分派监管要求"),
    "save": ("analysis", "保存实施方案"),
    "submit": ("analysis", "提交监管要求验收"),
    "review": ("accept", "验收监管要求"),
    "return": ("accept", "退回监管要求"),
    "reopen": ("analysis", "重开监管要求"),
    "export": ("internal", "导出监管要求追踪矩阵"),
}
DIAGNOSIS = {
    **{op: ("read", "") for op in ("index", "guide", "detail", "related", "analyze")},
    "save": ("issue", "保存归因复盘"),
    "submit": ("issue", "提交归因复核"),
    "withdraw": ("issue", "撤回归因复核"),
    "approve": ("accept", "复核归因"),
    "return": ("accept", "退回归因"),
    "proposal": ("share", ""),
    "link": ("share", "归因关联研发需求"),
    "export": ("internal", "导出归因复盘"),
}
ISSUES = {
    **{op: ("read", "") for op in ("index", "template", "history")},
    "match": ("issue", ""),
    "preview": ("issue", ""),
    "submit": ("issue", "导入外部问题台账"),
    "bulk": ("issue", "批量处置问题"),
    "exportInfo": ("internal", ""),
    "export": ("internal", "导出问题台账底稿"),
}
CUSTOMER = {
    "collectList": ("read", ""),
    "collectSuggest": ("mapping", ""),
    "collectPlan": ("mapping", ""),
    "collectCreate": ("mapping", "登记元数据采集单"),
    "collectDetail": ("read", ""),
    "collectPackage": ("internal", "导出元数据采集包"),
    "collectReport": ("internal", "导出采集验收底稿"),
    "collectCancel": ("mapping", "取消元数据采集"),
    "collectIssue": ("issue", "登记字典采集缺口"),
    "versions": ("read", ""),
    "fields": ("read", ""),
    "detail": ("read", ""),
    "impact": ("read", ""),
    "issue": ("issue", "登记元数据问题"),
    "batchPreview": ("mapping", "批量预检客户字典"),
    "batchSave": ("mapping", "批量归档客户字典"),
    "preview": ("mapping", "预检客户元数据"),
    "save": ("mapping", "归档客户元数据"),
    "proposal": ("mapping", "预览元数据引用"),
    "adopt": ("mapping", "同步工作簿来源定义"),
    "export": ("internal", "导出客户元数据"),
}
RELEASES = {
    "kit": ("deploy", "下载发布接入包"),
    "advise": ("read", ""),
    "index": ("read", ""),
    "detail": ("read", ""),
    "proofs": ("deploy", ""),
    "exercise": ("deploy", "执行离线发布演练"),
    "withdraw": ("deploy", "撤回远程预检"),
    "reject": ("confirm", "退回远程预检"),
    "collect": ("confirm", "采集远程核实回执"),
    "resolve": ("confirm", "登记远程核实结论"),
    "export": ("internal", "导出发布记录"),
    "ticket": ("internal", "导出变更单"),
    "pkgList": ("read", ""),
    "pkgReg": ("deploy", "登记取数工程包"),
}
QUALITY = {
    "sweepRows": ("read", ""),
    "traceRow": ("read", ""),
    "traceFile": ("internal", "导出质量取数核验表"),
    "traceMoves": ("read", ""),
    "traceOrder": ("analysis", "逐笔核查排序"),
    "traceMovesFile": ("internal", "导出两轮逐笔贡献对照"),
    "scopePack": ("internal", "导出送测退回核对底稿"),
    "scopeFile": ("issue", "登记送测退回"),
    "scopeDetail": ("read", ""),
    "scopeResolve": ("accept", "核验重送范围或撤回约定"),
    **{name: ("read", "") for name in ("govList", "govDetail", "govRows")},
    "govAudit": ("accept", "预检整改复测依据"),
    "govSign": ("accept", "批量核验分组整改"),
    "govPackPlan": ("internal", ""),
    "govPack": ("internal", "导出整改反馈表"),
    "govInbox": ("read", ""),
    "govCancel": ("internal", "撤回整改反馈表"),
    "govCollect": ("issue", "预检分组反馈"),
    "govApply": ("issue", "回收分组整改"),
    "govAdvise": ("analysis", "研判治理排查顺序"),
    "govPreview": ("issue", ""),
    "govSync": ("issue", "建立或同步分组整改"),
    "govAssign": ("issue", "分派整改任务"),
    "govReply": ("issue", "提交整改依据"),
    "govReview": ("accept", "核验分组整改"),
    **{
        name: ("read", "")
        for name in ("runs", "detail", "rows", "inspect", "choices", "template", "rosterSample", "scopeHeads")
    },
    **{
        name: ("batch", "")
        for name in ("check", "suggest", "import", "wireChoices", "wirePreview", "singlePreview", "scopeCodes")
    },
    "twinDraft": ("batch", "生成对侧报文测试计划"),
    "twinChoices": ("read", ""),
    "twinReview": ("read", ""),
    "twinSample": ("read", ""),
    "twinSampleFile": ("internal", "导出双侧命中抽查清单"),
    "twinFile": ("internal", "导出报文双侧命中底稿"),
    "demo": ("batch", "装入单表测试练习"),
    "submit": ("batch", "提交单表测试"),
    "stop": ("batch", "停止单表测试"),
    "close": ("accept", "确认单表复测"),
    "rules": ("internal", "导出单表测试规则"),
    "download": ("internal", "导出单表测试底稿"),
}
CROSS = {
    **{name: ("read", "") for name in ("runs", "detail", "rows", "inspect", "analyze", "template", "packs", "pack", "editions")},
    **{name: ("batch", "") for name in ("check", "import", "importPack", "packCheck")},
    "demo": ("batch", "装入跨表演练"),
    "submit": ("batch", "提交跨表勾稽"),
    "stop": ("batch", "停止跨表勾稽"),
    "close": ("accept", "确认勾稽复测"),
    "reviewEdition": ("accept", "复核勾稽制度版本"),
    "plan": ("internal", "导出勾稽口径"),
    "download": ("internal", "导出勾稽底稿"),
}
EXTRACTS = {
    "composeLab": ("read", ""),
    "composeTrialLab": ("read", ""),
    "priorLab": ("read", ""),
    "replayLab": ("read", ""),
    "blendLab": ("read", ""),
    "composeProof": ("read", ""),
    "composeFile": ("internal", "导出字段组成证据"),
    "outputTrace": ("read", ""),
    "mergePlan": ("read", ""),
    "mergeRecord": ("read", ""),
    "mergeRows": ("read", ""),
    "mergeBuild": ("batch", "核对跨场景主键和主表覆盖"),
    "mergeUse": ("batch", "生成合并送测材料"),
    "mergeCancel": ("batch", "停止跨场景核对"),
    "mergeFile": ("internal", "导出跨场景核对底稿"),
    "groupLab": ("read", ""),
    "groupPlan": ("read", ""),
    "groupCheck": ("batch", "预检多场景来源"),
    "groupStart": ("batch", "执行多场景联调"),
    "groupStop": ("batch", "停止整组联调"),
    "groupList": ("read", ""),
    "groupStatus": ("read", ""),
    "review": ("read", ""),
    "plan": ("read", ""),
    "runs": ("read", ""),
    "detail": ("read", ""),
    "records": ("read", ""),
    "demo": ("batch", "装入联调练习材料"),
    "submit": ("batch", "执行源表联调"),
    "stop": ("batch", "停止源表联调"),
    "close": ("issue", "确认联调复测"),
    "package": ("internal", "导出联调工程"),
    "pgPreview": ("read", ""),
    "pgPackage": ("internal", "导出 PostgreSQL 工程"),
    "jobPreview": ("read", ""),
    "jobPackage": ("internal", "导出目标库作业"),
    "pgList": ("read", ""),
    "pgDetail": ("read", ""),
    "pgCheck": ("batch", "预检工程回执"),
    "pgRegister": ("batch", "留存工程回执"),
    "pgIssue": ("issue", "登记工程回执问题"),
    "pgReview": ("internal", "导出工程回执底稿"),
    "download": ("internal", "导出联调结果"),
}
COLLABORATION = {
    "submit": ("share", "提交共享复核"),
    "resolve": ("publish", "处理共享复核"),
    "withdraw": ("share", "撤回共享"),
    "extract": ("read", ""),
    "related": ("read", ""),
    "inbox": ("read", ""),
    "versions": ("read", ""),
    "products": ("read", ""),
    "export": ("product", "导出需求清单"),
    "signal": ("share", "关联产品需求"),
    "move": ("product", "推进研发状态"),
    "feedback": ("issue", "登记产品回访"),
    "trialOptions": ("issue", ""),
    "trialRecord": ("internal", "导出项目回访底稿"),
}


def is_local(host):
    return bool(re.fullmatch(r"(?:localhost|127\.0\.0\.1)(?::[0-9]{1,5})?", host))


def origin_allowed(headers, login=False):
    host = headers.get("Host", "")
    origin = headers.get("Origin")
    if headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
        return False
    if not origin:
        return not login
    return origin == "https://" + host or (is_local(host) and origin == "http://" + host)


def action(path, body):
    if path == "/api/projects":
        return "admin", "创建项目"
    if path == "/api/run":
        jobs = body.get("jobs")
        if not isinstance(jobs, list) or not jobs or not all(isinstance(j, dict) for j in jobs):
            raise ValueError("请选择要执行的任务")
        if any(j.get("kind") in ("deploy", "ssh", "package") for j in jobs):
            return "deploy", "提交部署任务"
        return "analysis", "提交实施任务"
    if path == "/api/batches/export":
        return (
            ("internal", "导出内部底稿") if body.get("scope") == "internal" else ("handover", "导出客户摘要")
        )
    if path in ("/api/batches", "/api/knowledge"):
        op = checked(body.get("op", "list"), 30)
        return (BATCHES if path == "/api/batches" else KNOWLEDGE).get(op, ("", ""))
    if path == "/api/references":
        from .atlas import RIGHTS

        return RIGHTS.get(checked(body.get("op"), 24), ("", ""))
    if path == "/api/requirements":
        return REQUIREMENTS.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/diagnosis":
        return DIAGNOSIS.get(checked(body.get("op"), 24), ("", ""))
    if path == "/api/issues":
        return ISSUES.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/customer":
        return CUSTOMER.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/releases":
        return RELEASES.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/assistant":
        return ASSISTANT.get(checked(body.get("op"), 22), ("", ""))
    if path == "/api/reruns":
        return RERUNS.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/schedule":
        return SCHEDULE.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/dossiers":
        return DOSSIERS.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/standards":
        return STANDARDS.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/regime":
        return REGIME.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/ledgers":
        return LEDGERS.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/deltas":
        return DELTAS.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/rulebooks":
        return RULEBOOKS.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/meetings":
        return MEETINGS.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/interviews":
        return INTERVIEWS.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/library":
        return LIBRARY.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/cross":
        return CROSS.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/wire-spec":
        from .wire_desk import RIGHTS

        return RIGHTS.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/mart":
        from .mart import RIGHTS

        return RIGHTS.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/quality":
        return QUALITY.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/extract":
        return EXTRACTS.get(checked(body.get("op"), 20), ("", ""))
    if path == "/api/collaboration":
        return COLLABORATION.get(checked(body.get("op"), 24), ("", ""))
    return POSTS.get(path, ("", ""))


def guard(service, person, path, body):
    """Return a short project audit descriptor. Never capture user text, file paths, or payloads."""
    if path in ("/api/plan", "/api/convert"):
        if person and not (person.admin or person.grants):
            raise team.Denied("当前账号暂未分配项目")
        return None
    if path == "/api/team":
        # Management checks owner/admin scope independently.
        return None
    if path == "/api/models":
        # 模型配置属于本机能力，不绑定单个项目；管理员校验在模型中枢内完成。
        if person and not (person.admin or person.grants):
            raise team.Denied("当前账号暂未分配项目")
        return None
    project = checked(body.get("project", ""), 50)
    right, label = action(path, body)
    if person:
        if not right:
            raise team.Denied("该操作未配置授权")
        if right == "admin":
            if not person.admin:
                raise team.Denied("仅管理员可创建团队项目")
        else:
            person.require(project, right)
        if path == "/api/confirm":
            with service.db() as db:
                source = db.execute(
                    "SELECT member FROM team_submission WHERE project=? AND task=?",
                    (project, checked(body.get("id"), 40)),
                ).fetchone()
            if not source or source["member"] == person.id:
                raise team.Denied("请由另一位有发布确认权的成员复核团队预检")
        if path in (
            "/api/cases",
            "/api/batches",
            "/api/batches/export",
            "/api/knowledge",
            "/api/references",
            "/api/library",
            "/api/standards",
            "/api/regime",
            "/api/meetings",
            "/api/ledgers",
            "/api/deltas",
            "/api/rulebooks",
            "/api/interviews",
            "/api/schedule",
            "/api/assistant",
            "/api/reruns",
            "/api/dossiers",
            "/api/collaboration",
            "/api/requirements",
            "/api/diagnosis",
            "/api/issues",
            "/api/customer",
            "/api/extract",
            "/api/mart",
            "/api/quality",
            "/api/cross",
            "/api/wire-spec",
            "/api/releases",
        ):
            body["actor"] = person.name
        if path == "/api/run":
            for job in body["jobs"]:
                if job.get("kind") in ("weekly", "delivery") and isinstance(job.get("payload"), dict):
                    job["payload"]["owner"] = person.name
    if not label:
        return None
    return (project, label, body.get("id") or body.get("parent") or "")


def record(service, person, event, result=None, outcome="成功"):
    if not event:
        return
    project, label, key = event
    if isinstance(result, dict):
        key = result.get("id") or result.get("ids") or key
        if label == "创建项目":
            project = key
    if not isinstance(project, str) or not re.fullmatch(r"(?:huadong|[0-9a-f]{32})", project):
        project = ""
    # 工作簿以递增版本号标识，审计中须能对应到具体版本。
    if label in BOOK_LABELS and isinstance(result, dict) and result.get("bookVersion"):
        with service.db() as db:
            team.audit(db, person, project, label, f"V{result['bookVersion']}", outcome)
        return
    keys = key if isinstance(key, list) else [key]
    subject = ",".join(
        v for v in keys[:4] if isinstance(v, str) and re.fullmatch(r"(?:RP)?[a-f0-9]{32}(?:-\d{1,8})?", v)
    )
    with service.db() as db:
        team.audit(db, person, project, label, subject, outcome)

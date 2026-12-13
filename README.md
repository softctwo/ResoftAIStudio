# RegPilot · 监管报送实施工作台

RegPilot 0.104 帮助已有监管报送产品的团队完成现场实施。把业务原话落实到 IT-Mapping，把发文落实到可测试的规则，再用同一批业务键追查新旧报送差异。已有产品继续负责正式报送。

[空白项目上手](docs/intake.md) · [分环节操作与截图](docs/workflows.md) · [团队版](docs/team.md) · [桌面版](desktop/README.md) · [开发与验证](docs/engineering.md)

![RegPilot 工作台，交付待办与项目草稿分开显示](docs/overview.png)

## 第一次使用

**从公开源码试用**　需要 Node.js 22.13+、npm、Python 3.10+ 和支持 JSON 函数的 SQLite。在项目根目录运行以下命令，然后访问[本机工作台](http://127.0.0.1:8765/)。首次运行使用合成演练数据。本地模型可按需安装，详见[开发环境](docs/engineering.md#从源码开发)。

```sh
npm ci
npm run build
npm run server
```

**已有安装包**　以下路径指本地构建产物。公开仓库不包含客户材料、二进制应用和模型权重。

- **macOS 桌面端**　双击 `desktop/release/RegPilot.app`。此构建适用于 Apple 芯片 Mac，使用本机临时签名。需要 Python 3.10+，本地模型推理另需 Ollama。桌面端自动启动本机沙箱。详见[桌面使用说明](desktop/README.md)。
- **Windows x64 桌面端**　完整解压 `release/RegPilot-Windows-x64-Lite.zip` 或带模型的 `RegPilot-Windows-x64.zip`。打开 `RegPilot.exe`，内置 Python。使用管理员认可的软件包，详见[Windows 试点与校验](docs/windows.md)。
- **服务端沙箱**　解压 `release/RegPilot-Server.zip` 后进入 `RegPilot-Server` 目录，在 macOS 或 Linux 运行以下命令。发布包已有前端和锁定的模型文件，工具本身仅依赖 Python 3.10+ 标准库。浏览器访问 [本机工作台](http://127.0.0.1:8765/)。
- **连接同一个沙箱**　桌面默认使用独立数据目录，和浏览器预览互不共享。桌面端在「工作空间 → 连接中心」添加管理员提供的 HTTPS 根地址，另开团队窗口并用个人凭证登录。可选择每次启动先选工作台。也支持[固定服务地址启动](desktop/README.md)。

```sh
python3 -m server.app --host 127.0.0.1 --port 8765
```

在「服务端沙箱 → 备份与恢复」核查资产和证据。Mac 本机模式可创建加密备份、恢复到独立副本并选择下次启动的工作区。服务器管理员可使用[受控备份命令](docs/vault.md)，加密文件操作另需 Node.js 22.13+。

## 先核对三个关键结果

1. **业务口径是否编对。** 已有项目工作簿时先用[访谈统筹](docs/brief-survey.md)筛出同名但定义、来源或加工配置不同的字段，再[为加工空缺找参照和追问](docs/brief-examples.md)。[按加工空缺或字段主题分岗发放](docs/brief-focus.md)，多场答复回收后[逐项核对答复和原 Mapping](docs/brief-consistency.md)，[只对所选原题发起补访](docs/brief-targeted.md)，[根据答复反查项目字典](docs/brief-sources.md)，[检查答复错位并按场次整理访谈草稿](docs/brief-drafts.md)。其他场次提交后[核对草稿与新版 Mapping](docs/meeting-bridge.md)。初次体验可在「需求访谈」载入访谈示例，用[取数依据核对](docs/dialogue.md)把分段问答、口径改动和补录需求对应到字段，查看每项来源、原话、单位、过滤和默认值。按取数设计[生成合成输入](docs/trial-seed.md)，由业务独立回填预期。进入[业务验算](docs/meeting-trials.md)，用应纳入、应排除和应拦截的例子核实取数结果。通过后再[模拟常见取数错误](docs/trial-probe.md)检查是否还缺反例。对未检出项[追加补测输入](docs/trial-supplement.md)，保留原有预期，重验后交给另一位同事复核。[Excel 模板](docs/IT-Mapping.xlsx)和[合成工作簿](docs/IT-Mapping-Example.xlsx)可离线填写。
2. **规则能否检出预期错误。** 在「质量规则」打开贷款明细演练，对照原文和触发条件，查看[规则改动前后的实际命中](docs/rule-impact.md)。首期无历史基准时可[直接送测单份报文](docs/quality-direct.md)。将[本次报文送测](docs/quality-wire.md)，[按列对应生成基准计划](docs/quality-mirror.md)，[核实报文一致但双方都违反规则的记录](docs/quality-twins.md)，[按组抽查业务键](docs/quality-sample.md)，[调查同错原因并验证整改](docs/quality-investigation.md)。按日期、机构和业务维度确认[送测范围](docs/quality-population.md)，再按责任组整改，核实原出错业务键有无复测、是否换了范围。
3. **差异为什么发生。** 在「交付批次」用[报表表样](docs/report-grid.md)核对指标，[按两侧明细复算一格报表](docs/grid-breakdown.md)或[按原值批量核对同列分项](docs/grid-axis.md)，[核对并复用上期归类](docs/grid-history.md)，或用[报文比对](docs/wire.md)对齐业务键并逐列追查原始差异。[定长报文](docs/wire-fixed.md)可按字节或字符核对控制记录和原文位置。[XML 报文](docs/wire-xml.md)能按记录路径查到差异所在的元素、属性与原件位置。跨机构合同号重复时，可[取上级机构和合同组成联合键](docs/wire-context.md)。按[分轮比对演练](docs/batch-delivery.md)从汇总下钻到原始行。大量差异可[按字段和规则分组](docs/delta-queue.md)，查看[取值分布](docs/delta-pairs.md)，再分批选取尚未调查的业务键。用[字段核查](docs/delta-fields.md)追到原文件和加工前后的具体取值。再[反查 Mapping](docs/delta-mapping.md)，对照取数约定、原访谈和版本变化。可用[同源回放](docs/delta-replay.md)让两版 ETL 在同一份源快照上执行，逐笔核实哪些差异可以复现。结合源账、加工重算、历史回执和审批凭据，分别调查历史错报、加工偏差、人工调整和手工台账缺口。证据不足时保留待查，涉及调整时走专项核查。缺失项通过[补录台账](docs/ledgers.md)单独审核并保留原始基线。

工作台将待复核、逾期、验算失败等事项与项目草稿分开。可以按环节筛选，输入标题、标识或责任人搜索，再点一行打开原记录。每类最多显示 40 项，有更多时以「+」提示，检索在截取前进行。右侧「问题跟进」另列问题单。**有记录的环节不代表已验收**，各阶段完成情况取自实施计划。

## 按现场工作查手册

| 现场工作 | 操作与依据 |
| --- | --- |
| 项目启动 | [实施手册](docs/implementation.md) · [计划和多项目管理](docs/schedule.md) · [报表范围与逐表核验](docs/report-scope.md) · [晨会简报](docs/assistant.md) |
| 法规分析 | [PDF 原页核对](docs/pdf.md) · [监管要求追踪](docs/requirements.md) · [修订影响](docs/changes.md) |
| 访谈与业务确认 | [跨场景访谈统筹](docs/brief-survey.md) · [会前提纲和分岗答复](docs/briefings.md) · [跨场分岗发放与补访](docs/brief-dispatch.md) · [批量回收与冲突取舍](docs/brief-returns.md) · [保留原件按场次回收](docs/brief-deferred.md) · [核名和新版衔接](docs/brief-continuity.md) · [换版后继续回收原题](docs/brief-carry.md) · [问答取证与补访](docs/dialogue.md) · [逐项核实](docs/meetings.md) · [Excel 发放回填](docs/interviews.md) |
| 元数据与取数 | [客户字典](docs/customer.md) · [只读采集](docs/collection.md) · [标准接口](docs/standards.md) · [多系统对源](docs/sources.md) · [联调、组合键与离线工程](docs/etl.md) · [批量联调](docs/etl-groups.md) · [跨场景合并与差异行追溯](docs/etl-merge.md) · [合成贷款演练包](docs/RegPilot-Loan-Practice.zip) |
| 数据工程 | [PostgreSQL 工程](docs/postgres.md) · [结果回执](docs/pg-receipts.md) |
| 映射准确性 | [取数范围反例](docs/meeting-boundary.md) · [造数](docs/trial-seed.md) · [业务样例](docs/meeting-trials.md) · [检出能力](docs/trial-probe.md) · [问题和复测](docs/trial-cases.md) |
| 规则与治理 | [原文与规则](docs/rulebooks.md) · [拆解原文与条款审校](docs/rule-assist.md) · [余额与额度比较](docs/rule-order.md) · [组合条件与例外](docs/compound-rules.md) · [条件复测](docs/conditions.md) · [分组整改](docs/governance.md) |
| 数据测试 | [单表](docs/quality.md) · [退回与重送](docs/scope-returns.md) · [跨表勾稽](docs/cross.md) · [报表表样](docs/report-grid.md) · [报文比对](docs/wire.md) · [批量复测](docs/reruns.md) |
| 归因与产品迭代 | [差异调查](docs/deltas.md) · [反查 Mapping 和访谈](docs/delta-mapping.md) · [同源回放](docs/delta-replay.md) · [逐环节字段核查](docs/delta-fields.md) · [匹配复算底稿](docs/delta-lookup.md) · [同表多列复算](docs/delta-bundle.md) · [汇总与追查流水](docs/delta-rollup.md) · [逐笔归因与抵消核实](docs/delta-parts.md) · [历史问题](docs/issues.md) · [归因复盘](docs/diagnosis.md) · [从调查提炼经验](docs/investigation-reuse.md) · [回归用例库](docs/investigation-reuse.md#回归用例库) · [产品版本联合验收](docs/acceptance.md) · [离线知识交换](docs/exchange.md) |
| 独立资料查证 | [专业知识库](docs/references.md) · [本机入口](http://127.0.0.1:8765/references.html) · 厂商字典、监管制度和中软融鑫产品手册 |
| 项目交付 | [成套交付文档](docs/folio.md) · [交接单与回执](docs/dossier.md) · [部署与回滚](docs/deployment.md) · [加密备份](docs/vault.md) |

## 用一笔差异走完流程

1. 打开「华东银行监管报送项目」。项目名、操作人、日期、发文和明细均为演练样例。通过顶部项目菜单可新建空白项目。新项目的客户材料默认留空，请从项目实际材料开始。
2. 在首页输入「分析元数据，按 IT-Mapping 生成 ETL，造数 50 条并执行监管数据测试」。核对各步骤材料及造数行数后执行。元数据和 ETL 共用映射。ETL 在独立 SQLite 内存库内运行，测试步骤使用本批次生成的明细。打开「成果文件」下载可重放的 SQL 和 CSV。
3. 输入「比对 G01 报表初始化与历史报送数据，再做明细比对并分析原因」。对照两份同日报表样例，先看汇总的 5 组差异，再看 7 项明细差异。账户 AC0003 的初始化余额为 8,750.00 元，历史值为 87.50 元。归因会提示回查 `balance_fen` 字段和分转元规则。100 倍差异是线索，最终原因要用源账验证。
4. 在「合规校验」运行清单检查和跨制度校验。样例分别出现 2 条异常和 4 组差异。选中任务可查看输入、执行记录和明细。人工复核仅表示已看过结果，仍会保留原始问题数。
5. 在「项目交付」生成报告。周报按北京时间取本周一至周日，日期可改。交付文档默认包含项目开始至当天。两者汇总任务记录、输出文件、问题和后续计划，不重复计入之前生成的报告。支持 Word 和 Markdown。
6. 在「应用部署」一键发布本地 G01 演示应用并打开预览。发布第二个不同版本即可验证回滚。SSH 先离线预检目标，只有预检成功且人工再次确认后才能发布。真实目标需登记，详见[部署手册](docs/deployment.md)。

## 两端分工

| 部分 | 模块 | 实际职责 |
| --- | --- | --- |
| 客户端 | React、Electron | 项目切换、自然语言指令、材料导入、计划确认、任务查看、复核、成果导出、部署确认 |
| 沙箱调度 | server/app.py、workbench.py、planner.py | HTTP API、任务注册与编排、参数校验、项目数据与状态、处理失败和服务中断 |
| 本机模型 | server/runtime.py、local_model.py | 通过回环地址调用 Ollama，协助选择工具、复核样本、调查方式和验收方式 |
| 数据工具 | server/office.py、analysis_tools.py | 只读提取文档内容、发文主题定位、元数据分析、生成和执行 SQL、规则检查、报表与明细比对、差异归因 |
| 交付及运维 | server/report.py、deploy.py | Word 与 Markdown、静态应用版本切换、受控 SSH 发布、健康检查与失败回退 |

### 智能体如何工作

本版注册了 13 个场景智能体，最多串联 4 步。输入先由中文业务词和字符 n-gram TF-IDF 分类器识别，本地模型在受限工具集合中协助规划。计划必须由用户检查和提交。每个智能体调用专用工具得到证据，模型从证据与候选核验方法中选择复核建议。余额使用 Decimal 计算。模型没有直接编写并执行命令或任意 SQL 的权限。

- 调度器支持三个后台工作线程。执行失败会停止同一批次的后续步骤。检测到数据问题会进入待确认状态并保留证据，其他分析步骤可继续。服务重启时未完成任务会标记失败，尤其不会自动重发 SSH 请求。
- 打包模型为 Qwen3 0.6B。受控运行时关闭云端能力，使用本机随机端口。模型不可用或关闭时保留本地意图识别和各项工具。模型输入包括任务描述、指标和至多四行结果样本。模型可能选错任务或核验重点，审核时请以原文和可复算结果为准。
- 发文工具按原文位置标注关键词、日期和实施建议。规则和制度勾稽使用可编辑的演练清单，未内置完整有效的监管制度库。正式解读、归因和合规结论应由业务人员确认。

### 运行边界

- 每个数据目录仅运行一个服务实例。本机独立模式或使用单一共享令牌时，同一实例的全部项目均可访问。通过[团队初始化](docs/team.md)可启用个人身份与项目角色，复核知识和确认 SSH 发布要求另一位授权成员操作。尚无企业单点登录、防篡改审计、自动清理或数据库加密。
- 桌面嵌入模式使用临时令牌。本地浏览器模式默认仅监听回环地址，未配置令牌时本机进程可调用 API。团队服务使用受信 HTTPS 网关，静态页面与 API 同源。Python 开发服务不直接暴露到公网。真实 SSH 发布仅限已核准的独立服务实例和受信操作人。
- 服务端在 `.data/sandbox/` 保存 SQLite 任务、原始输入快照、成果和部署版本。可通过 `RESOFT_DATA_DIR` 覆盖。桌面默认使用 `~/Library/Application Support/RegPilot/sandbox/`。所有演练请使用合成或已获准的脱敏数据。
- 本版采用受限工具、内存数据库、项目目录和嵌入页面隔离。服务端没有操作系统级多租户容器隔离。生产试点前需结合实际数据库方言、审批、权限、数据留存及密钥管理要求完成接入和验收。
- SSH 适配对象为 Linux 上由用户级 systemd 管理的 JAR。已完成本地替身和接收端测试，未连接真实服务器。远程任务预检与发布分开，人工确认会重新核对授权、制品和配置摘要。

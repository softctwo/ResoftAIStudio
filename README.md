# RegPilot · 监管报送实施工作台

RegPilot 0.56 面向已有监管报送产品的实施团队。用一个项目串起发文要求、元数据、映射、造数、测试、差异复核、交付和部署。既有系统继续负责采集、正式报表和报送。工作台通过文件与它交换数据，不会替用户上报或写入银行数据库。

[规则改动验算](docs/rule-impact.md) · [条款审校](docs/rule-assist.md) · [组合条件与例外](docs/compound-rules.md) · [条件必填与复测](docs/conditions.md) · [送测范围核对](docs/quality-population.md) · [核名与跨版答复](docs/brief-continuity.md) · [会前提纲与分岗答复](docs/briefings.md) · [验算问题和复测](docs/trial-cases.md) · [访谈范围反例](docs/meeting-boundary.md) · [送审前业务样例验算](docs/meeting-trials.md) · [报表范围与逐表核验](docs/report-scope.md) · [Excel 报表原格核对](docs/report-grid.md) · [分组整改与逐键核验](docs/governance.md) · [成套交付文档](docs/folio.md) · [补录与专用台账](docs/ledgers.md) · [报表和明细差异调查](docs/deltas.md) · [发文与质量规则](docs/rulebooks.md) · [单表和多源访谈、追问回收](docs/meetings.md) · [多系统智能对源](docs/sources.md) · [产品版本联合验收](docs/acceptance.md) · [标准接口与跨项目复用](docs/standards.md) · [示例模板](docs/标准接口模板.xlsx) · [法规修订影响](docs/changes.md) · [加密备份与恢复](docs/vault.md) · [PDF 发文与原页核对](docs/pdf.md) · [项目研判与晨会简报](docs/assistant.md) · [批量复测](docs/reruns.md) · [计划与多项目管理](docs/schedule.md) · [项目交接与回执](docs/dossier.md) · [Excel 访谈与回填](docs/interviews.md) · [离线知识交换](docs/exchange.md) · [多表勾稽](docs/cross.md) · [问题归因与复用](docs/diagnosis.md) · [导入与跟踪历史问题](docs/issues.md) · [单表批量测试](docs/quality.md) · [监管要求追踪](docs/requirements.md) · [空白项目上手](docs/intake.md) · [客户字典与变更追溯](docs/customer.md) · [组合键关联、源表联调与离线工程](docs/etl.md) · [团队权限、知识共享与研发迭代](docs/team.md) · [交付批次与验收演练](docs/batch-delivery.md) · [实施与项目复用手册](docs/implementation.md) · [空白 Excel 模板](docs/IT-Mapping.xlsx) · [合成示例工作簿](docs/IT-Mapping-Example.xlsx)

![RegPilot 项目总览](docs/overview.png)

## 本版工作流

[规则改动验算](docs/rule-impact.md)让原文初选与拟定规则使用相同合成样例。筛查少报、多报和适用变化，引用差异样例独立填写业务预期，再次造数时重验。复核与内部说明书保留同版依据。

在「质量规则 → 编制规则 → [条款审校](docs/rule-assist.md)」汇总待人工判断和口径改动项。已启用本机模型时，可以整批比选初选字段和类型，暂停后继续，点分歧项回到原文。比选不会修改草稿或代为确认。

一条规则涉及多个状态、业务类型和核销例外时，可按发文生成[组合条件](docs/compound-rules.md)。核对业务含义后，先用边界样例验算，再用[五条规则和四轮合成数据](docs/Compound-Example.zip)复测。内部底稿单列符合例外的源行。

在[交付批次](docs/batch-delivery.md#条件必填与金额对平)比对本期和历史时，把附加规则与原异常按业务键交叉核验。即使金额全部对平，也能定位首次出错的版本和当时的行号。汇总组无法证明逐笔结果时，须保留人工依据。

检查“逾期贷款必须填逾期天数”时，先看[实际触发的业务键](docs/conditions.md)。原先漏报的贷款若被改成正常，系统保留原异常，按源行展示状态变化。条件未触发、触发值不明确和补齐天数分开核验，整改清单与验收沿用同一口径。

在「质量规则」或「数据测试」启用[送测范围核对](docs/quality-population.md)。按报告日、机构和业务代码核实参检数据，可从 [Excel 演练表](docs/Quality-Roster.xlsx)粘贴应报组合，核对总量相同但机构和币种交叉错位的情况，保留排除原因和原行号。预检失败可[登记退回、按原范围重送并核验](docs/scope-returns.md)。业务规则和范围问题分别关单，问题行移出范围仍会提示业务键覆盖不足。

在「项目交付 → 报表范围」导入[实施范围清单](docs/Report-Register.xlsx)。按报告日、制度、表号和机构安排负责人及计划，逐表核对十个环节的依据，集中提交和独立复核。「项目研判 → 逐表核验」可直接定位缺口。[范围与核验说明](docs/report-scope.md)

还没有访谈纪要时，在「需求访谈」选取目标接口，按需登记客户字典，点「生成访谈提纲」。按岗位和会议时长准备问题，现场记录或回收岗位 Excel，核对更正后转为待审草稿。[用本金余额核实分与元的例子](docs/briefings.md)。旧接口缺名或重名时可[按字段 ID 核名及衔接新版答复](docs/brief-continuity.md)，分开处理已保留和需重新确认的答复。

在「需求访谈」导入业务纪要，选择目标接口和客户字典，按原话核对每个字段的来源和加工。将未决问题导成 Excel，回收答复并完成独立复核后生成新版 IT-Mapping。联调通过真实文件验证筛选、换算、主键与空值。[逐步演练](docs/meetings.md)

在「业务口径 → 取数范围」核对明确的纪要条件和待审设计。举例说明哪些记录会被多纳入或漏掉，定位原话，修正条件或登记变更单及生效依据。[范围核对与反例](docs/meeting-boundary.md)

![访谈逐项核实](docs/meeting.png)

在「需求访谈 → 影响预检 → 验算业务样例」下载待审方案专用的 Excel。以业务方独立确认的纳入、排除和拦截预期，验证筛选范围、主键、关联及每个输出字段。保留失败轮次，改动映射后可按相同样例复测。[验算、原格与复测操作](docs/meeting-trials.md)

独立验算的差异和覆盖缺口进入项目问题台账。按首轮查找相同样例的后续执行，区分原样复测、样例补充和口径变更，自动保留重开记录。周报按截止日汇总。[工单归集、复核和研发反馈](docs/trial-cases.md)

![多源样例逐项追溯](docs/trial-trace.png)

在「质量规则」将已解读发文绑定到项目目标表或客户字典，逐条核对规则、人工核验与不适用项，运行正反例和边界值。按适用期选用已发布版本，跟踪初测、复测和问题单。[质量规则与整改手册](docs/rulebooks.md)

![条款与检查条件](docs/rulebook.png)

在「数据测试」或「合规校验」结果中打开「分组整改」。按机构或责任部门分派异常，生成可独立流转的 Excel 反馈表并批量回收处置依据。复测时按键核对首轮和整改期间新增的异常，集中核验同批反馈。通过「项目研判 → 整改跟进」生成内部简报。已核验记录可为同一项目后续排查提供参考。[治理实操](docs/governance.md)

在「交付批次 → 报表表样」直接选择两份 Excel，按行码、列码匹配换序的报表，分侧换算单位。点击「查看原格」并排核实原值和坐标，复测时锁定基准和取值定义。[表样演练与限制](docs/report-grid.md)

在「差异调查」从报表或明细追到原始行，通过 Excel 回收独立复算、调前值和台账凭据，区分加工、历史报送、人工调整等原因。跟踪复核、逐键复测与正式回执，按版本生成 Word 和 Excel。[调查与验证手册](docs/deltas.md)

![逐笔复算与证据](docs/delta.png)

「补录台账」按业务键核实系统覆盖与台账单据。发布时保留原始系统数据，仅添加未入账的有效记录，可沿用原基准继续复测。[从漏报调查到补录复测](docs/ledgers.md)

![按键核实补录范围](docs/ledger.png)

在「项目交付 → 成套文档」按选取的成果一次编制 8 类 Word，复用 Excel 编排、预览、保存个人草稿并核对获准的客户分册。[文档编制与校验](docs/folio.md)

![交付分册预览](docs/folio.png)

「项目交付」会汇集访谈、规则、调查和补录记录。点击来源核对原版，将未决口径、规则复核、逾期处置、台账到期带入项目待办。周报按期末回放状态，客户摘要另行审查范围。[交接与回执手册](docs/dossier.md)

在「ETL 开发 → 智能对源」比较不同业务系统的候选表，批选低风险字段，对歧义逐项比选，暂存草稿并在预检后归档新版 Mapping。见[智能对源操作手册](docs/sources.md)。

在「产品需求池」合并各项目的产品问题，按版本选择代表项目回访、全项目回访或逐项实测。通过条件、复测状态和影响范围供研发人员核对，各项目保留实测依据。见[版本验收与回访手册](docs/acceptance.md)。

已有成熟的报送产品时，先在「公司知识库 → 标准接口库」导入产品定义，或从已归档 Mapping 中选取目标表。新项目可以按需选表生成工作簿，预检新版本对联调的影响。客户源字段和加工逻辑留在各自项目。[接口模板](docs/标准接口模板.xlsx) · [版本与采纳手册](docs/standards.md)。

首页可问“今天优先处理什么”“我负责的逾期产品问题”“测试进展”“交付还缺哪些材料”。可点击证据进入原记录，归档项目内部 Word 简报，或查找已发布的经验。详见[项目研判与晨会简报](docs/assistant.md)。

在「交付批次 → 批量复测」一次更换修正文件，沿用既有口径执行联调、单表、合规、跨表及比对。联调结果按依赖传递，历史基准锁定，复测后可逐项复核并导出记录。详见[批量复测手册](docs/reruns.md)。

「项目总览 → 实施计划」生成七阶段时间轴，登记并核对里程碑。多项目概览只汇总本人可访问的项目。计划逾期和阻塞进入待办，历史周报按当期保存的计划统计。[查看计划手册](docs/schedule.md)。

在「项目交付 → 交接清单」按阶段整理成果、检查期限和问题、独立复核、生成客户摘要或内部底稿。登记客户回执后，整改意见可自动创建工单，进度进入周报。详见[交接清单手册](docs/dossier.md)。

在「ETL 开发 → 访谈协同」按取数场景发放六页 Excel，接收多次答复或按客户字典匹配。逐行对照发出版本、项目现值、答复，预检影响范围后另存新版本。见[访谈与字典回填手册](docs/interviews.md)。

从「问题台账 → 归因复盘」查看重复信号、关联多轮工单、核对原始依据。项目可复用已复核的纠正措施，多个问题可以并入同一研发需求。详见[复盘与防复发手册](docs/diagnosis.md)。

在「问题台账」导入 Excel / CSV，映射状态和责任人，核对本地与外部修改。保留原始证据、每次变更和研发需求关联，支持批量分派与内部导出。详见[台账交接手册](docs/issues.md)。

在「应用部署」检查本地沙箱、登记的 SSH 环境和发布记录。下载接入包后由现场管理员核准配置，也可以直接运行离线演练验证回退路径。真实远程发布需要独立的预检和人工确认。详见[发布与恢复手册](docs/deployment.md)。

![离线发布演练](docs/release-drill.png)

在「合规校验 → 跨表勾稽」绑定汇总表、逐笔和分项表。导入[勾稽计划 Excel](docs/跨表勾稽计划模板.xlsx) 或在线定义指标、维度、筛选条件和容差。点击差额查看各来源的原行和折算值，复测对照上轮，整组缺失也会列出。见[跨表核算手册](docs/cross.md)。

在「数据测试 → 单表批量测试」导入待测文件或复用联调结果。选择项目字典、工作簿或共享规则，预检后执行。按业务键定位复发、缺行和跳过的异常，核实修复后确认关单。见[单表测试手册](docs/quality.md)。

![单表规则与复测覆盖](docs/quality.png)

「法规与需求 → 要求追踪 → 修订比对」可并排查看新旧口径、查回取数字段与证据、调整拆分合并、批量登记问题和导出内部底稿。参见[发文修订手册](docs/changes.md)。

「法规与需求 → 导入 PDF 发文」可按页提取、核对并追溯原文。Mac 本地桌面端还可以识别扫描件。原文件留在本机，确认文字和页码进入[要求追踪与底稿](docs/pdf.md)。

在「法规与需求」把原文片段分派给项目组，关联具体取数行、验证成果和问题，逐项提交验收。依据变化后回查生效范围。发文修订可按原文和条号沿用方案，验收结论需重新确认。见[监管要求手册](docs/requirements.md)。

![监管要求追踪矩阵](docs/requirements.png)

实际实施请先从顶栏创建空白项目。先单独解读发文，后续复用原文，把已归档的工作簿和客户字典按取数场景带入同一份执行计划。在「输入参数」核对材料来源和摘要。见[空白项目手册](docs/intake.md)。

在「项目资产 → 客户元数据」从 CSV 或 Excel 建立系统字典。与上版对照后，定位受影响的映射、登记问题或将确认的定义写入新版工作簿。ETL 联调会记录使用的字典版本。详见[客户字典手册](docs/customer.md)。

没有现成字典时，在「项目资产 → 采集任务」从已保存的 Mapping 和字典基线补齐范围，交由客户管理员执行只读采集 SQL。回传后核验对象与列数，生成取数缺口底稿并登记问题。见[采集与回收手册](docs/collection.md)。

![客户元数据变化](docs/customer.png)

在「ETL 开发 → 源表联调」保存首个工作簿版本，选择 S03 绑定合成总账。先运行异常样例，查看原始行和工单，再换源复测。通过后直接发起历史核对。可下载独立运行的 Python / SQLite 工程、取数 SQL 和 Excel 整改清单。详见[联调手册](docs/etl.md)。

在就绪场景中打开「PostgreSQL 工程」。客户可用 CSV 或获批只读视图执行，按报告日生成结果，与 SQLite 独立复算后逐行核对。详见[工程与复算手册](docs/postgres.md)。

在「工程回执」回收执行结果，匹配同源联调、沿用已有问题、跟进差异，或直接发起历史比对。周报和交接清单引用回执登记记录。[现场操作手册](docs/pg-receipts.md)。

![工作簿全量检查和源表联调](docs/etl.png)

在「交付批次」运行合成演练。从初检的 23 项差异下钻到两侧原始行，复测时保留同一口径，验证整改和复发，批量登记复测结论并签收。可下载分开的客户摘要和内部底稿。

![交付批次与复测证据](docs/batch.png)

- **交付批次**　CSV / TSV / TXT 支持每侧最多 100 万条、128 MiB。支持异名表头、不同金额单位、组合键、按组汇总及附加质量规则，详情见[交付手册](docs/batch-delivery.md)。
- **项目资产**　从发文追到字段影响、元数据、取数口径和映射版本。原始任务输入与成果可以反查和复用。
- **ETL 开发**　标准工作簿采用八个页签，支持批量访谈 CSV、多取数场景、字段配置、SQL 预览、隔离造数和逐字段验证。
- **数据验证**　按规则定位到异常记录。报表可配置不同的维度名、金额单位和容差。支持明细归因、合规及跨制度核对。
- **问题台账**　自动保留检测证据，区分产品、数据、口径与实施问题，跟踪分派、期限、复测、结论并汇入周报和交付文档。
- **团队交付**　按项目授予七种角色，支持共享内容双人复核、审批与操作记录。使用 ⌘ K 或 Ctrl K 搜字段、问题、任务和批次，从待办直接进入复核或回访。
- **产品迭代**　同类问题并入现有需求，汇总项目覆盖、版本和回访。支持退回研发、多轮回访、验收与重新打开，导出 Excel 清单。
- **内部复用**　经人工脱敏后发布解决方案、测试规则和产品需求。其他项目可引用固定版本并将规则直接带入测试。

![字段设计与取数场景](docs/mapping.png)

## 开始使用

- **macOS 桌面端**　双击 `desktop/release/RegPilot.app`。此构建适用于 Apple 芯片 Mac，使用本机临时签名。需要 Python 3.10+，本地模型推理另需 Ollama。桌面端自动启动本机沙箱。详见[桌面使用说明](desktop/README.md)。
- **Windows x64 桌面端**　完整解压 `release/RegPilot-Windows-x64-Lite.zip` 或带模型的 `RegPilot-Windows-x64.zip`。打开 `RegPilot.exe`，内置 Python。使用管理员认可的软件包，详见[Windows 试点与校验](docs/windows.md)。
- **服务端沙箱**　解压 `release/RegPilot-Server.zip` 后进入 `RegPilot-Server` 目录，在 macOS 或 Linux 运行以下命令。发布包已有前端和锁定的模型文件，工具本身仅依赖 Python 3.10+ 标准库。浏览器访问 [本机工作台](http://127.0.0.1:8765/)。
- **连接同一个沙箱**　桌面默认使用独立数据目录，和浏览器预览互不共享。桌面端在「工作空间 → 连接中心」添加管理员提供的 HTTPS 根地址，另开团队窗口并用个人凭证登录。可选择每次启动先选工作台。也支持[固定服务地址启动](desktop/README.md)。

```sh
python3 -m server.app --host 127.0.0.1 --port 8765
```

在「服务端沙箱 → 备份与恢复」核查资产和证据。Mac 本机模式可创建加密备份、恢复到独立副本并选择下次启动的工作区。服务器管理员可使用[受控备份命令](docs/vault.md)，加密文件操作另需 Node.js 22.13+。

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

### 材料和接口

[样例与字段定义](server/samples/README.md)提供合成的 G01 初始化、历史报送、EAST、数据字典和 IT-Mapping。普通任务的文本材料支持 UTF-8 CSV、TXT 和 Markdown，单件最大 600 KB。Word 和 Excel 每份最大 2 MiB，选择文件时由所连接沙箱在内存中解析。Word 提取正文与表格，Excel 读取首个可见工作表。使用纯值，日期、机构编号和其他带前导零的键请存为文本。拒绝公式、宏、外部链接和加密文档。发文入口另支持 32 MiB 以内的 PDF，扫描识别仅限本地打包的 Mac 客户端。未支持旧版 Office 格式。ETL 开发的独立工作簿入口支持 16 MiB 以内的一份 XLSX 或一批 CSV，限制与转换口径见实施手册。

发文最多 50,000 字，分析字段最多 200,000 字。普通分析单表最多 1,500 行、512 列。四列 CSV 快速造数支持 24 个字段，工作簿按场景最多投影 512 个字段。造数 1 至 500 行。报表比对默认取 `balance`，可配置两侧金额字段、单位及容差。跨制度检查按预先对齐的代码和统计口径汇总。明细关联键必须唯一。

| 请求 | 用途 |
| --- | --- |
| GET /api/health、GET /api/state?project=huadong | 探测服务，读取项目、任务、模型状态和输入模板 |
| POST /api/schedule | 实施计划、实际活动、跨项目概览与计划簿导出 |
| POST /api/dossiers、POST /api/interviews | 项目交接、范围预检、回执登记、Excel 访谈及字典回填 |
| POST /api/session、POST /api/team、POST /api/worklist | 团队登录、成员授权、操作记录与项目待办 |
| POST /api/knowledge、POST /api/collaboration | 版本引用、共享复核、研发排期、回访与导出 |
| POST /api/projects、POST /api/convert | 新建项目，将 Office 材料转为文本 |
| POST /api/requirements | 要求分派、取数与证据、验收、复核留痕、沿用方案、Excel 导出 |
| POST /api/intake | 在当前项目按版本解析工作簿、字典、材料和任务输入快照 |
| POST /api/customer | 系统字典预检归档、版本对比、影响分析、问题、工作簿引用与内部导出 |
| POST /api/extract | 归档版本检查、联调与复测、证据、整改清单和离线工程 |
| POST /api/batches/upload、POST /api/batches、POST /api/batches/export | 项目材料、批次执行与查询、复测、复核及分级交付包 |
| POST /api/plan、POST /api/run | 提议执行计划，提交已检查的智能体和参数 |
| GET /api/tasks?project=huadong、GET /api/task?project=huadong&id=任务ID | 读取项目任务列表、单项输入和输出证据 |
| POST /api/releases | 发布台账、离线演练、证据选取、退回、撤回、现场核实与导出 |
| POST /api/library | 受控知识包、内容核对、离线接收、共享复核衔接与交换记录 |
| POST /api/cross | 多表勾稽、计划导入、分组核算、来源贡献和复测 |
| POST /api/quality | 单表规则建议、预检执行、逐笔核验、复测和内部底稿 |
| POST /api/review、POST /api/confirm | 记录业务复核，或单独提交 SSH 发布确认 |
| GET /api/preview?project=huadong | 核验并预览活动的本地演示版本 |

### 运行边界

- 每个数据目录仅运行一个服务实例。本机独立模式或使用单一共享令牌时，同一实例的全部项目均可访问。通过[团队初始化](docs/team.md)可启用个人身份与项目角色，复核知识和确认 SSH 发布要求另一位授权成员操作。尚无企业单点登录、防篡改审计、自动清理或数据库加密。
- 桌面嵌入模式使用临时令牌。本地浏览器模式默认仅监听回环地址，未配置令牌时本机进程可调用 API。团队服务使用受信 HTTPS 网关，静态页面与 API 同源。Python 开发服务不直接暴露到公网。真实 SSH 发布仅限已核准的独立服务实例和受信操作人。
- 服务端在 `.data/sandbox/` 保存 SQLite 任务、原始输入快照、成果和部署版本。可通过 `RESOFT_DATA_DIR` 覆盖。桌面默认使用 `~/Library/Application Support/RegPilot/sandbox/`。所有演练请使用合成或已获准的脱敏数据。
- 本版采用受限工具、内存数据库、项目目录和嵌入页面隔离。服务端没有操作系统级多租户容器隔离。生产试点前需结合实际数据库方言、审批、权限、数据留存及密钥管理要求完成接入和验收。
- SSH 适配对象为 Linux 上由用户级 systemd 管理的 JAR。已完成本地替身和接收端测试，未连接真实服务器。远程任务预检与发布分开，人工确认会重新核对授权、制品和配置摘要。

## 从源码开发

项目根目录构建需要 Node.js 22.13+、npm、Python 3.10+ 和启用 JSON 函数的 SQLite。安装 Ollama 后可使用现有已安装的本地模型，通过 `RESOFT_MODEL` 和 `RESOFT_OLLAMA_PORT` 指定本地运行实例。也可执行 `npm run model:install` 下载并校验独立的锁定模型。装有锁定模型时，两种打包命令都会附带模型和许可。

```sh
npm ci
npm run build
npm run server
```

前端热更新可额外运行 `npm run web`，代理到本地 8765 端口。以下命令分别用于常规测试、真实桌面验证和打包。

```sh
npm test
npm run test:diagnosis
npm run test:issues
npm run test:issue-volume
npm run test:release
npm run test:quality
npm run test:govern
npm run test:govern-volume
npm run test:returns
npm run test:quality-volume
npm run test:trace
npm run test:intake
npm run test:customer
npm run test:dictionary-volume
npm run test:schedule
npm run test:rerun
npm run test:assistant
npm run test:pdf
npm run test:changes
npm run test:collection
npm run test:postgres
# 另需 PostgreSQL 16+ 命令行，使用临时 Unix 本地实例
npm run test:receipts
npm run test:vault
npm run test:dossier
npm run test:interview
npm run test:standards
npm run test:acceptance
npm run test:meeting
npm run test:rulebook
npm run test:delta
npm run test:ledger
npm run test:source
npm run test:source-volume
npm run test:standards-volume
npm run test:extract
npm run test:batch
npm run test:team
npm run test:volume
npm run desktop:smoke
npm run desktop:restart
npm run desktop:pack
npm run test:ocr
npm run server:pack
python3 scripts/check-server-package.py
```

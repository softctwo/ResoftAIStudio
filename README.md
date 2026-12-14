# RegPilot · 监管报送实施工作台

**RegPilot 0.108.0** 帮助已有监管报送产品的团队完成现场实施。把业务原话落实到 IT-Mapping，把发文落实到可测试的规则，再用同一批业务键追查新旧报送差异。已有产品继续负责正式报送。

[快速启动](#第一次使用) · [交付价值](#交付价值) · [系统架构](#系统架构) · [核心功能实拍](#核心功能实拍) · [五册产品资料](manuals/README.md) · [验收表](manuals/01-acceptance.xlsx) · [许可](#版权与许可)

## 0.108.0 版本说明

- **同一字段由多个系统共同提供。** 在「ETL 开发 → 组合取数」以应报清单为主表，按键补充属性。各路一对多明细先各自汇总，再按目标主键关联。字段可以取单值、求和或按笔计数，按约定加减并换算单位。原有八页工作簿可继续使用。
- **复测只换有变化的文件。** 批量选择材料，核实各路文件、页签和列名。两个同名表都有可能时由实施人员选择。换源复测时可一次核验保留的绑定。客户字典影响分析覆盖组合金额、筛选条件、关联键和流水唯一键。
- **从差额查到哪一笔借据。** 进入「源表联调 → 投影明细 → 查看组成」，或从送测差异追溯取数行。复算每路贡献，查看原值、折算额、访谈依据与原件行号，可导出复算范围、来源小计和逐笔贡献三页 Excel。
- **实际边界。** 组合取数支持沙箱和离线 Python / SQLite 工程。PostgreSQL 工程、单列造数试算、两版同源回放和验收模板共享暂不接受组合场景。可用相同原件分别联调两个版本，再用交付批次核对。单路映射和分场合并仍有各自的流程。
- 产品配套手册固定在 [0.107.0](manuals/README.md)。本次变更、可复算练习和实拍图收录在本页。

<details>
<summary>上版交付内容</summary>

## 0.107.0 版本说明

- **从目标接口反推多场景 Mapping。** 选定一张已保存的集市表或报送接口表，由业务分析智能体检索本项目各系统的最新字典，列出出数主表、可关联属性和需要先汇总的明细。可用本机模型复核候选，人工决定范围、键和字段取法。
- **把专家意见写回工作簿。** 先审场景边界和时点，再逐列采纳、退回或转补访。主键、冲突和复杂汇总等高风险项单独核实。预览本次写入与保留内容，再生成新版。评审簿和正式工作簿用途分开。
- **复用验收过的取数逻辑。** 来源项目提交验收依据和授权，另行复核后，只共享经筛选的取法。接收方按上游产品、版本和业务场景检索，核对主键和字段定义。历史记录有分歧时并列展示，不能代替本项目签认。
- **联动测试与归因。** 多场景矩阵按目标字段对照各路取法。差异调查可以在同一份源快照试换金额列，检查选中和未选中记录是否受影响。试算保留原基线。
- **首次成套交付产品资料。** [0.107.0 配套手册](manuals/README.md)包含需求、设计、白皮书、用户手册、安装部署手册及 32 项 Excel 验收记录。配套手册保留本次版本，后续版本变化记录在本页。

</details>

## 交付价值

一笔贷款余额比历史报送多了 **125 元**。在工作台里，可以从差异行追到当时的工作簿、源总账和访谈，再用同一份数据改取本金列试算。示例中的余额从 8,126.36 元变为 8,001.36 元，同场另外五笔未变。实施人员带着这份可复算的证据找代理业务岗确认本金是否含息，确认后只改代理分支，再跑整组回归。

| 现场工作 | 具体减少的重复劳动 | 可交接、可复查的结果 |
| --- | --- | --- |
| 需求访谈与取数 | 从目标字段和已登记字典生成问题、候选与反例，按业务岗发放 Excel，回收后只追问有分歧或缺证据的项 | 原话段号、答复人、字典版本、场景和字段评审记录 |
| ETL 开发与测试 | 同一份源表一次绑定，多场景分别加工，合并前检查重号、漏取和同一源行多取 | 版本化工作簿、SQL、联调记录、原行和复测变化 |
| 规则与数据治理 | 条款拆解后核对适用范围、例外和跨期要求，按规则聚合问题并分派复核 | 原文位置、规则版本、命中和跳过数量、整改与回归记录 |
| 报表与报文核对 | 用报表编码和复合业务键对齐两侧，把金额差异拆到逐笔贡献，另外找出两边一致却同时违规的记录 | 原格、XML 节点、定长区间、独立底稿与归因证据 |
| 交付、研发与复用 | 从已有任务和问题生成周报与文档，分开内部底稿与客户摘要，提炼获批案例和回归用例 | 交接范围、签收记录、产品需求、修复版本与跨项目复核 |

**可重复演练。** 用[业务分析包](docs/RegPilot-Analysis-Practice.zip)从 1 张目标表和 5 份源字典建立 3 场 27 项候选。另建项目用[贷款联调包](docs/RegPilot-Loan-Practice.zip)核实历史少报、当前加工偏差、调前调后不一致和手工台账缺失。两包均为合成材料，操作与预期见[用户手册](manuals/04-user-guide.md)。

评估效率时，在相同接口、样本和人员条件下，对照首轮取数错误数、字段返工工时、差异从发现到有证据定因的时间、复测遗漏和文档编制工时。模型命中率和演练耗时不能替代客户项目的实际交付数据。

## 系统架构

桌面办公智能体和浏览器共用一套交付界面。桌面可管理自己的本地服务，也可通过 HTTPS 进入团队沙箱。具体的数据处理、证据核验和任务执行均在所选服务内完成。专业知识库有独立入口和窗口，主流程不依赖建库。

```mermaid
flowchart TB
  subgraph client["客户端"]
    A["桌面智能体 · Electron"] --- B["工作台 · React"]
    W["浏览器"] --- B
    K["独立知识库 · references.html"]
  end
  subgraph sandbox["服务端沙箱 · Python"]
    H["同源 API · 身份与项目权限"]
    Plan["任务计划与人工确认"]
    Map["访谈 · 元数据 · 专家评审"]
    Test["ETL · 规则 · 比对 · 归因"]
    Delivery["资产 · 文档 · 交接部署"]
    Lookup["字典 · 制度 · 产品手册"]
    Evidence[("SQLite 与工作区文件")]
    L["可选本机模型 · Ollama"]
    H --> Plan --> Map --> Test --> Delivery
    H --> Lookup
    Plan -.-> L
    Map -.-> L
    Lookup -.-> L
    Map --> Evidence
    Test --> Evidence
    Delivery --> Evidence
    Lookup --> Evidence
  end
  B --> H
  K --> H
  U["获授权的客户字典、快照与历史报送"] --> H
  Delivery -->|"登记、预检与确认后"| R["受控 SSH 接收端"]
  classDef default fill:#ffffff,color:#162e50,stroke:#7393bb
  classDef core fill:#225abe,color:#ffffff,stroke:#225abe
  classDef aux fill:#ebf9f8,color:#12564e,stroke:#56a59d
  class H,Map,Test core
  class K,Lookup,L aux
  style client fill:#f1f6ff,stroke:#a4b9db,color:#163d77
  style sandbox fill:#f6f9fd,stroke:#a4b9db,color:#163d77
  linkStyle default stroke:#667e98
```

**模型提出候选，工具执行，专家决定。** 计算使用受限的映射表达、十进制金额和留有版本的输入。模型不直接执行任意 SQL 或远程命令。业务分析可以标出一对多明细。专家核实关联键、粒度、单位与防重规则后，在组合取数中登记。服务端按场景编译，按来源独立过滤和汇总，以完整业务键关联，保留指向原行的证据。书面备注不会直接执行。更多细节见[设计说明书](manuals/02-design.md)和[运行边界](#运行边界)。

## 核心功能实拍

下图取自隔离环境中的合成项目，点击可查看原图。各图按业务环节选取，来自不同练习。

### 业务分析与多场景取数

从监管接口出发，分别核实信贷、小微贷和网贷的出数范围，避免把同名 LOAN 表当成一份数据。

![业务分析识别三张出数主表、计息明细及客户维表](docs/readme/proposal-scan.png)

逐行核对同一目标字段的来源和加工方式。点击格子可以返回相应工作簿位置。

![多场景矩阵展示不同的本金列、同一客户维表和未确认项](docs/readme/mapping-matrix.png)

<details>
<summary>查看访谈依据、专家评审与验收项目复用</summary>

![访谈回看同一字段的多轮业务答复](docs/readme/meeting-review.png)

![评审专家根据访谈及反例选择网贷本金并说明单位](docs/readme/expert-column.png)

![合成 COMSTAR 资金业务按产品版本和场景核对历史取法](docs/readme/prior-match.png)

</details>

### 组合取数与逐笔复算

[下载三路取数练习包](docs/RegPilot-Composition-Practice.zip) · 合成业务，包含 Excel、五份正常原件和一份跨系统重号反例。

1. 在独立空白项目导入 `01` 工作簿，选择「组合取数」，数据日填 `2026-11-30`。核对目标主键和各路条件，保存版本。用「取数来源」登记各系统和关联键，用「字段组成」写清计算与访谈依据。
2. 打开「源表联调 → 绑定源表 → 批量识别源表」，选择 `02` 到 `06`，确认文件及绑定后执行。四行结果中，客户 `0001` 人民币本金为 `303.03 + 1,258.97 + 440.00 = 2,002.00` 元，共六笔。该客户的美元另成一行。打开「分路核对」可查到一行未关联的客户属性记录。
3. 在「投影明细」打开第一行的「查看组成」，选择网贷系统。借据 K05 的 `0.025001` 万元折为 `250.01` 元。再用 `07` 替换网贷原件复测，跨系统重号 K01 的两笔记录应同时拦截。

![同一报送表由主表、属性表与三路明细提供，按客户和币种汇总](docs/readme/composition.png)

![从 2002 元查到网贷系统的两笔原始金额、换算和依据](docs/readme/composition-proof.png)

<details>
<summary>查看复合关联键、批量绑定与重复计算防范</summary>

![来源角色、关联键、流水唯一键与缺行处理](docs/readme/composition-keys.png)

![一次核对五份来源与列，手动指定有歧义的网贷文件](docs/readme/composition-intake.png)

同表分行用「多场景矩阵」确定每一场的应报范围。同一行跨系统取值时，属性键须唯一，明细关联键须覆盖目标主键。每场最多 24 路来源，单个组合字段最多 16 项，全场最多 256 项。金额使用十进制定点计算，单位覆盖分、元、千元、万元、亿元，计数单位为笔。币种按键隔离，未提供汇率换算。

明确约定后才可对无匹配的明细组按零处理。缺金额、非数值、精度溢出、重复流水、关联键缺失分别拦截。跨系统重号检查依赖业务认可的同一个防重组和一致的流水键定义。复算底稿每个目标单元格最多导出 12,000 条贡献，超过时可分页核查。不要把一份未到齐的快照当作无业务。

运行 `python3 scripts/bench-composition.py --customers 100000` 可复算 10 万个客户、10 万条属性和 90 万笔明细。脚本逐行检查结果并抽查首、中、末三组原行。本机一次合成数据运行约 11 秒，仅计本地 ETL、结果与证据写入，不含上传或真实数据库读取。实际耗时取决于设备和数据分布。

</details>

### 数据测试与差异归因

将本次和历史逐键对齐，用独立底数、账外净额和调前归档复算。对人工调整只记录已有凭证，仍需核实依据及审批。

![同表多列复算逐项显示本次、历史和独立核查结果](docs/readme/delta-bundle.png)

<details>
<summary>查看跨场景重复、报表原格、报文原件和取数试算</summary>

![两个场景产生相同主键，在合并送测前拦截](docs/readme/extract-merge-blocked.png)

![不同位置和金额单位的报表按编码核对](docs/readme/grid-result.png)

![XML 记录回到原始行列并标明上级合同和机构字段](docs/readme/xml-parent-origin.png)

![同一快照试换本金列并检查其余记录](docs/readme/source-trial.png)

</details>

<details>
<summary>查看监管条款审校与本次、历史两侧的质量问题</summary>

![条款的适用条件、例外及需要人工判断的内容](docs/readme/rule-reading.png)

![两侧报文金额完全一致仍可同时命中规则](docs/readme/quality-twins.png)

</details>

<details>
<summary>查看项目总览、交付组卷、独立知识库与部署演练</summary>

![工作台区分交付待办与个人草稿](docs/readme/desk.png)

![成套文档复核区分内部底稿与客户摘要](docs/readme/folio-review.png)

![独立知识库按项目并列展示字典、发文和产品手册依据](docs/readme/atlas-answer.png)

![离线演练记录模拟恢复失败及现场核实要求](docs/readme/release-drill.png)

</details>

[空白项目上手](docs/intake.md) · [分环节操作与截图](docs/workflows.md) · [团队版](docs/team.md) · [桌面版](desktop/README.md) · [开发与验证](docs/engineering.md)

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
| 元数据与取数 | [客户字典](docs/customer.md) · [只读采集](docs/collection.md) · [标准接口](docs/standards.md) · [多场景矩阵](docs/mapping-matrix.md) · [多系统对源](docs/sources.md) · [联调、组合键与离线工程](docs/etl.md) · [批量联调](docs/etl-groups.md) · [跨场景合并与差异行追溯](docs/etl-merge.md) · [合成贷款演练包](docs/RegPilot-Loan-Practice.zip) |
| 数据工程 | [PostgreSQL 工程](docs/postgres.md) · [结果回执](docs/pg-receipts.md) |
| 映射准确性 | [取数范围反例](docs/meeting-boundary.md) · [造数](docs/trial-seed.md) · [业务样例](docs/meeting-trials.md) · [检出能力](docs/trial-probe.md) · [问题和复测](docs/trial-cases.md) |
| 规则与治理 | [原文与规则](docs/rulebooks.md) · [拆解原文与条款审校](docs/rule-assist.md) · [余额与额度比较](docs/rule-order.md) · [组合条件与例外](docs/compound-rules.md) · [条件复测](docs/conditions.md) · [分组整改](docs/governance.md) |
| 数据测试 | [单表](docs/quality.md) · [退回与重送](docs/scope-returns.md) · [跨表勾稽](docs/cross.md) · [报表表样](docs/report-grid.md) · [报文比对](docs/wire.md) · [批量复测](docs/reruns.md) |
| 归因与产品迭代 | [差异调查](docs/deltas.md) · [反查 Mapping 和访谈](docs/delta-mapping.md) · [同源回放](docs/delta-replay.md) · [逐环节字段核查](docs/delta-fields.md) · [匹配复算底稿](docs/delta-lookup.md) · [同表多列复算](docs/delta-bundle.md) · [取数字段试算](docs/source-trial.md) · [汇总与追查流水](docs/delta-rollup.md) · [逐笔归因与抵消核实](docs/delta-parts.md) · [历史问题](docs/issues.md) · [归因复盘](docs/diagnosis.md) · [从调查提炼经验](docs/investigation-reuse.md) · [回归用例库](docs/investigation-reuse.md#回归用例库) · [产品版本联合验收](docs/acceptance.md) · [离线知识交换](docs/exchange.md) |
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

## 版权与许可

Copyright © 2026 张彦龙 · [GNU Affero General Public License 第 3 版，仅限此版本](LICENSE)（AGPL-3.0-only）。[版权与第三方声明](NOTICE)列出随包组件的许可位置。第三方库、运行时、模型及其他资源保留各自的授权条款。

- [取回对应版本的源码](https://github.com/softctwo/ResoftAIStudio/tags)。工作台和独立知识库内的“源码与许可”指向构建时的版本。定制构建应设置 `RESOFT_SOURCE_URL` 指向该构建实际对应的 HTTPS 源码地址。
- 每次发布都更新本页的版本说明、实际能力和限制，界面变化使用新的合成数据截图。构建后运行 `npm run check:release -- --built`，并发布与版本号对应的 Git 标签。
- 客户字典、监管原件、产品内部手册、历史报送数据、项目工作区及访问凭证不在公开仓库中。

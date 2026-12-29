# RegPilot 现状摸底与迭代规划

作者：张彦龙  
调研对象：`softctwo/ResoftAIStudio`，产品名 RegPilot，版本 **0.132.0**  
调研日期：2026-12-29  
调研性质：只读摸底。未改业务代码，未合并任何变更。  
验证环境：Linux，Node.js 22.24.0，npm 10.9.9，Python 3.12.3，SQLite 3.45.1。本机未安装 PostgreSQL 客户端、dbx CLI、Ollama。

本文供接手团队排期使用。完成度判断以源码、手册声明和本次实测为准。合成样例通过，不等于客户现场口径已经验收。

## 1. 产品定位与调研结论

RegPilot 面向已有监管报送产品的实施团队，覆盖中国银行业常见报送项目（1104、EAST、以及现场常说的一表通、统一监管数据集市等）的现场工作：把发文和访谈落实到 IT Mapping，把 Mapping 落实到可联调的取数，再把跑批结果核对到报表、报文和历史差异。正式报送仍由已有产品完成。

当前仓库已经是一套可本地启动的实施工作台，版本迭代密集。访谈、Mapping、SQLite 联调、质量规则、报表与报文比对、差异调查、交付文档和本地部署演练都有界面、服务端实现和自动化测试。现场提效的主要缺口集中在四件事：

1. 默认分支没有推送即跑的持续集成，Windows 校验只能手工触发。
2. 取数执行已覆盖 SQLite 联调、PostgreSQL 16+ 工程，以及可审阅的 SQLite、PostgreSQL、Oracle 和 MySQL 作业。产品调度和客户库原生执行仍需现场验证。
3. 一表通 2.0 与可信区 2.0 已有口径目录和合成样板，见 `docs/regime.md`。内置跨制度样例仍是 1104 与 EAST；报文和指标的正式核对包尚未单独建立。
4. 团队模式仍缺企业单点登录、数据库静态加密和防篡改审计；本机回环模式在未配置令牌时，本机进程可以直接调用 API。

## 2. 技术栈、目录与架构

### 2.1 技术栈

| 层次 | 技术 | 证据 |
| --- | --- | --- |
| 工作台前端 | React 19、TypeScript、Vite 7、lucide-react、pdfjs-dist | `package.json`，`src/main.tsx`，`src/start.ts`，`vite.config.js` |
| 独立知识库页 | 同源静态页 | `references.html`，`src/references/` |
| 服务端沙箱 | Python 3.10+ 标准库 HTTP 服务，无第三方 Python 依赖清单 | `server/app.py`，仓库中无 `requirements.txt` / `pyproject.toml` |
| 项目存储 | SQLite 与工作区文件，默认 `.data/sandbox/`，可用 `RESOFT_DATA_DIR` 覆盖 | `server/app.py`，`server/workbench.py`，`README.md` 运行边界 |
| 桌面端 | Electron 44 | `desktop/main.cjs`，`desktop/README.md` |
| 可选本机模型 | Ollama，默认模型名 `qwen3:0.6b`；本次 `/api/state` 回报模型不可用，原因是无法连接本机 Ollama | `server/runtime.py`，`server/local_model.py` |
| 可选项目库只读接入 | dbx 原生 CLI，或本机 SQLite 只读快照 | `server/dbx_connector.py`，`README.md` 0.126.0 至 0.132.0 |
| 客户侧复算 | PostgreSQL 16+ 工程，执行机使用 `psql` | `server/etl_pgsql.py`，`docs/postgres.md` |
| 浏览器自动化 | Playwright 1.61.0 | `package.json`，`scripts/smoke-*.cjs` |
| 许可 | 原创代码 AGPL-3.0-only | `LICENSE`，`NOTICE`，`package.json` |

前端生产代码约 11.4 万行（`src` 下 `.ts` / `.tsx`），服务端 Python 约 14.8 万行（含测试）。`server/` 下有 153 个 `test_*.py`。`scripts/` 下有 115 个浏览器冒烟脚本、48 个体量基准脚本。`docs/` 下有 94 份 Markdown 操作说明，另有合成练习包。

### 2.2 目录

| 路径 | 作用 |
| --- | --- |
| `src/` | 工作台界面。入口 `src/main.tsx`，Mapping 编辑 `src/Mapping.tsx`，问数 `src/MartDesk.tsx`，访谈 `src/MeetingDesk.tsx` |
| `server/` | HTTP API、任务编排、Mapping 编译、联调、规则、比对、问数、交付与部署 |
| `desktop/` | Electron 主进程、打包、桌面单测与冒烟 |
| `scripts/` | 发布检查、冒烟、基准、Windows 与 PostgreSQL 校验 |
| `docs/` | 按现场工作拆开的操作手册，以及 README 演示截图 `docs/readme/` |
| `manuals/` | 0.107.0 的五册产品资料快照，日常版本不随迭代刷新 |
| `server/samples/` | 合成 G01、EAST、字典和 Mapping 样例 |
| `.github/workflows/check-windows.yml` | 目前唯一的工作流，且仅支持手工触发 |
| `public/` | 静态图标与演示图 |

### 2.3 架构

浏览器和 Electron 共用同一套 React 工作台。数据处理、证据核验和任务执行都在 Python 沙箱内完成。专业知识库使用独立入口 `references.html`，主流程不依赖先建库。

```text
浏览器 / Electron
        │  同源 HTTP
        ▼
server/app.py  身份、项目权限、静态资源
        │
        ├─ planner.py / workbench.py     13 个场景智能体，计划需人工确认后执行
        ├─ mapping_* / etl_* / extract_*  Mapping 编译、SQLite 联调、PostgreSQL 工程
        ├─ brief_* / meeting_* / interview 访谈发放、回收与口径确认
        ├─ quality_* / rule_* / wire_* / grid_*  规则、单表、报文、报表
        ├─ mart_* / dbx_connector.py     中文问数、只读视图、换批复查
        ├─ delta_*                       差异调查、回放、归因
        ├─ folio_* / dossier_* / report.py  交付文档、交接、周报
        └─ deploy.py / vault.py / team.py   本地发布、SSH 预检、备份、团队角色
                │
                ├─ SQLite 与项目文件
                ├─ 可选 Ollama
                └─ 可选 dbx CLI 或 SQLite 只读快照
```

任务注册见 `src/domain.ts` 与 `server/workbench.py`：发文解读、元数据分析、ETL 开发、监管数据测试、报表比对、明细比对、问题归因、合规分析、跨制度校验、交付文档、项目周报、本地部署、SSH 远程部署。调度器使用三个后台线程；执行失败会停止同一批次的后续步骤。模型只在受限工具集合里协助规划，不直接执行任意 SQL 或远程命令。

实施计划的七个阶段定义在 `server/schedule.py`：法规与需求、ETL 开发、数据测试、数据比对、合规校验、项目交付、应用部署。需求访谈、质量规则、差异调查、补录台账在左侧导航中作为专项工作台出现，见 `src/main.tsx`。

## 3. 模块完成度

评级含义：

- **可用**：有界面或稳定入口，主路径有服务端实现，本次或仓库测试覆盖了主路径。
- **半成品**：主路径能演示，但依赖未随仓库提供的外部组件，或手册明确把正式落地留给研发环境。
- **仅骨架**：只有演示、替身或很窄的样例，不能承担现场主路径。
- **缺失**：对照目标流程，仓库中找不到对应实现。

### 3.1 总表

| 模块 | 实施环节 | 完成度 | 关键证据 |
| --- | --- | --- | --- |
| 项目、计划、待办、任务中心 | 项目启动与过程管理 | 可用 | `server/schedule.py`，`server/worklist.py`，`src/main.tsx`，`docs/schedule.md` |
| 发文解读与要求追踪 | 需求访谈与分析 | 可用 | `server/policy_enhanced.py`，`server/requirements.py`，`docs/requirements.md`，`docs/pdf.md`。规则和制度勾稽使用可编辑演练清单，未内置完整有效制度库，见 `README.md` 智能体说明 |
| 需求访谈、会前提纲、分岗发放与回收 | 需求访谈与分析 | 可用 | `server/brief_*.py`，`server/meetings.py`，`src/MeetingDesk.tsx`，`docs/brief-survey.md`，`docs/interviews.md`。本次 `scripts/smoke-interview.cjs`、`scripts/smoke-briefing.cjs` 通过 |
| 客户字典、元数据采集包 | 从源系统到监管口径的准备 | 可用 | `server/collection.py`，`server/collection_sql.py`，`docs/customer.md`，`docs/collection.md`。采集方言含 PostgreSQL 16、Oracle 19c、MySQL 8、SQLite |
| Mapping 工作簿、多场景矩阵、标准接口 | IT Mapping | 可用 | `src/Mapping.tsx`，`server/mapping_engine.py`，`server/mapping_excel.py`，`server/mapping_matrix.py`，`docs/implementation.md`，`docs/mapping-matrix.md`，`docs/standards.md`。本次 `scripts/smoke-mapping-matrix.cjs` 通过 |
| 元数据初判、盲测、场景访谈与专家签认 | IT Mapping | 可用 | `server/agent_*.py`，`server/mapping_agent.py`，`server/scenario_agent.py`，`src/BlindMapping.tsx`。对应 `npm run test:blind`、`test:mapping-agent`、`test:scenarios` |
| SQLite 造数验证与源表联调 | ETL 开发 | 可用 | `server/mapping_engine.py`，`server/etl_runtime.py`，`server/extracts.py`，`docs/etl.md`。本次 `scripts/smoke-extract.cjs` 通过，覆盖归档版本、离线包、问题台账、换源复测 |
| 多场景分组联调与合并追溯 | ETL 开发 | 可用 | `server/extract_groups.py`，`server/extract_merge.py`，`docs/etl-groups.md`，`docs/etl-merge.md` |
| PostgreSQL 取数工程与回执 | ETL 开发、客户环境验证 | 半成品 | `server/etl_pgsql.py`，`server/compose_postgres.py`，`server/etl_pg_package.py`，`docs/postgres.md`，`docs/pg-receipts.md`。浏览器用例 `npm run test:postgres` 通过；原生检查因本机没有 `initdb`、`psql`、`pg_ctl` 失败 |
| 存储过程、Oracle/MySQL 加工作业、产品调度接入 | ETL 开发、部署上线 | 可用 | P1-1 与 P1-2 已提供可审阅作业和存储过程文本，见 `docs/etl-jobs.md`。产品调度仍未接入。Oracle 与 MySQL 原生库执行需在客户环境复核 |
| 单表质量、规则编制、禁填与条件复测 | 数据校验与测试 | 可用 | `server/quality.py`，`server/rule_conditions.py`，`src/RuleDesk.tsx`，`docs/quality.md`，`docs/rulebooks.md`。本次 `scripts/smoke-quality.cjs` 通过 |
| 报表表样、报文比对、跨制度勾稽 | 数据校验与测试 | 可用 | `server/report_grids.py`，`server/wire_engine.py`，`server/wire_xml.py`，`server/wire_fixed.py`，`docs/report-grid.md`，`docs/wire.md`，`docs/cross.md`。本次 `scripts/smoke-wire.cjs` 通过。跨制度智能体文案覆盖 1104 与 EAST，见 `src/domain.ts` |
| 数据库问数、跨层追查、换批复查 | 数据校验与测试 | 半成品 | `server/mart_query.py`，`server/mart.py`，`src/MartDesk.tsx`。本次 `scripts/smoke-mart.cjs` 通过。现场库接入依赖另行安装的 dbx CLI；本机 `which dbx` 无结果。README 写明已用合成数据验证 SQLite、PostgreSQL 17 与 MySQL 8.4，未连接客户生产库 |
| 差异调查、同源回放、补录台账 | 数据校验与测试 | 可用 | `server/delta_replay.py`，`server/delta_mapping.py`，`src/DeltaDesk.tsx`，`src/LedgerDesk.tsx`，`docs/deltas.md`，`docs/ledgers.md` |
| 问题台账、复测、经验库、产品需求与验收 | 交付后的整改与产品迭代 | 可用 | `src/Cases.tsx`，`server/knowledge.py`，`src/ProductDesk.tsx`，`docs/issues.md`，`docs/acceptance.md`。本次 `scripts/smoke-acceptance.cjs` 通过 |
| 交付文档、交接单、回执 | 交付文档与验收 | 可用 | `server/report.py`，`server/folio.py`，`src/FolioEditor.tsx`，`src/DossierDesk.tsx`，`docs/folio.md`，`docs/dossier.md`。本次 `scripts/smoke-folio.cjs`、`scripts/smoke-dossier.cjs` 通过 |
| 本地演示应用发布与回滚 | 部署上线 | 可用 | `server/deploy.py`，`docs/deployment.md`。本次 `scripts/smoke-release.cjs` 通过 |
| SSH 发布到 Linux JAR 服务 | 部署上线 | 半成品 | `server/deploy.py`，`docs/deployment.md`。适配对象是用户级 systemd 管理的单个 JAR。README 写明已完成本地替身和接收端测试，未连接真实服务器；自动恢复只涉及应用制品 |
| 团队身份、角色、备份 | 多人现场与运维 | 半成品 | `server/team.py`，`server/access.py`，`server/vault.py`，`docs/team.md`，`docs/vault.md`。具备个人凭证、项目角色和加密备份命令。README 写明尚无企业单点登录、防篡改审计、自动清理或数据库加密 |
| 专业知识库 | 法规、字典、产品手册查证 | 可用 | `docs/references.md`，`server/atlas.py`，`references.html`。本次 `GET /references.html` 返回 200。离线 PageIndex 需另执行 `npm run index:install`，本次未安装 |
| 一表通、统一监管数据集市专项 | 全流程 | 可用 | P1-4 已补口径目录、标准接口、Mapping/访谈模板、报送时效、资源层规则示例和合成核对路径，见 `docs/regime.md`。跨制度内置样例仍是 1104 与 EAST |
| 本机模型辅助 | 规划、复核建议 | 半成品 | `server/local_model.py`。无模型时工具仍可运行。本次状态接口返回模型不可用 |

### 3.2 和七个计划阶段的对应

| 计划阶段 | 已覆盖的工作台能力 | 仍然薄弱的地方 |
| --- | --- | --- |
| 法规与需求 | 发文解读、PDF 页码、要求分派与验收、字典影响 | 没有完整有效制度库；扫描识别限于打包后的 Mac 客户端 |
| ETL 开发 | 工作簿、访谈回填、SQLite 联调、分组与合并、PostgreSQL 工程导出、目标库作业 | 目标产品调度未实现；Oracle 与 MySQL 原生执行需现场复核 |
| 数据测试 | 单表规则、范围、复测、报文送测 | 正式规则仍需项目组按有效制度签发；大批量依赖容量上限 |
| 数据比对 | 汇总、明细、报表格、报文、历史与初始化 | 问数和跨库联测依赖现场 dbx 与授权视图 |
| 合规校验 | 清单检查、1104 与 EAST 勾稽、跨表计划、一表通报送时效和可信区资源层规则示例 | 资源层规则目前覆盖附件 5 示例，不是全量正式规则库 |
| 项目交付 | 周报、交付文档、成套分册、交接回执、验收表流程 | 五册手册停在 0.107.0，当前产品版本是 0.132.0 |
| 应用部署 | 本地演示应用发布回滚、SSH 预检与确认 | 真实主机未在本仓库验证范围内；数据库变更和作业调度不在适配范围内 |

## 4. 安装、构建、测试与启动实测

长时间命令都加了超时。官方文档给出的源码路径是 `npm ci`、`npm run build`、`npm run server`，见 `README.md`「第一次使用」和 `docs/engineering.md`。

| 步骤 | 命令或动作 | 结果 | 记录 |
| --- | --- | --- | --- |
| 安装依赖 | `npm install` | 成功，退出码 0 | 调研开始时执行。它改写了 `package-lock.json` 中部分可选原生包的 `libc` 字段，共 54 行删除。该差异已还原，未纳入本次提交。后续安装应使用文档中的 `npm ci` |
| 类型检查与前端构建 | `npm run build` | 成功，约 72 秒 | `tsc --noEmit && vite build`，Vite 7.3.8 |
| 发布检查 | `npm run check:release` 与 `--built` | 成功 | 输出：314 个本地引用，91 处页内跳转，99 张功能截图，37 份手册文件校验通过 |
| Python 单元测试 | `python3 -m unittest discover -s server -t .` | 成功 | 1412 项，约 545 秒，结果 OK |
| 桌面单测 | `npm run desktop:test` | 成功 | 20 项通过 |
| 脚本单测 | `node --test scripts/browser-harness.test.cjs scripts/manual-snapshot.test.cjs` | 成功 | 6 项通过 |
| 官方测试入口 | `npm test` | 成功，约 521 秒 | 再次跑完上述三段：1412 项 Python 测试 OK，桌面 20 项通过，脚本 6 项通过 |
| 启动服务 | `python3 -m server.app` | 成功 | 日志出现 `RESOFT_READY 8765`。`GET /api/health` 返回 `{"ok": true}`。首页和 `/references.html` 返回 200。`GET /api/state?project=huadong` 返回演练项目「华东银行监管报送项目」 |
| 桌面冒烟 | `npx electron desktop/smoke.cjs` | 成功 | 首次调用时下载了 Electron 44.10.2 二进制。输出：桌面测试通过，已验证授权、页面隔离、G01 任务规划和 Blob 导出。日志中有 D-Bus 连接失败，属于当前 Linux 环境缺少会话总线，未阻断该冒烟 |
| 浏览器冒烟 | 见下表 | 抽测均通过 | 未把 115 个冒烟脚本全部跑完 |
| PostgreSQL 浏览器场景 | `npm run test:postgres` | 成功 | 该命令会先重新构建，再跑 `scripts/smoke-postgres.cjs` |
| PostgreSQL 原生检查 | `npm run test:postgres-native` | 失败 | `RuntimeError: 请将 PostgreSQL 16+ 的 initdb、psql 和 pg_ctl 放在 PATH 中` |
| 本机模型 | 启动后读取项目状态 | 未完成现场模型验证 | 接口返回 `available: false`，原因是无法连接本机 Ollama。工具主路径不依赖模型 |
| dbx 实库问数 | 查找 `dbx` 可执行文件 | 未完成 | 本机未安装 dbx。问数界面的合成路径已由 `scripts/smoke-mart.cjs` 覆盖 |
| PageIndex 离线解析器 | `npm run index:install` | 未执行 | 属于知识库离线依赖，不是启动工作台的前置条件 |
| Windows / macOS 打包 | `desktop:pack*`、`server:pack` | 未执行 | 当前环境是 Linux，且本次任务是摸底，不产出安装包 |

本次实际跑过并通过的浏览器冒烟：

| 脚本 | 覆盖环节 |
| --- | --- |
| `scripts/smoke-intake.cjs` | 材料导入 |
| `scripts/smoke-interview.cjs` | 访谈 |
| `scripts/smoke-briefing.cjs` | 会前提纲 |
| `scripts/smoke-mapping-matrix.cjs` | 多场景 Mapping |
| `scripts/smoke-extract.cjs` | 源表联调 |
| `scripts/smoke-quality.cjs` | 单表质量测试 |
| `scripts/smoke-wire.cjs` | 报文比对 |
| `scripts/smoke-mart.cjs` | 数据库问数合成路径 |
| `scripts/smoke-folio.cjs` | 成套交付文档 |
| `scripts/smoke-dossier.cjs` | 交接 |
| `scripts/smoke-release.cjs` | 部署演练 |
| `scripts/smoke-acceptance.cjs` | 产品验收 |
| `scripts/smoke-postgres.cjs` | PostgreSQL 工程界面 |

服务在验证结束后仍保持运行，便于继续手工查看。默认地址为 `http://127.0.0.1:8765/`。

## 5. CI、测试、文档、配置与技术债

### 5.1 持续集成

仓库只有 `.github/workflows/check-windows.yml`。触发条件是 `workflow_dispatch`，运行环境是 `windows-2025`，内容包括 `npm ci`、Windows 轻量包构建、`check:release --built`、两组脚本测试、打包应用启动，以及一长串指定的 Python 单测。它不覆盖 Linux 上的 `npm test`，也不会在推送或拉取请求时自动运行。

本次在 Linux 上，`npm run build`、`npm test` 和抽测冒烟可以通过。缺口在于这些结果没有被默认分支的自动检查固定下来。

### 5.2 测试覆盖

覆盖面宽，而且和模块一一对应：`package.json` 里有大量 `test:*` 脚本，服务端 153 个测试模块，前端靠 Playwright 冒烟。`npm test` 本身只包含 Python 发现测试、桌面单测和两个脚本测试，不包含浏览器冒烟，也不包含 PostgreSQL 原生检查、体量基准和桌面打包。

因此「`npm test` 通过」只说明核心单测通过。Mapping 矩阵、问数、交付分册这些界面路径，要另跑对应的 `test:*` 或 `scripts/smoke-*.cjs`。

### 5.3 文档

文档数量充足，而且按现场动作拆开，入口在 `README.md`「按现场工作查手册」。同时存在三处版本错位：

- 根 README 已写到 0.132.0，并保留很长的历史版本说明。
- `manuals/` 明确是 0.107.0 快照，协作约定要求日常不要随版本重写手册。
- 新成员如果只读五册手册，会看不到 0.108.0 之后的问数、换批复查、场景访谈评测等能力。

`docs/engineering.md` 列出了很长的验证命令，但没有一条「接手后最小必跑集合」。本次把最小集合落实为：`npm ci`、`npm run build`、`npm test`、启动服务、再按改动模块补冒烟。

### 5.4 配置与密钥

| 配置 | 用途 | 处理方式 |
| --- | --- | --- |
| `RESOFT_DATA_DIR` | 项目数据目录 | 默认 `.data/sandbox/`，已被 `.gitignore` 排除 |
| `RESOFT_TOKEN` | 非回环监听时的共享令牌，长度不少于 24 | `server/app.py` |
| `RESOFT_DEPLOY_CONFIG` | SSH 目标与制品登记文件 | `server/deploy.py` |
| `RESOFT_DBX_CONFIG` | dbx 连接、可执行文件和授权视图 | `server/dbx_connector.py` |
| `RESOFT_MODEL` / `RESOFT_OLLAMA_PORT` / `RESOFT_MODELS_DIR` | 本机模型 | `server/runtime.py`，`server/local_model.py` |
| `RESOFT_LIBRARY_KEY_FILE` | 知识包交换密钥文件 | `server/library_packet.py` |
| 团队凭证 | 初始化时只显示一次，库中保存摘要 | `server/team.py` |

`.gitignore` 排除了 `.env*`、`.data/`、`release/`、`*.rpvault`。本次在仓库中检索私钥头、云厂商访问键样式和常见令牌样式，没有发现提交进去的密钥。公开仓库约定也禁止提交客户原件、真实字典、项目数据库、访问凭证和模型权重。

团队凭证使用随机值，服务端只保存摘要；浏览器会话为 8 小时 HttpOnly Cookie。备份口令要求权限受限的密钥文件。这些做法和现场保管要求一致。

### 5.5 安全与运行边界

这些限制多数已写在 `README.md`「运行边界」，接手后应视为已知约束，并排进加固项：

1. 本机回环且未配置令牌、也未启用团队模式时，本次可以直接读取 `/api/state`。开发便利和本机其他进程可调用 API 是同一件事。
2. 非回环地址必须启用团队访问，或设置足够长的 `RESOFT_TOKEN`，并放在 HTTPS 网关之后。Python 开发服务本身不直接暴露到公网。
3. 每个数据目录只运行一个服务实例。没有操作系统级多租户容器隔离。
4. SQLite 项目库本次只看到 `PRAGMA foreign_keys=ON`，没有数据库静态加密。
5. 没有企业单点登录、防篡改审计和自动清理。
6. SSH 发布只接受管理员登记的目标，确认与预检分开；连接失败不会自动重试。它不处理数据库变更、集群滚动和外部变更管理系统。
7. 服务端会拒绝把工作簿文本直接当成 SQL。Mapping 编译使用受限规则，见 `server/mapping_engine.py`、`server/mapping_rules.py`。无法识别的加工说明退回人工复核。
8. 问数只生成授权范围内的只读 SQL，确认后才取数。数据库凭据留在现场配置中，应用不读取 dbx 自己的连接库，见 `server/dbx_connector.py`。

### 5.6 TODO / FIXME 与其他技术债

在 `*.py`、`*.ts`、`*.tsx`、`*.cjs`、`*.mjs`、`*.js`、`*.md` 中检索 `TODO`、`FIXME`、`XXX`、`HACK`，没有匹配。技术债主要不表现为待办标记，而表现为下面这些已经写进手册的边界：

- 单文件体量大：`src/main.tsx` 1833 行，`src/Mapping.tsx` 1626 行，`server/report.py` 1189 行，`server/mart_query.py` 944 行，`server/mapping_engine.py` 943 行。后续改动容易互相牵制。
- 普通分析仍有行数、列数和文件大小上限，见 `docs/engineering.md` 与 `server/samples/README.md`。大批次问数另有回传行数和容量上限，见 README 0.127.0 边界。
- 旧版 Office 格式不支持。桌面 OCR 限于 Mac 打包客户端。
- `npm install` 会改写锁文件，说明安装入口需要在团队约定里固定为 `npm ci`。
- 当前另有一个未合并的开放拉取请求，分支 `cursor/fix-review-controls-8ecd`，内容是复核人员分离和运行日志。本次规划不评价、不合并该请求。

## 6. 对照实施全流程的缺口

### 6.1 需求访谈与分析

已有能力：发文按原文位置提取线索，要求可分派、可关联 Mapping 字段和证据；访谈可按场景和岗位发放 Excel，回收后核对冲突、补访和草稿。证据见 `docs/requirements.md`、`docs/brief-survey.md`、`docs/interviews.md`。

缺口：

- 自动提取只提供线索，正式口径要业务人员确认。
- 制度库是演练清单，不能代替银行现行有效制度。
- 系统不自动发送访谈邮件或即时消息，传递渠道留在项目组手里。

### 6.2 从源系统到监管口径的 IT Mapping

已有能力：标准工作簿、客户字典版本、采集包、多场景矩阵、元数据初判、专家签认、跨项目复用。采集 SQL 覆盖 Oracle、MySQL、PostgreSQL、SQLite。证据见 `docs/implementation.md`、`docs/collection.md`、`docs/mapping-matrix.md`。

缺口：

- 采集只生成目录查询，由客户管理员在受控环境执行，工作台不直接连客户库做字典抽取。
- 初判不能确认客群筛选、手工调整和制度例外，手册要求专家核实关联键、粒度、单位和防重。
- 目标接口以项目导入的标准和工作簿为准。一表通 2.0 资源层表结构可从监管口径页导出标准接口，现场仍须按有效制度复核。

### 6.3 ETL 和存储过程生成

已有能力：受限规则可编译为 SQLite 投影和联调；就绪场景可导出 PostgreSQL 16+ 工程，并在客户侧用回执核对。支持的加工包括直取、去空格、大小写、日期、分转元、常量、字典、等值左连接下的优先取值和置空。证据见 `docs/implementation.md`「执行范围」、`docs/etl.md`、`docs/postgres.md`。

缺口：

- 受限 Mapping 规则可以导出审阅用存储过程和目标库作业，见 `docs/etl-jobs.md`。
- 本机可执行 SQLite 作业并与联调结果按业务键核对。Oracle、MySQL 作业已生成并做语法结构检查，原生库执行需客户环境。
- 复杂关联、书面过滤、多场景自动合并和目标产品调度，手册要求到研发环境继续实现和验证。
- 造数验证会跳过书面过滤条件；源表联调才要求完整场景。

### 6.4 数据校验与测试

已有能力：单表规则、条件必填、禁填、跨表、报表格、定长与 XML 报文、1104 与 EAST 勾稽、复测、问数、差异回放。证据见 `docs/quality.md`、`docs/wire.md`、`docs/cross.md`、`docs/deltas.md`。

缺口：

- 内置检查和合成练习不能替代各制度的有效规则。
- 问数、跨库追查和换批复查要现场安装 dbx，并登记只读视图。
- 本环境没有 PostgreSQL 服务端工具，因此没有复跑原生库内执行。
- 一表通已提供报送时效、资源层规则示例和历史差异核对。报文和指标若与 1104、EAST 表样不同，仍没有单独的正式核对包。

### 6.5 部署上线

已有能力：本地演示应用的发布、预览和回滚；SSH 预检、另一人确认、健康回执和失败回退记录。证据见 `docs/deployment.md`。

缺口：

- 真实服务器不在已验证范围内。
- 适配面是 Linux 上的单个 JAR 与用户级 systemd。报送产品常见的作业调度、存储过程发布和数据库变更留在该适配面之外。
- Windows 本机只支持沙箱演示应用的发布与回滚，见 `docs/windows.md`。

### 6.6 交付文档与验收

已有能力：周报、交付文档、成套分册、客户摘要与内部底稿分离、交接回执、产品需求回访和验收方式。证据见 `docs/folio.md`、`docs/dossier.md`、`docs/acceptance.md`。

缺口：

- 客户摘要仍需逐页人工保密复核，系统只提示部分敏感特征。
- 手册快照落后于当前版本，现场培训材料要同时打开 README 的版本说明。
- 计划完成数来自人工登记。有任务记录只说明环节里已有材料，阶段验收仍以实施计划为准，见 `README.md`「先核对三个关键结果」。

## 7. 迭代 backlog

规模只表示改动面：S 为局部文档、脚本或单一模块；M 为前后端同一条业务路径；L 为新方言、新制品形态或安全模型。不按日历时间估算。

### 7.1 P0：让项目能稳定跑起来、被持续验证

| 编号 | 目标 | 验收标准 | 规模 | 涉及文件或模块 | 状态 |
| --- | --- | --- | --- | --- | --- |
| P0-1 | 为默认分支和拉取请求增加 Linux 持续集成 | 推送或打开拉取请求后自动执行 `npm ci`、`npm run build`、`npm test`、`npm run check:release -- --built`；失败时检查为红。Windows 手工工作流保留 | M | 新建 `.github/workflows/` 下的 Linux 工作流；保留 `.github/workflows/check-windows.yml` | 已完成：`.github/workflows/check-linux.yml` |
| P0-2 | 固定接手后的最小运行与验证说明 | 文档写明 Node、Python、SQLite 版本，安装命令使用 `npm ci`，启动后用 `/api/health` 和演练项目核对；并列出本次已证实可在无 Ollama、无 dbx、无 PostgreSQL 时运行的范围 | S | `docs/engineering.md`，必要时在根 `README.md` 的「第一次使用」增加指向。不改 `manuals/` | 已完成：`docs/engineering.md`「接手后最小必跑集合」，README 已加指向 |
| P0-3 | 把 PostgreSQL 原生检查变成可重复的环境步骤 | 在具备 PostgreSQL 16+ 的环境执行 `npm run test:postgres-native` 退出码为 0；缺少 `initdb`、`psql`、`pg_ctl` 时，失败信息保持现在的明确提示，并在工程手册中写明这是环境前置条件 | S | `scripts/check-postgres.py`，`docs/postgres.md`，`docs/engineering.md`，CI 可选作业 | 已完成：`scripts/setup-postgres-native.sh`，CI 独立作业安装 PostgreSQL 16 |
| P0-4 | 给界面主路径补一条默认可跑的冒烟集合 | 至少自动执行本次已通过的导入、访谈、Mapping 矩阵、源表联调、质量、报文、问数合成路径、交付、部署冒烟；任一失败则该检查失败 | M | `package.json`，`scripts/smoke-intake.cjs`，`scripts/smoke-interview.cjs`，`scripts/smoke-mapping-matrix.cjs`，`scripts/smoke-extract.cjs`，`scripts/smoke-quality.cjs`，`scripts/smoke-wire.cjs`，`scripts/smoke-mart.cjs`，`scripts/smoke-folio.cjs`，`scripts/smoke-release.cjs` | 已完成：`npm run test:smoke`，并纳入摸底时已通过的会前提纲、交接、验收和 PostgreSQL 工程界面 |
| P0-5 | 明确本机模式的访问前提 | 文档和启动日志说明：回环地址且未配置团队或令牌时，本机进程可以调用 API；团队试点必须先按 `docs/team.md` 初始化。若后续改默认行为，需保持现有单机演练仍能按文档启动 | S | `server/app.py`，`README.md` 运行边界，`docs/team.md`，`docs/engineering.md` | 已完成：启动日志与 README、团队手册、工程手册已写明，默认访问行为未改 |

P0 聚焦安装、构建、测试和打开演练项目。Mapping 算法和新增报送制度放在后续优先级。

### 7.2 P1：对现场交付提效最大的能力

| 编号 | 目标 | 验收标准 | 规模 | 涉及文件或模块 |
| --- | --- | --- | --- | --- |
| P1-1 | 在现有受限 Mapping 计划上增加可审阅的存储过程或目标库作业导出 | **已完成。** 已归档且联调就绪的场景可预览并下载与工作簿版本绑定的作业和存储过程文本；注释标明 Mapping 行号和口径来源；无法编译的规则继续阻断并回到行号。SQLite 合成样例可执行并与联调结果按业务键核对。团队模式下未复核版本可以预览，不能下载 | L | `server/etl_jobs.py`，`server/etl_dialect.py`，`src/JobDesk.tsx`，`docs/etl-jobs.md`，`server/test_etl_jobs.py` |
| P1-2 | 把 Oracle、MySQL 从字典采集延伸到取数工程 | **已完成。** 同一份已确认 Mapping 可导出 Oracle 19c 和 MySQL 8 的只读核对作业；标识符、日期、空值和金额转换有单测；不支持的规则明确列出，不生成任意 SQL。原生库执行需在客户环境复核 | L | `server/etl_dialect.py`，`server/etl_jobs.py`，`docs/etl-jobs.md` |
| P1-3 | 把 dbx 问数从“可选且需另装”做成现场可验收的接入包 | **已完成。** 已提供安装检查、只读配置样例、连通性自检和验收记录；没有 dbx 时明确提示并退回合成演练库或只读 SQLite 快照，仍可完成找表、汇总和单笔追查。安装 dbx 后，同一问句仍先返回预览 SQL，确认后取数。口令不进入样例、界面或验收记录 | M | `server/dbx_onsite.py`，`docs/dbx-onsite.md`，`server/dbx_connector.py`，`src/MartDesk.tsx`，`README.md` 接入说明 |
| P1-4 | 为一表通、统一监管数据集市建立可导入的接口与核对样板 | **已完成。** 已提供一表通 2.0 与可信区 2.0 口径目录、可导入标准接口、Mapping/访谈模板、报送频度与时效核对、资源层规则示例、合成样例，以及“源表联调 → 测试 → 差异回查”路径。界面标明内置跨制度样例仍是 1104 与 EAST。未纳入客户原件、真实字典和全量正式规则库 | L | `docs/regime.md`，`server/regime*.py`，`server/regime_data/`，`src/RegimeDesk.tsx`，`server/test_regime.py` |
| P1-5 | 让部署能力覆盖报送产品的上线物，范围从演示 JAR 扩展到取数工程或作业包 | **已完成。** 已在现有预检、确认、回执模型上增加取数工程或作业包的版本登记、摘要核对和回退记录。工作台不保存客户库口令，预检不连接客户库。真实主机验证仍作为单独的受控试点 | L | `server/package_release.py`，`server/releases.py`，`docs/deployment.md`，`src/ReleaseDesk.tsx`，`src/PackageRelease.tsx` |
| P1-6 | 把访谈结论稳定送进可联调 Mapping，减少来回誊写 | **已完成。** 已确认访谈批次可生成工作簿修订草稿；未确认项保持待办；保存后直接进入源表联调预检。合成访谈样例已回归 | M | `server/interview_draft.py`，`server/interviews.py`，`src/InterviewDesk.tsx`，`src/Mapping.tsx`，`docs/interviews.md`，`server/test_interview_draft.py` |
| P1-7 | 团队现场的最低安全基线 | **已完成。** 已提供 HTTPS 网关、凭证轮换和备份恢复的可执行验收步骤，以及只读核对命令。数据库静态加密、审计日志防篡改和企业身份源已评估并单独立项，本次不改存储和登录模型 | M | `docs/team-hardening.md`，`server/team_hardening.py`，`server/test_team_hardening.py`，`docs/team.md`，`docs/vault.md` |

### 7.3 P2：锦上添花

| 编号 | 目标 | 验收标准 | 规模 | 涉及文件或模块 |
| --- | --- | --- | --- | --- |
| P2-1 | 拆分过大的入口文件，降低并行开发冲突 | **已完成。** 完成标准：`src/main.tsx` 与 `src/Mapping.tsx` 各不超过 1500 行，`server/report.py` 不超过 500 行，`server/mart_query.py` 不超过 700 行；原导入路径保持可用；现有 `npm test` 与 P0-4 冒烟仍通过。`server/mapping_engine.py` 是 Mapping 业务引擎，不计入入口行数上限。已拆出 `server/report.py`，并把 `src/Mapping.tsx` 的工作簿类型、导入编码和字段汇总移到 `src/mappingBook.ts`。`src/main.tsx` 的左侧导航页面顺序和图标移到 `src/nav.ts`。Mapping 字段配置面板移到 `src/MappingInspect.tsx`。工作台首页移到 `src/HomeDesk.tsx`，附件分流规则移到 `src/homeAttach.ts`。Mapping 字段设计列表面板移到 `src/MappingDesign.tsx`，筛选规则移到 `src/mappingDesignFilter.ts`。Mapping 保存、验证与新增对话框移到 `src/MappingDialogs.tsx`，启用规则移到 `src/mappingDialogRules.ts`。`src/main.tsx` 的主区页面挂载移到 `src/WorkPages.tsx`。问数共用词汇、角色绑定和筛选条件移到 `server/mart_query_base.py`，只读取数、汇总和结果格式化移到 `server/mart_query_run.py`。原 `Mapping` 的 `Book` 与 `encodeFile` 导出、侧栏入口顺序、首页提问与附件去向、字段设计列表与筛选、保存与验证对话框、主区页面切换与保活挂载、问数解析与取数结果保持不变。当前入口规模：`src/main.tsx` 1296 行，`src/Mapping.tsx` 1080 行，`server/report.py` 341 行，`server/mart_query.py` 541 行 | L | `src/main.tsx`，`src/WorkPages.tsx`，`src/HomeDesk.tsx`，`src/homeAttach.ts`，`src/nav.ts`，`src/Mapping.tsx`，`src/MappingDesign.tsx`，`src/mappingDesignFilter.ts`，`src/MappingDialogs.tsx`，`src/mappingDialogRules.ts`，`src/MappingInspect.tsx`，`src/mappingBook.ts`，`server/report.py`，`server/report_docx.py`，`server/report_blocks.py`，`server/mart_query.py`，`server/mart_query_base.py`，`server/mart_query_run.py`，`server/test_mart_query_split.py`，`server/test_p2_entry_size.py` |
| P2-2 | 在负责人明确要求时，再更新五册手册快照 | 仅在明确授权后更新 `manuals/`，并同步 `scripts/manual-snapshot.json` 与发布检查。未授权前，版本差异继续写在根 README | M | `manuals/`，`scripts/manual-snapshot.json`，`scripts/check-release.mjs` |
| P2-3 | 改善无模型、无 OCR 环境下的说明 | **已完成。** 启动后若模型不可用，界面保持现有可运行状态。首页显示内置调度，系统设置和「模型与语音」写明原因与恢复步骤。无 OCR 时 PDF 核对页提示改用文字层或人工录入。工程文档写明哪些建议会退回内置规则 | S | `server/local_model.py`，`server/model_hub.py`，`src/ModelDesk.tsx`，`docs/models.md`，`docs/engineering.md`，`desktop/README.md` |
| P2-4 | 把体量基准从人工命令收成可选夜间作业 | **已完成。** 已选定字典、质量和报文三条合成基准，夜间作业记录规模、耗时和失败阈值。百万行基准仍留在人工命令，不进入每次拉取请求 | M | `scripts/nightly-volume.py`，`scripts/bench-quality.py`，`scripts/bench-dictionary.py`，`scripts/bench-wire.py`，`.github/workflows/nightly-volume.yml`，`docs/nightly-volume.md` |
| P2-5 | 统一安装入口，避免锁文件被本地 npm 改写 | **已完成。** 文档和 CI 只使用 `npm ci`；README 与工程手册写明 `npm install` 可能改写 `package-lock.json`。回归测试核对工作流和安装说明 | S | `README.md`，`docs/engineering.md`，`server/test_npm_ci.py`，`.github/workflows/check-linux.yml`，`.github/workflows/check-windows.yml` |
| P2-6 | 为 Windows 与 macOS 打包保留手工验证记录 | **进行中。** 已增加可选工作流，在 Windows 与 macOS arm64 runner 上用现有脚本构建安装包、计算 SHA-256，并做解包启动冒烟。手工验证记录模板见 `docs/desktop-package-verify.md`。真机签名、公证和密钥链实测仍待人工，不把 runner 结果写成员工笔记本验收 | S | `desktop/package-windows.cjs`，`desktop/package-mac.cjs`，`scripts/package-server.py`，`docs/windows.md`，`docs/desktop-package-verify.md`，`.github/workflows/desktop-packages.yml` |

### 7.4 由 P1-7 单独立项的后续项

这些项会改变存储或登录模型，须负责人确认后再做。本次只保留缺口说明。

| 编号 | 目标 | 验收标准 | 规模 | 涉及文件或模块 |
| --- | --- | --- | --- | --- |
| L-1 | 为团队工作区增加数据库静态加密 | 主库和材料在静止时不可直接读出业务内容；备份、恢复和升级路径有单独验收。未确认前保持现有 SQLite 文件格式 | L | `server/workbench.py`，`server/vault.py`，`docs/vault.md` |
| L-2 | 为团队审计增加防篡改核验 | 审计记录可检出事后改写；核验失败时明确阻止把该目录当作可信现场记录 | L | `server/team.py`，`docs/team.md` |
| L-3 | 接入企业身份源 | 团队登录可对接企业身份源，本地凭证仅保留应急通道。未确认前继续使用现有成员凭证 | L | `server/team.py`，`server/access.py`，`docs/team.md` |

### 7.5 模型层

| 编号 | 目标 | 验收标准 | 规模 | 涉及文件或模块 |
| --- | --- | --- | --- | --- |
| P3-1 | 笔记本可离线使用的模型层：内置 CPU 小模型、FunASR、离线 TTS，以及可配置的外部供应商 | **已完成。** 清单加下载/导入实现内置；默认离线；统一供应商模板；密钥进系统密钥链；可按能力选择默认模型并在失败后切换；管理员可禁用全部外部模型。外部套餐端点未用真实密钥实测 | L | `server/model_hub.py`，`server/speech.py`，`server/provider_templates.py`，`src/ModelDesk.tsx`，`docs/models.md` |

## 8. 建议的接手顺序

1. 先做 P0-1、P0-2、P0-4、P0-5，让主干每次变更都重复本次已经跑通的安装、构建、单测、启动和主路径冒烟。
2. 同时准备一台带 PostgreSQL 16+ 的验证机，完成 P0-3，确认客户侧工程能在真实数据库工具链上执行。
3. P1-1 与 P1-2 已提供可审阅作业。P1-5 已能登记取数工程或作业包。P1-6 已能从已确认访谈批次生成修订草稿并进入源表联调预检。P1-7 已交付加固说明和缺口清单。
4. 现场若近期要连项目库查数，优先 P1-3，并单独准备 dbx 与只读视图，不把数据库口令写入仓库。
5. P1-4 已提供一表通与可信区合成接口样板。后续若要扩展，再单独做报文和指标核对。
6. P1-7 已交付加固说明和缺口清单。单点登录、库加密和防篡改审计见 L-1 至 L-3，会改变部署模型，需要负责人确认后再动。

## 9. 本次未纳入的事项

- 未修改业务代码、手册快照和 README。
- 未合并开放中的复核分离拉取请求。
- 未连接客户数据库、真实 SSH 主机或生产报送环境。
- 未下载模型权重，未安装 dbx，未执行 Windows 或 macOS 打包。
- 未跑完全部 115 个浏览器冒烟和全部体量基准。未跑部分不影响本文对已执行命令的记录；它们仍应在 P0-4 和后续模块改动中按需补跑。

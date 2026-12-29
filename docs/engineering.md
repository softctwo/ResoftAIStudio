# 开发与验证

[返回工作台说明](../README.md) · [服务端沙箱和桌面端](../README.md#两端分工)

## 材料和接口

[样例与字段定义](../server/samples/README.md)提供合成的 G01 初始化、历史报送、EAST、数据字典和 IT-Mapping。普通任务的文本材料支持 UTF-8 CSV、TXT 和 Markdown，单件最大 600 KB。Word 和 Excel 每份最大 2 MiB，选择文件时由所连接沙箱在内存中解析。Word 提取正文与表格，Excel 读取首个可见工作表。使用纯值，日期、机构编号和其他带前导零的键请存为文本。拒绝公式、宏、外部链接和加密文档。发文入口另支持 32 MiB 以内的 PDF，扫描识别仅限本地打包的 Mac 客户端。未支持旧版 Office 格式。ETL 开发的独立工作簿入口支持 16 MiB 以内的一份 XLSX 或一批 CSV，限制与转换口径见实施手册。

发文最多 50,000 字，分析字段最多 200,000 字。普通分析单表最多 1,500 行，列数默认 2048。四列 CSV 快速造数支持 24 个字段，工作簿按场景投影字段数默认最多 2048。造数 1 至 500 行。报表比对默认取 `balance`，可配置两侧金额字段、单位及容差。跨制度检查按预先对齐的代码和统计口径汇总。明细关联键必须唯一。

| 请求 | 用途 |
| --- | --- |
| GET /api/health、GET /api/state?project=huadong | 探测服务，读取指定项目的任务、模型状态和输入模板。未传项目时只返回可选项目列表，不进入练习项目 |
| POST /api/schedule | 实施计划、实际活动、跨项目概览与计划簿导出 |
| POST /api/dossiers、POST /api/interviews | 项目交接、范围预检、回执登记、Excel 访谈及字典回填 |
| POST /api/session、POST /api/team、POST /api/worklist | 团队登录、成员授权、操作记录与项目待办。工作台用 desk 查本项目待办和最新草稿，支持 q 检索 |
| GET /api/reference-context | 专业知识库独立入口的项目、当前身份和模型可用性。未传项目时只返回可选项目；指定无权访问的项目时拒绝进入 |
| POST /api/references | [独立专业知识库](references.md)原件、核阅与版本、字典浏览、主题 Wiki、Agentic RAG 和导出 |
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
| POST /api/cross | 多表勾稽、计划与勾稽包导入、分组核算、来源贡献和复测 |
| POST /api/wire-spec | 报文规范包导入、按包生成与校验、本机签章加密和文件落地 |
| POST /api/quality | 单表规则建议、预检执行、逐笔核验、复测、机构表范围代码和内部底稿 |
| POST /api/review、POST /api/confirm | 记录业务复核，或单独提交 SSH 发布确认 |
| GET /api/preview?project=huadong | 核验并预览活动的本地演示版本 |

## 接手后最小必跑集合

作者：张彦龙

接手后先固定这一组命令。安装只用 `npm ci`，不要用 `npm install`，后者可能改写 `package-lock.json`。

| 项目 | 已验证版本或要求 |
| --- | --- |
| Node.js | 22.13+。Linux 持续集成使用 22 |
| npm | 随 Node.js 提供 |
| Python | 3.10+。Linux 持续集成使用 3.12 |
| SQLite | 需支持 JSON 函数 |
| 浏览器冒烟 | Playwright Chromium。首次执行 `npx playwright install chromium` |
| PostgreSQL 原生检查 | 另需 PostgreSQL 16+ 的 `initdb`、`psql`、`pg_ctl`。这是环境前置条件，不是启动工作台的前置条件 |

```sh
npm ci
npm run build
npm test
npm run check:release -- --built
npm run server
```

启动后日志出现 `RESOFT_READY` 和端口。另开终端核对：

```sh
curl -sS http://127.0.0.1:8765/api/health
curl -sS "http://127.0.0.1:8765/api/state?project=huadong"
```

`/api/health` 应返回 `{"ok": true}`。演练项目 `huadong` 应能返回合成演练数据。首页和 `/references.html` 应返回 200。

无 Ollama、无 dbx、无 PostgreSQL 时，仍可完成：源码安装、前端构建、`npm test`、启动本机工作台、打开演练项目，以及不依赖外部数据库的界面路径。本机模型不可用时，工具主路径继续可用。问数界面的合成路径不需要 dbx。

无对话模型时，下列建议退回内置规则，工具结果仍保留：任务规划改用内置意图识别；任务复核保留工具输出并提示本地模型暂不可用；诊断、交叉校验、批次、范围、助手排序、来源建议、问数解读和知识库选库按规则或匹配结果排列。首页显示「内置调度 · 13 个智能体」。系统设置和「模型与语音」写明不可用原因与恢复步骤。无 FunASR 或离线合成时，访谈仍可手工录入。浏览器、Linux 和远程模式没有本机 OCR，PDF 只读文字层，空白页需人工录入。完整对照见 [模型、语音与供应商](models.md)。现场接入包可用 `npm run test:dbx-onsite` 复查；没有 dbx 时该命令会确认工具提示退回合成路径，并在只读 SQLite 快照上完成找表、汇总和单笔追查。步骤见 [dbx 现场接入包](dbx-onsite.md)。PostgreSQL 工程界面可用 `npm run test:postgres` 复查；库内原生执行需要先准备 PostgreSQL 16+。

界面主路径的默认可跑集合：

```sh
npx playwright install chromium
npm run test:smoke
```

该集合覆盖材料导入、访谈、会前提纲、多场景 Mapping、源表联调、单表质量、报文比对、问数合成路径、成套交付、同一演练项目的取数到交付文档、交接、部署演练、产品验收和 PostgreSQL 工程界面。任一脚本失败则整组失败。

本机回环地址且未配置团队或 `RESOFT_TOKEN` 时，本机其他进程可以调用 API。启动日志会写明这一点。团队试点必须先按 [团队说明](team.md) 初始化。单机演练仍按上文命令启动。团队现场的 HTTPS 网关、凭证轮换和备份恢复验收见 [团队现场最低安全基线](team-hardening.md)，可用 `python3 -m server.team_hardening --data` 做只读核对。

Linux 持续集成见 `.github/workflows/check-linux.yml`：推送到 `main` 或打开拉取请求后，自动执行安装、构建、全量测试、发布检查、界面冒烟和 PostgreSQL 原生检查。Windows 校验仍只通过手工工作流触发。桌面安装包构建见 `.github/workflows/desktop-packages.yml`，在手工触发、`v*` 标签或改动打包相关文件时运行，不进入每次拉取请求的 Linux 必跑检查。手工验证记录模板见 [桌面安装包手工验证记录](desktop-package-verify.md)。字典、质量和报文的合成体量基准见 [可选夜间体量基准](nightly-volume.md)，只在定时或手工触发时运行，不进入每次拉取请求。

## 从源码开发

项目根目录构建需要 Node.js 22.13+、npm、Python 3.10+ 和启用 JSON 函数的 SQLite。安装 Ollama 后可使用现有已安装的本地模型，通过 `RESOFT_MODEL` 和 `RESOFT_OLLAMA_PORT` 指定本地运行实例。也可执行 `npm run model:install` 下载并校验独立的锁定模型。装有锁定模型时，两种打包命令都会附带模型和许可。内置 4B 及以下 CPU 模型、FunASR 和离线 TTS 使用 `python3 scripts/fetch-models.py --all`，说明见 [模型、语音与供应商](models.md)。

```sh
npm ci
npm run build
npm run server
```

前端热更新可额外运行 `npm run web`，代理到本地 8765 端口。接手后的最小必跑集合见上一节。以下命令分别用于常规测试、真实桌面验证和打包。

```sh
npm test
npm run test:dbx-onsite
npm run test:desk
npm run test:survey
python3 scripts/bench-survey.py --examples --tables 240
npm run test:reply-review
npm run test:targeted
python3 scripts/bench-brief-consistency.py --tables 53 --model
npm run test:brief-returns
npm run test:dispatch
npm run test:continuity
python3 scripts/bench-brief-focus.py --tables 60 --mixed
npm run test:brief-drafts
npm run test:brief-sources
python3 scripts/bench-brief-sources.py --tables 60
npm run test:meeting-bridge
python3 scripts/bench-brief-focus.py --bridge --tables 60
python3 scripts/bench-brief-focus.py --tables 60 --drafts
npm run test:diagnosis
npm run test:issues
python3 -m unittest server.test_issue_export
npm run test:issue-volume
npm run test:release
python3 -m unittest server.test_package_release
npm run test:quality
npm run test:quality-wire
npm run test:quality-twins
npm run test:quality-mirror
npm run test:quality-investigation
npm run test:quality-sample
python3 scripts/bench-quality-twins.py --rows 1000000 --rate 1 --mirror --sample
python3 scripts/bench-delta-quality.py --model --rows 1000000
python3 scripts/bench-quality-twins.py --rows 1000000 --mirror --rate 1
npm run test:quality-direct
python3 scripts/bench-wire-xml.py --parent --direct --rows 1000000
python3 scripts/bench-wire-xml.py --parent --quality --rows 1000000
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
npm run test:smoke
npm run test:postgres
# 另需 PostgreSQL 16+ 命令行，使用临时 Unix 本地实例。缺少工具时先运行 npm run setup:postgres-native
npm run setup:postgres-native
npm run test:postgres-native
npm run test:receipts
npm run test:vault
npm run test:dossier
npm run test:interview
npm run test:standards
npm run test:acceptance
npm run test:meeting
npm run test:reading
npm run test:order
python3 scripts/bench-rule-order.py --rows 1000000
python3 scripts/bench-rule-reading.py --model
npm run test:rulebook
npm run test:delta
npm run test:queue
npm run test:pairs
python3 scripts/bench-delta-queue.py --pairs --rows 1000000
python3 scripts/bench-delta-queue.py --rows 1000000
npm run test:parts
npm run test:source-trial
npm run test:delta-bundle
python3 scripts/bench-lookup.py --bundle --rows 1000000
npm run test:lookup
python3 scripts/bench-lookup.py --rows 1000000
npm run test:rollup
python3 scripts/bench-rollup.py --rows 1000000
npm run test:reuse
npm run test:lab
npm run test:wire
npm run test:xml
npm run test:xml-parents
python3 scripts/bench-wire-xml.py --parent --rows 1000000
python3 scripts/bench-wire-xml.py --rows 1000000
npm run test:fixed
python3 scripts/bench-fixed.py --rows 1000000
npm run test:wire-volume
npm run test:fields
npm run test:lineage
python3 scripts/bench-lineage.py --tables 240 --model
npm run test:replay
python3 scripts/bench-replay.py --rows 20000 --model
python3 scripts/bench-replay.py --rows 1000000
python3 scripts/bench-fields.py --rows 1000000
python3 scripts/bench-wire.py --rows 1000 --columns 512
npm run test:dialogue
npm run test:seed
python3 scripts/bench-seed.py --fields 512 --model
npm run test:probe
python3 scripts/check-trial-probe.py --output release/RegPilot-Trial-Probe.zip
python3 scripts/bench-trials.py --fields 512 --probe-all
npm run test:supplement
python3 scripts/bench-trials.py --fields 512 --supplement
python3 scripts/check-dialogue.py
python3 scripts/bench-dialogue.py  # 可选 --model 核对本机建议限制
python3 scripts/check-reuse.py  # 已安装本机模型时
npm run test:ledger
npm run test:atlas
python3 scripts/check-atlas.py --fields 20000
npm run test:mapping-matrix
npm run test:source
npm run test:source-volume
npm run test:standards-volume
npm run test:extract-merge
python3 scripts/bench-extract-groups.py --merge --scenes 10 --rows 100000
npm run test:extract-groups
python3 scripts/bench-extract-groups.py --scenes 50 --rows 1000
npm run test:extract
npm run test:batch
npm run test:indicator
npm run test:axis  # 含项目口径归档、复用、原档导出
python3 scripts/bench-grid-axis.py --rows 1000000
python3 scripts/bench-grid-breakdown.py --rows 1000000
npm run test:team
python3 -m unittest server.test_team_hardening
npm run test:volume
python3 -m unittest server.test_nightly_volume
python3 scripts/nightly-volume.py --profile smoke
npm run desktop:smoke
npm run desktop:restart
# 离线构建前在联网机预取锁定的 PageIndex 依赖，详见专业知识库手册
npm run index:install
npm run desktop:pack
npm run test:ocr
npm run server:pack
python3 scripts/check-server-package.py
```

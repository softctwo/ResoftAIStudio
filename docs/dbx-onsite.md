# dbx 现场接入包

作者：张彦龙

本文供实施人员在客户现场按步骤完成安装检查、只读连接配置、连通性自检和验收记录。工作台只生成授权范围内的只读 SQL，确认后才取数。数据库口令留在现场的 dbx 密钥存储中，本项目不接收、不保存、不把凭证明文写入仓库或验收记录。

没有 dbx 时，工具会明确提示，并退回合成演练库或管理员批准的只读 SQLite 快照。这条退回路径仍可完成找表、汇总和单笔追查。客户项目在未接通 dbx 只读连接时，问数页固定显示「当前为演练或快照」；演练结果不能写入正式联测底稿。

## 1. 安装检查

在沙箱主机的源码根目录执行：

```sh
python3 -m server.dbx_onsite --doctor
```

- 已安装 dbx 时，报告给出可执行文件和版本。
- 未安装时，报告写明原因，并提示改用合成演练库或只读 SQLite 快照。此时仍可继续第 3 步的无 dbx 验收。
- 需要指定文件时，加上 `--binary /opt/dbx/dbx`。

本项目不打包 dbx。需要连接项目库时，再按 [dbx 官方原生 CLI](https://github.com/t8y2/dbx/blob/main/packages/cli/README.md) 单独部署。

## 2. 只读连接配置

先在空目录生成合成样例。样例只有连接代号、绝对路径占位和授权视图，不含口令、账号或连接串：

```sh
python3 -m server.dbx_onsite --sample /srv/regpilot/dbx-kit --project PROJECTID
```

目录中会得到：

| 文件 | 用途 |
| --- | --- |
| `snapshot.sqlite3` | 合成只读快照，供无 dbx 演练 |
| `sqlite-snapshot.example.json` | SQLite 只读快照配置 |
| `dbx-readonly.example.json` | dbx 只读连接模板，须替换路径、连接名和端点指纹 |

现场库接入仍按 README「接入项目数据库」执行：

1. 在「数据测试 → 数据库问数 → 连接配置」下载 Excel 接入清单，只填授权机构、视图和字段。
2. 管理员用独立 dbx 目录登记只读连接，运行 `python3 -m server.dbx_connector --prepare ...` 生成待审配置。
3. 运行 `python3 -m server.dbx_connector --check ...` 核对结构和指纹。
4. 将配置绝对路径设为服务环境变量 `RESOFT_DBX_CONFIG` 后启动。

请勿把密钥、业务明细或账号写入清单、样例或版本库。配置文件权限应收紧为仅管理员可读写。

## 3. 连通性自检

无 dbx、也无现场配置时，自检会创建临时合成快照，核对找表、汇总预览和单笔追查：

```sh
python3 -m server.dbx_onsite --accept --project PROJECTID --output /srv/regpilot/dbx-accept.json
```

已有只读 SQLite 快照配置时：

```sh
python3 -m server.dbx_onsite --accept --project PROJECTID \
  --config /srv/regpilot/sqlite-snapshot.example.json \
  --output /srv/regpilot/dbx-accept.json
```

已安装 dbx 且配置指向 dbx 连接时，自检会按配置中的可执行文件判断是否可用，核对授权视图结构，再按同一问句做预览和确认取数。未安装 dbx 却提交 dbx 配置时，命令失败并提示退回合成路径。

现场库的报告日、机构、批次、视图或业务键与合成样例不同时，在 `--accept` 中显式给出：

```sh
python3 -m server.dbx_onsite --accept --project PROJECTID \
  --config /srv/regpilot/review.json \
  --day 2026-03-31 --org 001 --batch B01 --view loans --key 000204 \
  --output /srv/regpilot/dbx-accept.json
```

未指定时，机构取当前授权清单与合成样例机构的交集；若没有交集，则使用授权清单中的机构。单笔追查必须命中记录，否则验收不通过。

界面上也可打开演练项目，进入「数据库问数」，确认当前数据源为合成演练或已授权快照后，再做找表、汇总和追查。

## 4. 验收记录

`--accept` 写出的 JSON 只包含检查项、模式、是否发现 dbx、以及是否通过。记录中不应出现口令、连接串、业务明细或密钥路径。输出文件若已存在，命令会拒绝覆盖。

建议现场保存：

1. `--doctor` 的屏幕输出或抄录结果。
2. `--check` 通过后的结构核对结论。
3. `--accept` 生成的验收记录。
4. 首次取数使用的脱敏小批次核对说明。

未通过时，按记录中的失败原因处理：补装 dbx、改正只读配置、重新登记视图，或明确本次只验收合成路径。

## 5. 复验

```sh
npm run test:dbx-onsite
```

该命令使用隔离临时目录，不连接客户库。完整问数界面回归仍使用 `npm run test:mart`。

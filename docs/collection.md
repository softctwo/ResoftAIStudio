# 元数据采集与回收

当客户能提供数据库目录访问审批、暂时没有整理好的 Excel 时，在「项目资产 → 采集任务」开单。由客户管理员在指定的受控环境执行。RegPilot 无需客户数据库账号，不会主动连接客户库。

![从字典与 Mapping 补齐全量范围](collect-draft.png)

## 实施人员开单

1. 选择源系统和已经保存的工作簿版本。首次建档也可以不绑定工作簿，手填清单。按「从字典和映射补齐」可合并上版完整表清单、取值列、关联表、连接键和可识别的主表筛选列。
2. 选择数据库和实际模式。每次一个模式，全量范围 1 至 5000 张表。超过 500 张时按每单最多 500 张拆成多张采集单，各单独立导出和回收；全部回传后按采集单号合并成一份字典版本。表名用数据库目录里的实际大小写。允许裸表名或与来源模式匹配的前缀。字段归档保留所选表名形式，须与 Mapping 的前缀一致。不能处理需带空格、引号、运算符或同名异大小写的对象。多模式系统请使用经核对的[完整字典](customer.md)。
3. 新版覆盖上一版全量表。缺表时会拒绝开单，避免局部采集误删其他表。确有整表下线，使用完整字典的变更确认流程。只有独立管理的业务域才采用另一系统名，确保后续取数引用也使用该系统名。
4. 预览实际 SQL 和范围提示。未明确系统、别名或常规列名的引用留待认领，已知系统但未入单的列单独计数。列注释默认关闭。若客户允许且已清理注释中的敏感信息，可在开单时开启，SQLite 除外。
5. 确认授权后登记。由有内部导出权限的同事核对并下载采集包，使用项目认可的交接渠道。清单中仅列出采集所需对象与物理字段，不含目标字段含义、历史数据或问题记录。仍须作为客户内部资产管理。

## 管理员在客户侧处理

核实任务有效性、模式、权限及清单。包中的 metadata.sql 是一条只读目录查询。scope.xlsx 含采集单、表清单、引用字段（如有）及回传表头定义。columns.csv 只有表头。SHA256SUMS 用于校验传输，不能证明文件来源或执行环境。

按授权使用只读工具，完整导出所有结果行。使用带原始列名、空值留空的 UTF-8 CSV，建议对所有值加双引号并转义内部引号。关闭行数上限，不合并重复值，不手工加前缀。请按文本方式审阅，避免用电子表格打开不可信的公式型字符串。不提交业务明细、连接信息、默认值或未获批准的注释。对象、权限或 SQL 不适用时请先退回重新开单。

## 项目组回收验收

![已验收与取数字段缺口](collect.png)

- 选择原任务，点「回收验收」，仅上传批准的结构文件。材料限额同[客户字典](customer.md)。任务号、来源模式、表头、每张表的名称和列数都必须匹配。表头不符时一次列出缺少列和多余列；多张表列数不一致时一次列出全部表。缺表、越界对象、字段重复、导出缺行或基线改变会阻止验收。拆单批次中，未齐的分单核验通过后记为「已回收」，不生成字典版本；最后一张齐套后合并各单回传，关闭时仍核对本批全量范围相对上版无缺失。取消其中一张会同时取消同批尚未验收的分单。
- 字段身份按系统、表、物理字段确定。已有中文名、表中文名、值域和业务定义沿用。新注释只补空白业务定义，存在冲突时预检提示数量，原注释保留在原件。类型和约束变化进入普通字典对比。字典中的删列需要明确确认。相同定义只登记本次回执并保留回传材料，沿用已有版本。
- 确认 Mapping 未覆盖列后才可带缺口验收，客户结构验收不代表取数验证通过。点「登记缺口」填写责任人。同一单关联一个实施问题，问题台账可回查采集单。逐字段受影响的场景、目标、关联键可到客户元数据的「映射影响」复核。修改和引用后保存工作簿，再用[源表联调](etl.md)复测。
- 「验收底稿」为内部 ZIP，附验收依据、采集范围、缺口核查及取数定位。Excel 每表展示前 12000 行，过长文本缩略，超过工作簿容量时保留完整 CSV。CSV 为全量记录，疑似公式以引号保护。底稿按开单时绑定的工作簿版本重算取数位置，问题归属与状态截至导出时。沿用相同定义时，行号指原字典归档行。
- 已登记任务可以记录取消原因。请另行通知已拿到脚本的管理员，外部副本不会自动失效。团队权限分别为查看、维护映射、内部底稿和处理问题，变更和导出记录在操作审计中。

## 验证边界

所有模式只能看到目录公开给执行人的列。field_count 用于发现导出文件缺行，无法识别授权本身隐藏的列。主键标志只表示列参与主键，不表示单列唯一，也不代表已验证了现网数据。特殊精度、字节语义、自定义类型、表达式、注释和字符集仍须 DBA 确认。

- PostgreSQL 查询基于 [pg_attribute](https://www.postgresql.org/docs/16/catalog-pg-attribute.html)、[pg_constraint](https://www.postgresql.org/docs/16/catalog-pg-constraint.html) 和[系统信息函数](https://www.postgresql.org/docs/16/functions-info.html)。开发测试在 PGlite 的 PostgreSQL 19.0 引擎内执行只读事务，包括复合主键、已删除字段、可选注释和不同模式的同名表。
- SQLite 使用 [table_xinfo](https://sqlite.org/pragma.html#pragma_table_xinfo)，限定 main。未明确非空的主键列可空性留待核实。在 Python 自带的内存 SQLite 中执行了查询与回收。
- Oracle 19c 基于 [ALL_TAB_COLUMNS](https://docs.oracle.com/en/database/oracle/oracle-database/19/refrn/ALL_TAB_COLUMNS.html)、[ALL_CONSTRAINTS](https://docs.oracle.com/en/database/oracle/oracle-database/19/refrn/ALL_CONSTRAINTS.html)、[ALL_CONS_COLUMNS](https://docs.oracle.com/en/database/oracle/oracle-database/19/refrn/ALL_CONS_COLUMNS.html) 和 [ALL_COL_COMMENTS](https://docs.oracle.com/en/database/oracle/oracle-database/19/refrn/ALL_COL_COMMENTS.html)。只取启用的主键，字符列用目录声明长度。
- MySQL 8 基于 [COLUMNS](https://dev.mysql.com/doc/refman/8.4/en/information-schema-columns-table.html) 和 [KEY_COLUMN_USAGE](https://dev.mysql.com/doc/refman/8.4/en/information-schema-key-column-usage-table.html)。枚举与集合省略实际值。Oracle 和 MySQL 已检查脚本结构与方言语法，未在真实实例上执行。上线前先选授权测试表验证驱动、编码、目录权限与返回列。

开发验证可运行 python3 -m unittest server.test_collection 和 npm run test:collection。浏览器回归使用独立项目，实际下载采集包，在内存 PostgreSQL 中运行其中的 SQL，再以结果回收、登记缺口并导出验收底稿。PGlite 为测试依赖，应用运行无需安装数据库。

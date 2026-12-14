# RegPilot 产品资料 · 0.107.0

这套资料对应 [v0.107.0 源码](https://github.com/softctwo/ResoftAIStudio/tree/v0.107.0)，共五册、52 页，附一份可填写的 Excel 验收表。页数按 PDF 计。文中全部业务样例均为合成材料。后续版本说明见[工作台首页](../README.md)。

| 分册 | 适合谁、解决什么问题 | 阅读或修订 |
| --- | --- | --- |
| 01　系统需求规格说明书 · 7 页 | 项目经理与业务专家确定边界、角色以及 R01 至 R32 验收条件 | [在线阅读](01-requirements.md) · [PDF](01-requirements.pdf) · [Word](01-requirements.docx) |
| 02　系统设计说明书 · 9 页 | 架构与研发团队核对运行单元、数据关系、分析与评审、隔离和恢复 | [在线阅读](02-design.md) · [PDF](02-design.pdf) · [Word](02-design.docx) |
| 03　产品白皮书 · 5 页 | 管理者从一笔 125 元差额了解业务价值、可验证指标和试点条件 | [在线阅读](03-white-paper.md) · [PDF](03-white-paper.pdf) · [Word](03-white-paper.docx) |
| 04　用户手册 · 21 页 | 业务分析、开发、测试、复核及交付人员按 18 张实拍图演练 | [在线阅读](04-user-guide.md) · [PDF](04-user-guide.pdf) · [Word](04-user-guide.docx) |
| 05　安装部署手册 · 10 页 | 运维按个人、桌面或团队方式安装，演练备份恢复与应用发布 | [在线阅读](05-deployment.md) · [PDF](05-deployment.pdf) · [Word](05-deployment.docx) |

## 组织一次实施演练

1. 阅读白皮书，按本次试点范围选取需求。另存 [Excel 验收记录表](01-acceptance.xlsx)，填写测试环境、结论与证据，原表保留“未测试”状态。工作簿结果仅供组织试点，各项需按实际证据签认。
2. 按安装部署手册准备隔离环境。新建两个互不混用的项目，分别解压[业务分析练习](../docs/RegPilot-Analysis-Practice.zip)与[贷款差异调查练习](../docs/RegPilot-Loan-Practice.zip)。先读包内编号 00 的说明，再按用户手册操作。
3. 联合评审时对照[系统架构图](screens/architecture.png)、[多系统取数关系图](screens/relationships.png)和需求编号。保留访谈依据、字典版本、测试原件和复测结论。客户真实资料只在授权范围内处理。

离线阅读时请保留目录结构。Markdown 使用相对链接，Word 和 PDF 的扩展阅读链接指向对应公开版本，打开这些链接需要网络。PDF 保留固定版式，Word 换机后分页可能受字体影响。

© 2026 张彦龙 · [AGPL-3.0-only](../LICENSE) · [版权与第三方声明](../NOTICE)

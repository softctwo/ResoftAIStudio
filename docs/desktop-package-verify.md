# 桌面安装包手工验证记录

作者：张彦龙

每次准备在员工笔记本上试用 Windows 或 macOS 安装包时，按本模板记录。GitHub runner 上的构建和启动冒烟不能代替真机验收。签名、公证和系统密钥链读写必须在目标电脑上由人工完成，未测项保持「待人工」，不要填写推测结果。

构建入口见 [桌面端说明](../desktop/README.md) 和 [Windows 试点与校验](windows.md)。无模型时的界面降级见 [模型、语音与供应商](models.md)。

## 记录表

复制下表，一次验证填一行。校验和只记录实际算出的 SHA-256。

| 项目 | Windows x64 | macOS arm64 |
| --- | --- | --- |
| 构建命令 | `npm ci` 后执行 `npm run desktop:pack:win:lite` 或 `npm run desktop:pack:win` | `npm ci` 后执行 `npm run desktop:pack` |
| 提交号 |  |  |
| 安装包文件名 |  |  |
| SHA-256 |  |  |
| 制品大小（字节） |  |  |
| 系统版本 |  |  |
| 启动结果 |  |  |
| `/api/health` |  |  |
| 首页 |  |  |
| 无模型降级 |  |  |
| 密钥链读写 | 待人工 | 待人工 |
| 代码签名 | 待人工。当前便携包未做企业代码签名 | 待人工。打包脚本只做本机临时签名 |
| 公证 | 不适用 | 待人工。未做 Apple 公证 |
| 已知问题 |  |  |
| 记录人 |  |  |
| 记录日期 |  |  |

## 建议核对顺序

1. 核对本表中的提交号、文件名和 SHA-256。Windows 可用 `Get-FileHash .\RegPilot-Windows-x64-Lite.zip -Algorithm SHA256`，macOS 可用 `shasum -a 256 RegPilot-macOS-arm64.zip`。
2. Windows 完整解压后打开 `RegPilot.exe`。macOS 打开 `RegPilot.app`。使用独立数据目录，不要指向已有项目库。
3. 确认本机沙箱启动后 `/api/health` 成功，首页可打开。
4. 未安装对话模型时，首页应显示「内置调度 · 13 个智能体」，「模型与语音」应显示未就绪和恢复步骤。
5. 在「模型与语音」保存一条测试供应商后，到系统密钥链确认写入和再次读取。未做这一步时，密钥链栏保持「待人工」。
6. 记录安全软件拦截、Gatekeeper 提示、缺少 Python 或其他已知问题。

## 自动化范围

仓库提供 `.github/workflows/desktop-packages.yml`。该工作流响应 `workflow_dispatch`、`v*` 标签推送，以及改动打包相关文件的拉取请求。它在 `windows-latest` 与 `macos-latest`（arm64）上调用现有打包脚本，上传未签名或仅临时签名的制品，计算 SHA-256，并在 runner 上解包启动。启动冒烟检查 `/api/health`、首页和无模型降级，失败即红。它不进入每次拉取请求的 Linux 必跑检查，也不代替真机上的签名、公证和密钥链实测。

# Windows x64 试点与校验

## 选择发行包

| 客户现场 | 优先使用 | 配套条件 |
| --- | --- | --- |
| 统一管理项目、凭证和推理服务 | `RegPilot-Windows-x64-Lite.zip` | 管理员提供受信任的 HTTPS 团队地址与个人凭证 |
| 本机离线实施和测试 | 同一轻量包 | 规则、Excel、数据核对、项目库和加密备份可在本机运行 |
| 本机还需模型辅助 | `RegPilot-Windows-x64.zip` | 附带 Qwen3 0.6B 模型与许可。推理另需获批的 Ollama |

1. 核对管理员独立提供的 SHA-256。用 PowerShell 运行 `Get-FileHash .\RegPilot-Windows-x64-Lite.zip -Algorithm SHA256`，带模型时使用对应文件名。压缩包旁有构建生成的同名 `.sha256` 文件，包内 `SHA256SUMS.txt` 列出每个文件摘要。摘要用于检查传输完整性，无法代替签名。便携包未经公司代码签名。若组织阻止运行，联系管理员按内部流程校验并分发。
2. 完整解压到本地短路径。不要直接从压缩软件中运行。打开 `RegPilot\RegPilot.exe`，无需另装 Python 或 Node.js。程序启动本机独立沙箱。初始示例只含合成材料，请新建项目后再开始录入。
3. 团队协作选择「工作空间 → 连接中心」。核对服务域名后再登录，启用「启动时先选择工作台」可跳过下次本机启动。详见[连接与隔离](../desktop/README.md)。
4. 首次试用先使用合成资料走一次[批次交付](batch-delivery.md)和[跨制度复测](cross.md)。打开「服务端沙箱 → 备份与恢复」做一次恢复演练。确认项目名、资料权限和数据存放位置后再使用获批的项目材料。

## 环境与边界

- 本机数据默认在 `%APPDATA%\RegPilot`，包含沙箱、地址簿、恢复副本与模型目录。若公司使用漫游用户目录，先由管理员指定不参与同步、仅当前用户可访问的 `RESOFT_DESKTOP_DIR`。本地与团队项目库独立。桌面端不会自动合并两边的数据。
- 本地推理默认查找 `%LOCALAPPDATA%\Programs\Ollama\ollama.exe`。也可由管理员在启动前配置 `RESOFT_MODEL` 与 `RESOFT_OLLAMA_PORT`，使用已运行的本机模型。服务端模型由团队管理员管理。
- Windows 本机可以提取 PDF 文字层。扫描件需人工核对或使用支持系统识别的 Mac 桌面端。现场 SSH 正式发布须进入[已授权的团队服务](deployment.md)执行。Windows 本机仅支持沙箱演示应用的发布与回滚。
- 退出前等待长任务写入结果。更新前先加密备份并验证，关闭所有窗口后把新版解压到单独目录。勿直接替换运行中的文件。旧版程序需要使用升级前的备份恢复副本，避免多套程序指向同一项目库。

## 构建与复核

先运行 `npm ci`。在 Mac 上准备 Python 3.10+，在 Windows 构建机准备可通过 `python` 启动的解释器，或设置 `RESOFT_BUILD_PYTHON` 为构建解释器路径。

```sh
npm run desktop:pack:win:lite
python3 scripts/check-windows.py --lite
```

带本机模型的版本先按项目说明安装已校验模型，再运行 `npm run desktop:pack:win` 和 `python3 scripts/check-windows.py`。缺少模型时只会生成带 Lite 后缀的轻量包。

运行包使用 [Python 3.14.11 官方 Windows x64 嵌入版](https://www.python.org/downloads/release/python-31411/)，保留原许可文件，使用独立的 `python314._pth` 指定标准库和应用模块。Electron 安装包依据锁定依赖中的 SHA-256 校验。仅从构建白名单复制程序、前端和合成样例。

在 Windows 主机上运行 `python -X utf8 scripts/check-windows.py --lite --launch`，检查内置解释器、SQLite、发布和回滚、真实桌面重启、加密备份恢复、临时 HTTPS 团队登录与本机隔离。该测试还需要安装开发依赖和 OpenSSL。仓库提供仅手动触发的「Windows x64 verification」验证任务，使用标准 Windows 执行器、只读仓库权限和临时合成数据。不会发布安装包。

另有「Desktop packages」工作流，在手工触发、`v*` 标签或改动打包相关文件时，于 Windows 与 macOS arm64 runner 上构建未签名或仅临时签名的安装包，上传制品并做启动冒烟。每次对外试用前，仍须按 [桌面安装包手工验证记录](desktop-package-verify.md) 在目标电脑上填写校验和、启动结果和密钥链读写。签名、公证和真机密钥链未测时保持待人工。

[Windows x64 实机工作流记录](https://github.com/softctwo/ResoftAIStudio/actions/runs/49113815091)覆盖提交 `2fb6a29` 的轻量版，包含桌面启动、重启、恢复、HTTPS 登录、3 项进程管理测试和 157 项数据与桌面测试。该结果只对应所选提交与运行环境。现场电脑的安全软件、签名策略、Ollama 与真实网络需要单独验收。

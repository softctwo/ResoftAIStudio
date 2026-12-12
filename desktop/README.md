# 睿报 · RegPilot 桌面端

## 在本机打开

从仓库根目录安装锁定依赖，运行桌面端。首次安装会下载对应平台的 Electron。

```sh
npm ci
npm run desktop
```

本机模式需要 Python 3.10 或更高版本。客户端会在回环地址的随机端口启动一个专用 Python 进程，等待健康检查通过后打开工作台。每次启动生成独立的临时令牌。重复启动会回到已打开的窗口，关闭最后一个窗口时会一并关闭本机沙箱。执行任务时请等结果写入后再退出。

macOS 默认把工作台数据保存在 `~/Library/Application Support/RegPilot/sandbox/`。可通过 `RESOFT_DESKTOP_DIR` 为整个客户端指定独立目录，也可通过 `RESOFT_DATA_DIR` 单独指定沙箱数据目录。解释器无法自动识别时，在启动进程前把 `RESOFT_PYTHON` 设为解释器的绝对路径。Finder 启动的程序通常不会继承终端中设置的变量。

本机模式下，显示名称、上次选择的项目和本地模型开关会保存到客户端目录的 `local-preferences.json`，下次启动时恢复。远程工作台和沙箱预览页面都无权访问这个设置文件。

若打包时项目已安装锁定版本的 Qwen3 0.6B，构建脚本会校验模型文件并附带许可。首次打开应用时将该模型复制到 `~/Library/Application Support/RegPilot/models/`，模型服务在这个独立目录中运行，签名应用包保持只读。运行本地推理还需要安装 Ollama。没有内置模型时仍可使用实施工具，也可以通过 `RESOFT_MODEL` 和 `RESOFT_OLLAMA_PORT` 指定已运行的本机 Ollama 实例和已安装的模型。连接团队沙箱时客户端不启动模型服务。

## 扫描件

打包时需要带 Swift 编译器的 Xcode Command Line Tools。打包后的本地 Mac 客户端使用系统 Vision 执行中英文识别。可在「法规与需求 → 导入 PDF 发文」逐页比对，识别后请复核数字、条号和单位。原文件与页面图像不发送给服务端。远程模式下不开放本机识别接口，可读取文字层或人工录入。见[原件与页码手册](../docs/pdf.md)。

## 连接团队沙箱

按[团队试点手册](../docs/team.md)初始化团队服务。由管理端在启动客户端前注入两个环境变量。

| 变量 | 内容 |
| --- | --- |
| `RESOFT_SERVER_URL` | 受信任的 HTTPS 根地址，如 `https://regpilot.example.org`，同一源必须提供工作台静态资源和 `/api/` 接口 |
| `RESOFT_TOKEN` | 团队沙箱使用管理员为当前成员单独签发的凭证。旧版单一令牌模式使用与服务端相同的值。两者均不包含 `Bearer ` 前缀 |

设置远程地址后，客户端不启动本机 Python，也不会在连接失败时切回本机。由远端沙箱保存数据、调用模型和执行部署。桌面端不会自动上传本机沙箱数据库。文件仅在主动选择并提交后进入对应服务。不要把令牌写入项目文件或前端构建参数。

主进程仅为同源的 API 请求添加身份凭据。工作台使用独立的内存会话，禁用 Node 集成、弹出窗口和跨源请求，保留系统文件选择、剪贴板写入和导出保存对话框。被信任的服务仍然可以向客户端提供可调用接口的页面，应由管理员维护该服务的代码、证书和访问权限。

## 打包与验证

```sh
npm run desktop:pack
node --test desktop/*.test.cjs
npm exec -- electron desktop/smoke.cjs
node desktop/restart-smoke.cjs
```

打包脚本在 macOS 上生成 `desktop/release/RegPilot.app`。双击启动，或从终端运行 `desktop/release/RegPilot.app/Contents/MacOS/RegPilot` 以继承当前环境变量。产物使用本地临时签名并执行签名校验，适用于与打包机器架构相同的 Mac。未包含 Python 解释器，未做 Developer ID 签名或公证。向其他设备分发前需按组织发布流程处理。

单元测试验证目标地址、临时令牌、请求头和本机设置的访问边界。集成测试需要先完成前端构建，使用临时沙箱检查页面加载、任务规划、渲染进程隔离和 Blob 文件导出。重启测试还会在临时项目中部署本地示例，验证偏好恢复、嵌入应用试算及跨帧隔离。两项测试都不读取现有项目数据库或远程连接配置。

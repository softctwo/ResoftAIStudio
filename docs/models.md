# 模型、语音与供应商

作者：张彦龙

工作台部署在员工笔记本上。对话、口径解读、问数、语音识别和语音合成默认走本机能力。外部模型必须由管理员显式添加，并在界面标明“该模型会把文本发送到外部服务”。

## 内置本地能力

| 能力 | 默认引擎 | 说明 |
| --- | --- | --- |
| 对话 / 口径解读 / 问数 | Qwen3 0.6B、1.7B、4B，经 llama.cpp 在 CPU 运行 | 均不超过 4B，Apache-2.0，可随安装包分发 |
| 语音识别 | FunASR Paraformer-zh-small，经 sherpa-onnx | 中文优先，纯 CPU，录音不上传 |
| 语音合成 | sherpa-onnx + Piper 中文 chaowen | 完全离线，默认引擎 |
| 可选在线合成 | edge-tts | 默认关闭。开启后界面提示“文本会发送到外部服务”。断网或失败时回退离线引擎 |

权重和运行时不进入 git。清单在 `server/model_catalog.py`，包含来源、许可和 SHA-256。

```sh
python3 scripts/fetch-models.py --all
python3 scripts/fetch-models.py --import-pack /path/to/offline-pack
```

安装包构建时如果 `.data/models` 与 `.data/runtimes` 已有校验通过的文件，打包脚本会一并打入。现场无网时导入离线包即可。

持续集成不下载大模型，语音测试使用 `RESOFT_SPEECH_STUB=1`，密钥链使用 `RESOFT_KEYCHAIN=memory`。

## 供应商模板

新增厂商只增加 `server/provider_templates.py` 中的一条模板，调用走统一协议：`openai`、`anthropic`、`gemini`、`azure`。

已提供模板：

- OpenAI 兼容接口：自定义 Base URL、模型名和请求头，用于 vLLM、网关和行内私有化部署
- 原生接口：OpenAI、Anthropic、Google Gemini、Azure OpenAI
- 国内：DeepSeek、阿里百炼/通义、智谱 GLM、Kimi/Moonshot、豆包/火山方舟、百度千帆、腾讯混元、MiniMax、硅基流动
- 本机：Ollama、LM Studio、llama.cpp server

各家 Coding Plan 或包月套餐使用单独 Base URL。百炼、智谱、方舟等官方说明这些套餐仅限指定编程工具，工作台接入属于未实测，且可能不符合套餐条款。界面会展示模板备注。

未使用真实 API Key 调用外部服务。文档或端点未能当场打开的模板标注“未实测”。

外部地址必须是 HTTPS。本机服务只允许 `127.0.0.1`、`localhost` 或 `::1` 的回环 HTTP。

## 密钥与外部模型开关

API Key 写入操作系统密钥链：Windows 凭据管理器、macOS 钥匙串、Linux Secret Service。测试环境使用内存后端。配置文件 `model-hub.json` 和日志不保存明文密钥。自定义请求头禁止填写 Authorization 一类字段。

管理员可以一键禁用所有外部模型。禁用后路由会跳过外部供应商，回退到本机模型。

## 能力路由

界面可为对话、口径解读、问数、ASR、TTS 分别指定默认模型和备选模型。主模型失败后按备选顺序切换，备选可以是内置本地小模型。

## 本机实测（Linux CPU，合成文本）

本次在 4 核 Linux 环境实测，未连接外部模型：

- Qwen3 0.6B Q8_0：关闭思考模式后，短回复约 0.9 秒内返回
- FunASR Paraformer-zh-small：2.7 秒合成语音转写，解码约 0.06 秒，实时率约 0.022
- 离线 TTS：合成“请复核合成口径说明。”约 0.32 秒，实时率约 0.121

FunASR 把“复核”识别成“复合”，小模型转写仍需人工核对。1.7B 与 4B 权重本次未下载实测。

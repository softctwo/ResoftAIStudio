"""内置模型与运行时清单。权重不进仓库，只保留来源、体积、许可和 SHA-256。"""

from __future__ import annotations

# 作者：张彦龙

CATALOG = {
    "llm": [
        {
            "id": "qwen3-0.6b-q8",
            "name": "Qwen3 0.6B Q8_0",
            "family": "Qwen3",
            "params": "0.6B",
            "quant": "Q8_0",
            "file": "Qwen3-0.6B-Q8_0.gguf",
            "url": "https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/resolve/main/Qwen3-0.6B-Q8_0.gguf",
            "sha256": "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031",
            "bytes": 639446688,
            "ram_mb": 1200,
            "license": "Apache-2.0",
            "redistribute": True,
            "purpose": "规划、分类和轻量复核，笔记本 CPU 上优先选用",
            "roles": ["chat", "interpret", "query"],
        },
        {
            "id": "qwen3-1.7b-q8",
            "name": "Qwen3 1.7B Q8_0",
            "family": "Qwen3",
            "params": "1.7B",
            "quant": "Q8_0",
            "file": "Qwen3-1.7B-Q8_0.gguf",
            "url": "https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q8_0.gguf",
            "sha256": "061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a",
            "bytes": 1834426016,
            "ram_mb": 2800,
            "license": "Apache-2.0",
            "redistribute": True,
            "purpose": "口径解读和访谈辅助，中文理解强于 0.6B",
            "roles": ["chat", "interpret", "query"],
        },
        {
            "id": "qwen3-4b-q4km",
            "name": "Qwen3 4B Q4_K_M",
            "family": "Qwen3",
            "params": "4B",
            "quant": "Q4_K_M",
            "file": "Qwen3-4B-Q4_K_M.gguf",
            "url": "https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/main/Qwen3-4B-Q4_K_M.gguf",
            "sha256": "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5",
            "bytes": 2497280256,
            "ram_mb": 4200,
            "license": "Apache-2.0",
            "redistribute": True,
            "purpose": "问数辅助和较复杂口径归纳，仍限制在 4B 及 CPU 可运行范围",
            "roles": ["chat", "interpret", "query"],
        },
    ],
    "asr": [
        {
            "id": "funasr-paraformer-zh-small",
            "name": "FunASR Paraformer-zh-small",
            "file": "sherpa-onnx-paraformer-zh-small-2024-03-09",
            "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-paraformer-zh-small-2024-03-09.tar.bz2",
            "sha256": "da92b3db5218c5be53aad53e57d1b6e63e7fc98a0e054fbdd6dbe18e9c6b1450",
            "bytes": 77920048,
            "ram_mb": 400,
            "license": "Apache-2.0 / FunASR Model License 1.1",
            "redistribute": True,
            "purpose": "中文优先的访谈录音转写，纯 CPU，体积较小",
            "engine": "funasr-sherpa",
            "model_file": "model.int8.onnx",
            "tokens": "tokens.txt",
        },
        {
            "id": "funasr-paraformer-zh",
            "name": "FunASR Paraformer-zh",
            "file": "sherpa-onnx-paraformer-zh-2024-03-09",
            "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-paraformer-zh-2024-03-09.tar.bz2",
            "sha256": "",
            "bytes": 0,
            "ram_mb": 900,
            "license": "Apache-2.0 / FunASR Model License 1.1",
            "redistribute": True,
            "purpose": "更高精度的中英双语转写，仍可在 CPU 运行",
            "engine": "funasr-sherpa",
            "model_file": "model.int8.onnx",
            "tokens": "tokens.txt",
        },
    ],
    "tts": [
        {
            "id": "sherpa-vits-zh-chaowen",
            "name": "Piper 中文 chaowen（sherpa-onnx）",
            "file": "vits-piper-zh_CN-chaowen-medium",
            "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-zh_CN-chaowen-medium.tar.bz2",
            "sha256": "1b69bdcf10bb6331c7f8a7591940febeb175c6bb86caa3802d96531f8e4ad211",
            "bytes": 60443846,
            "ram_mb": 250,
            "license": "CC0-1.0",
            "redistribute": True,
            "purpose": "完全离线的中文语音合成，作为默认引擎",
            "engine": "sherpa-onnx",
            "model_file": "zh_CN-chaowen-medium.onnx",
            "tokens": "tokens.txt",
            "lexicon": "lexicon.txt",
        }
    ],
    "runtimes": [
        {
            "id": "llama-cpp-linux-x64",
            "name": "llama.cpp CPU Linux x64",
            "platform": "linux-x64",
            "kind": "llama",
            "url": "https://github.com/ggml-org/llama.cpp/releases/download/b13792/llama-b13792-bin-ubuntu-x64.tar.gz",
            "sha256": "7529fb6e7737c5cabea88703ca02d604482d3557c81c079ae6a5c9054fac32b5",
            "license": "MIT",
            "binary": "llama-server",
        },
        {
            "id": "llama-cpp-win-x64",
            "name": "llama.cpp CPU Windows x64",
            "platform": "win-x64",
            "kind": "llama",
            "url": "https://github.com/ggml-org/llama.cpp/releases/download/b13792/llama-b13792-bin-win-cpu-x64.zip",
            "sha256": "1e39b545b983fac538987761af0f28989606d8886d16d9f82e7e79c3afeec4eb",
            "license": "MIT",
            "binary": "llama-server.exe",
        },
        {
            "id": "llama-cpp-macos-arm64",
            "name": "llama.cpp macOS arm64",
            "platform": "macos-arm64",
            "kind": "llama",
            "url": "https://github.com/ggml-org/llama.cpp/releases/download/b13792/llama-b13792-bin-macos-arm64.tar.gz",
            "sha256": "9a8e82addf5aefb2f08de4264abaa7f9cf4647c045371f86dd74c5feba30abd2",
            "license": "MIT",
            "binary": "llama-server",
        },
        {
            "id": "sherpa-onnx-linux-x64",
            "name": "sherpa-onnx Linux x64",
            "platform": "linux-x64",
            "kind": "sherpa",
            "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/v1.13.8/sherpa-onnx-v1.13.8-linux-x64-shared.tar.bz2",
            "sha256": "c0bdb7907d3a74bba1d55d22bf4d9fa75586cf1530614ebe88a27b9118e015c4",
            "license": "Apache-2.0",
            "binary": "sherpa-onnx-offline",
        },
        {
            "id": "sherpa-onnx-tts-linux-x64",
            "name": "sherpa-onnx TTS Linux x64",
            "platform": "linux-x64",
            "kind": "sherpa-tts",
            "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/v1.13.8/sherpa-onnx-v1.13.8-linux-x64-shared.tar.bz2",
            "sha256": "c0bdb7907d3a74bba1d55d22bf4d9fa75586cf1530614ebe88a27b9118e015c4",
            "license": "Apache-2.0",
            "binary": "sherpa-onnx-offline-tts",
        },
        {
            "id": "sherpa-onnx-win-x64",
            "name": "sherpa-onnx Windows x64",
            "platform": "win-x64",
            "kind": "sherpa",
            "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/v1.13.8/sherpa-onnx-v1.13.8-win-x64-shared-MD-Release.tar.bz2",
            "sha256": "3e971a04b2e0ba4dfa53d381a006367ce8c9f5f09b4ae00043e9845c2baded22",
            "license": "Apache-2.0",
            "binary": "sherpa-onnx-offline.exe",
        },
        {
            "id": "sherpa-onnx-macos-arm64",
            "name": "sherpa-onnx macOS arm64",
            "platform": "macos-arm64",
            "kind": "sherpa",
            "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/v1.13.8/sherpa-onnx-v1.13.8-osx-arm64-shared.tar.bz2",
            "sha256": "b10e5c7e2c30ea03de9c442655d14860d9edc475c6251d58a8f5f06e913a1d56",
            "license": "Apache-2.0",
            "binary": "sherpa-onnx-offline",
        },
    ],
}


def items(kind: str | None = None) -> list[dict]:
    if kind is None:
        rows = []
        for group in CATALOG.values():
            rows.extend(group)
        return rows
    return list(CATALOG.get(kind, []))


def find(model_id: str) -> dict | None:
    for item in items():
        if item["id"] == model_id:
            return item
    return None


def public_catalog() -> dict:
    """界面和文档使用的清单，不含本机绝对路径。"""
    return {
        kind: [
            {
                key: item[key]
                for key in item
                if key not in {"url"} or True
            }
            for item in rows
        ]
        for kind, rows in CATALOG.items()
    }

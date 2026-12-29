# 可选夜间体量基准

作者：张彦龙

本文把字典、质量和报文三条合成体量基准收成可选夜间作业。它不进入每次拉取请求，也不跑百万行负载。手工命令仍可按[工程手册](engineering.md)单独执行。

## 运行

```sh
python3 scripts/nightly-volume.py --profile nightly --report nightly-volume.json
```

仓库提供 `.github/workflows/nightly-volume.yml`。该工作流只响应定时和手工触发，使用合成数据，不发布安装包。

本地快速核对可用 `--profile smoke`，行数更小，只验证命令、报告和阈值判定。

## 记录项与失败阈值

| 基准 | 规模 | 失败阈值 | 命令 |
| --- | --- | --- | --- |
| 字典 | 100000 个合成字段，两个版本 | 120 秒 | `python3 scripts/bench-dictionary.py --fields 100000` |
| 单表质量 | 100000 行合成明细 | 60 秒 | `python3 scripts/bench-quality.py --rows 100000` |
| 报文比对 | 20000 行、每侧 25 列 | 45 秒 | `python3 scripts/bench-wire.py --rows 20000` |

报告记录每条基准的规模、耗时、阈值和是否通过。任一基准退出码非 0，或耗时超过阈值，整次作业失败。阈值按常规 Linux 环境留有余量，用于发现明显变慢，不作为现场容量承诺。

字典基准最多支持 100000 个字段。百万行质量和报文基准继续留在人工命令中，不放入本夜间作业，也不放入拉取请求检查。

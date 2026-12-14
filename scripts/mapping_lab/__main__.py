"""Usage: python3 -m scripts.mapping_lab --help"""

import argparse
import os
from pathlib import Path

from . import benchmark


def main():
    parser = argparse.ArgumentParser(description="元数据独立预测与历史 Mapping 核对（仅限本机项目内部使用）")
    parser.add_argument("reference", type=Path, help="宽表 CSV 页签目录、单页 CSV 或单个 XLSX")
    parser.add_argument("--out", required=True, type=Path, help="不存在的私有结果目录，例如 .data/blind-001")
    parser.add_argument("--dictionary", type=Path, help="独立的 UTF-8 源字典 CSV，整份替换反建字典")
    parser.add_argument("--dev-only", action="store_true", help="仅运行开发集，留出表不计分")
    parser.add_argument(
        "--peer", action="store_true", help="另测 RESOFT_MODEL 指定的本机 Ollama 模型，不连接云端"
    )
    parser.add_argument(
        "--expand-sources", action="store_true", help="另用 180、900、4500 个合成源字段分别测试扩库稳定性"
    )
    parser.add_argument("--skip-stress", action="store_true", help="跳过撤掉独有来源及去除中文名的压力测试")
    parser.add_argument(
        "--full-model",
        action="store_true",
        help="只向本机模型提供整份元数据，由模型独立选择分支和字段，限小字典",
    )
    args = parser.parse_args()
    if (args.peer or args.full_model) and not os.getenv("RESOFT_MODEL"):
        parser.error("--peer 或 --full-model 需明确指定 RESOFT_MODEL")
    os.umask(0o077)
    try:
        p = benchmark.prepare(args.reference, args.out, args.dictionary)
        print(p["mode"], p["tables"], "张源表，", p["targets"], "张目标表，开始独立预测", flush=True)
        benchmark.blind(
            args.out,
            parts=("dev",) if args.dev_only else benchmark.PARTS,
            stress=not args.skip_stress,
            peer=args.peer,
            full_model=args.full_model,
            expand_sources=args.expand_sources,
        )
        measures = benchmark.report(args.out)
        for method, items in measures.items():
            for k, v in items.items():
                print(
                    method,
                    k,
                    f"直取来源 {v.get('direct_hit', 0)}/{v.get('direct', 0)}",
                    f"严格一致 {v.get('strict_hit', 0)}/{v.get('strict', 0)}",
                )
        print("已生成 Mapping-盲测分析.html 与 Mapping-逐字段盲测.xlsx，工作目录含原件信息，请勿提交或公开。")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

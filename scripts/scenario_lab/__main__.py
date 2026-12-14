"""Private scenario interview measurement. All outputs require new folders."""

import argparse
import os
from pathlib import Path

from . import experiment, forms, loans, replay
from scripts.mapping_lab import benchmark as lab, predict


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(
        description="仅按元数据提问，封存答复后复拟，再逐字段对照"
    )
    stages = parser.add_subparsers(dest="stage", required=True)
    for name, title in (
        ("plan", "封存元数据初稿和访谈问题"),
        ("forms", "按表生成空白访谈单"),
        ("confirm", "回收已署名确认的答复并生成复拟稿"),
        ("history", "独立的历史清单回放，非真人确认"),
        ("score", "以封存的版本核对逐字段变化"),
        ("loans", "运行合成贷款访谈练习"),
    ):
        step = stages.add_parser(name, help=title)
        if name not in ("plan", "loans"):
            step.add_argument("--plan", type=Path, required=True)
        if name != "score":
            step.add_argument("--out", type=Path, required=True)
        if name == "plan":
            step.add_argument("--metadata", type=Path, required=True)
            step.add_argument("--baseline", type=Path)
        if name == "confirm":
            step.add_argument("--answers", type=Path, required=True)
        if name == "history":
            step.add_argument("--sheets", type=Path, required=True)
            step.add_argument("--restrict", action="store_true", help="另行限制来源表")
            step.add_argument(
                "--origins", type=Path, help="指定含 origins.json 的原始封存目录"
            )
        if name == "score":
            step.add_argument("--reference", type=Path, required=True)
            step.add_argument("--run", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.stage == "plan":
            n = experiment.plan(args.metadata, args.out, args.baseline)
        elif args.stage == "forms":
            n = forms.forms(args.plan, args.out)
        elif args.stage == "loans":
            n = len(loans.run(args.out))
        elif args.stage == "confirm":
            n = experiment.submit(
                args.plan, forms.responses(args.plan, args.answers), args.out
            )
        elif args.stage == "history":
            origins = lab.load(args.origins, "origins") if args.origins else None
            records, stats = replay.build(
                args.plan, args.sheets, args.restrict, origins
            )
            n = experiment.submit(args.plan, records, args.out)
            predict.write(args.out / "counts.json", stats)
        else:
            for key, group in experiment.score(
                args.plan, args.run, args.reference
            ).items():
                if not group["before"]:
                    continue
                print(
                    key,
                    *[
                        f"{k} {group['before'][k + '_hit']} → {group['after'][k + '_hit']} / {group['after'][k]}"
                        for k in ("direct", "strict", "whole")
                    ],
                )
            return
    except (ValueError, OSError, KeyError, TypeError) as e:
        parser.error(str(e))
    print(args.stage, n)


if __name__ == "__main__":
    main()

"""Reformat compatible, trusted local trials. Never invoke a predictor or edit the source directory.

Content digests catch drift and accidental edits, not forgery. Read the sealed manifest and
known prediction filenames only. Rebuild the answer key independently from the supplied originals.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re

from . import benchmark as lab, expansion, predict


MODES = {
    "baseline": "baseline",
    "agent": "agent",
    "physical": "agent",
    "regular": "agent",
    "excluded": "agent",
    "peer": "peer",
    "full_model": "full_model",
    **dict.fromkeys(expansion.LEVELS, "agent"),
}
PRESENTATION = {
    str(Path("scripts", "mapping_lab", n)) for n in ("workbook.py", "worksheets.py", "reexport.py")
}


def read(folder, key, limit):
    path = folder / (key + ".json")
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError("缺少可用封存文件或文件过大 " + path.name)
    return path.read_bytes()


def valid_digest(value):
    return type(value) is str and bool(re.fullmatch("[a-f0-9]{64}", value))


def validate(seal, source):
    if not isinstance(seal, dict) or not valid_digest(seal.get("input")):
        raise ValueError("缺少可信输入指纹")
    if seal.get("parts") not in (["dev"], list(lab.PARTS)):
        raise ValueError("样本分组不受支持")
    outputs = seal.get("outputs")
    if (
        not isinstance(outputs, dict)
        or not {"agent", "baseline"} <= outputs.keys() <= MODES.keys()
        or not all(valid_digest(v) for v in outputs.values())
        or seal.get("modes") != {k: MODES[k] for k in outputs}
    ):
        raise ValueError("封存预测清单不完整或试验模式不一致")
    old = seal.get("source")
    if not isinstance(old, dict) or not all(valid_digest(s) for s in old.values()):
        raise ValueError("缺少预测程序指纹")

    def core(v):
        return {k: h for k, h in v.items() if k not in PRESENTATION}

    if core(source) != core(old):
        raise ValueError("元数据提取、预测或评分程序已变更，须重新盲测")


def reexport(reference, previous, out, dictionary=None):
    previous = Path(previous).resolve()
    out = Path(out).resolve()
    if out.is_relative_to(previous) or previous.is_relative_to(out):
        raise ValueError("重新制表请使用原结果目录之外的新目录")
    raw = read(previous, "sealed", 2**20)
    seal = json.loads(raw)
    current = lab.provenance()
    validate(seal, current)
    old_metrics = read(previous, "metrics", 16 * 2**20)
    lab.prepare(reference, out, dictionary)
    if lab.sha(out / "inputs.json") != seal["input"]:
        raise ValueError("原始材料、字典或数据分组已变化，须重新盲测")
    for name, digest in seal["outputs"].items():
        data = read(previous, name, 512 * 2**20)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("已封存的预测被改动，拒绝使用")
        packet = json.loads(data)
        if not isinstance(packet, dict) or packet.get("mode") != MODES[name] or lab.digest(packet) != digest:
            raise ValueError("已封存的预测格式不符")
        predict.write(out / (name + ".json"), packet)
    predict.write(out / "sealed.json", seal)
    if lab.sha(out / "sealed.json") != hashlib.sha256(raw).hexdigest():
        raise ValueError("封存清单格式发生变化")
    # Compare all groups and all predictors before producing any report.
    recomputed = lab.totals(lab.score(out))
    if predict.encode(recomputed) != old_metrics:
        raise ValueError("逐组复算结果与原计分不一致，拒绝制表")
    if lab.provenance() != current:
        raise ValueError("试验期间程序发生变化，拒绝制表")
    predict.write(
        out / "reexport.json",
        dict(
            sealed=lab.sha(out / "sealed.json"),
            source=current,
            metrics=hashlib.sha256(old_metrics).hexdigest(),
        ),
    )
    return lab.report(out)


def main():
    parser = argparse.ArgumentParser(
        description="核验原件及已封存预测，重新输出逐字段工作簿与离线报告。不启动模型。"
    )
    parser.add_argument("reference", type=Path, help="与原试验相同的 CSV 材料或工作簿")
    parser.add_argument("--previous", type=Path, required=True, help="可信的本机已完成试验目录")
    parser.add_argument("--out", type=Path, required=True, help="不存在的项目私有目录")
    parser.add_argument("--dictionary", type=Path, help="原试验使用的独立源字典，如有须再次提供")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        reexport(args.reference, args.previous, args.out, args.dictionary)
    except (ValueError, OSError, KeyError, TypeError, IndexError, RecursionError) as e:
        parser.error(str(e) if isinstance(e, (ValueError, OSError)) else "封存材料结构异常，请用原始材料重跑")
    print("原件和原始预测核验通过，已按原分组复算并生成新报告。项目资料仅限授权环境。")


if __name__ == "__main__":
    main()

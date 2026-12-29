"""在隔离临时目录验收 dbx 现场接入包。不连接客户库，不写凭证明文。作者：张彦龙"""

from pathlib import Path
import json
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server import dbx_onsite  # noqa: E402


def main():
    doctor = dbx_onsite.doctor()
    if doctor["storesPlaintextSecrets"] or not doctor["readonly"]:
        raise SystemExit("安装检查报告不符合只读和无明文凭证要求")
    if not doctor["available"] and "合成" not in doctor["reason"]:
        raise SystemExit("未安装 dbx 时应提示退回合成路径")
    with tempfile.TemporaryDirectory(prefix="rp-dbx-kit-") as folder:
        root = Path(folder)
        samples = dbx_onsite.write_samples(root / "samples", "proj-01")
        text = Path(samples["files"][0]).read_text(encoding="utf-8")
        text += Path(samples["files"][1]).read_text(encoding="utf-8")
        if any(word in text.casefold() for word in ("password", "passwd", "dsn=")):
            raise SystemExit("配置样例含有口令或连接串")
        record_path = root / "accept.json"
        record = dbx_onsite.accept("proj-01", str(record_path))
        saved = json.loads(record_path.read_text(encoding="utf-8"))
        if saved["result"] != "通过" or saved["storesPlaintextSecrets"]:
            raise SystemExit("验收记录未通过或写入了凭证明文")
        if saved["mode"] != "sqlite-snapshot":
            raise SystemExit("无现场配置时应在只读 SQLite 快照上完成验收")
        ids = {item["id"] for item in saved["checks"]}
        if not {"install", "fallback", "find", "preview", "summary", "trace"} <= ids:
            raise SystemExit("验收记录缺少找表、汇总或追查步骤")
        print("通过 dbx 现场接入包：安装检查、只读样例、快照自检和验收记录")
        print(json.dumps(dict(dbxAvailable=doctor["available"], checks=len(saved["checks"])), ensure_ascii=False))
        return record


if __name__ == "__main__":
    main()

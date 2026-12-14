"""Generate a training set and time real multi-system discovery in a throwaway project."""

import argparse
import base64
import csv
from io import StringIO
from pathlib import Path
import sys
from time import perf_counter as now
from zipfile import ZipFile, ZIP_DEFLATED

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import blueprint, etl_design, local_model, mapping_excel, runtime, test_mapping_agent as demo  # noqa:E402

README = """RegPilot 业务分析练习（全部为合成数据）
1. 在单独的空项目导入 01 监管集市工作簿并保存。目标表 RPT_LOAN 有 9 个字段，P1 是空场景。
2. 把 02 至 06 的 CSV 分别作为不同系统的客户元数据登记。系统名取文件名中序号后的中文部分。
   按顺序对应表名、字段名、类型、中文名、可空、主键、表中文名。主键和可空标志按 Y / N。
3. ETL 开发的业务分析页应识别 5 张源表、27 列。选择三张 LOAN 表，得到 3 场 27 个取法。
4. 查看网贷两列本金的冲突，核对客户主数据的两列关联键和计息流水的三个分组键。
5. 演练独立专家复核。整份输入的边界、时点和每个字段均需确认。可先单选网贷系统，条件 as_of = :date。
   凭据 A01 题 3 明确本金取 unpaid_fen，以分记载，不含应收利息。principal_other 是反例列。
   核对后可采纳两项直接候选及本金，另六项转补访。预览写入空场景 P1，确认生成新版本。
6. 07 为示范评审工作簿，含 12 张表。它保留所有待确认项，不能代替完整项目工作簿。
此练习只说明程序行为，不代表任何真实接口、产品或填报要求。"""


def export_training(a, draft, path):
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as files:
        files.writestr("00-操作说明.txt", README.encode("utf-8-sig"))
        files.writestr("01-监管集市.xlsx", mapping_excel.write_workbook(demo.interface()["sheets"]))
        for i, name in enumerate(a.systems, 2):
            buf = StringIO()
            out = csv.writer(buf)
            out.writerow(["table", "field", "type", "name", "nullable", "pk", "label"])
            out.writerows(demo.metadata(name, name == "网贷系统"))
            files.writestr(f"{i:02d}-{name}.csv", buf.getvalue().encode("utf-8-sig"))
        with a.call("agentSheet", id=draft["id"], digest=draft["digest"]).stream as f:
            files.writestr("07-完整评审样例.xlsx", f.read())
    with ZipFile(path) as z:
        assert not z.testzip() and len(z.namelist()) == 8
        for name in z.namelist():
            if name.endswith(".xlsx"):
                x = mapping_excel.read_workbook(name, base64.b64encode(z.read(name)).decode())
                raw = blueprint.convert(x)
                book = etl_design.Workbook({"name": name, **raw}, 1, "2026-11-30")
                assert len(book.fields["T1"]) == 9
                assert len(book.interview_blocks) == (27 if name.startswith("07") else 0)
    print("八份练习文件通过回读", path)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--training", type=Path)
    cli.add_argument("--extra", type=int, default=0, choices=range(0, 100001), metavar="0-100000")
    cli.add_argument("--model", action="store_true")
    args = cli.parse_args()
    a = demo.Agent()
    process = runtime.start() if args.model else None
    try:
        a.setUp()
        if args.training:
            export_training(a, a.build(), args.training)
        if args.extra:
            ready = now()
            demo.enroll(
                a,
                "合成外围系统",
                [
                    [
                        f"PRODUCT_{i // 100}",
                        f"attr_{i % 100}",
                        "VARCHAR(24)",
                        f"规格描述{i}",
                        "Y",
                        "N",
                        "产品规格",
                    ]
                    for i in range(args.extra)
                ],
            )
            print("追加元数据", args.extra, round(now() - ready, 3), flush=True)
        if args.model and not local_model.status()["available"]:
            raise SystemExit("请先安装本地模型")
        t0 = now()
        s = a.call("agentScan")
        t1 = now()
        assert s["columns"] == 27 + args.extra and len(s["choices"]) == 3
        d = a.call("agentDraft", sources=s["choices"], token=s["token"], model=args.model)
        t2 = now()
        assert d["brief"]["items"] == 27
        for b in d["branches"]:
            assert b["rows"][7]["status"] == "汇总待核" and not b["rows"][7]["proposed"]
            assert len(b["rows"][5]["options"][0]["join"]) == 2
            assert not b["rows"][8]["proposed"]
            if b["main"]["system"] == "网贷系统":
                assert not b["rows"][6]["proposed"] and b["rows"][6]["total"] == 2
        print(
            "表、列、初稿项数",
            s["tables"],
            s["columns"],
            d["brief"]["items"],
            "扫描秒",
            round(t1 - t0, 3),
            "生成秒",
            round(t2 - t1, 3),
        )
        if args.model:
            r = d["opinion"]
            print("本机复核", r.get("model"), [v["role"] for v in r.get("roles", [])], r["question"])
            assert r["mode"] == "本机模型"
    finally:
        a.doCleanups()
        if process:
            process.terminate()
            process.wait(timeout=20)


if __name__ == "__main__":
    main()

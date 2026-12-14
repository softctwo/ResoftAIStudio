"""Integration checks for the composed loan scene. Called only in the disposable socket cluster."""

from __future__ import annotations

import csv
import io
import json
import zipfile
from server import compose_practice as p, etl_design, pg_receipt


def rows(raw):
    return list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))


def exercise(temp, admin, program, job, read, volume):
    folder = temp / "fan-in"
    config = program(folder, p.ID, raw=p.workbook())
    assert "A02 " not in json.dumps(config)
    baseline = etl_design.Workbook(p.workbook(), 1, p.DAY).scene(p.ID).require()

    def save(root=folder, inputs=None):
        for i, data in enumerate(inputs or p.inputs(), 1):
            (root / f"source_{i}.csv").write_bytes(data)

    def receipt(name, design=baseline):
        item = pg_receipt.parse("synthetic", (temp / name / "receipt.json").read_text(encoding="utf-8"))
        pg_receipt.verify_coverage(item, design)
        return item

    save()
    result = job(folder, "assembled")
    assert receipt("assembled") == result and result["verified"] == 4
    assert [r[-2:] for r in read("assembled")] == [
        ["2002.00", "6"],
        ["1705.61", "2"],
        ["60.15", "1"],
        ["0.00", "0"],
    ]
    with zipfile.ZipFile(temp / "assembled" / "contributions.zip") as z:
        assert z.testzip() is None
        assert rows(z.read("outside.csv"))[1:] == [["PROFILE", "6"]]
        assert len(rows(z.read("members.csv"))) == 10
        assert len(rows(z.read("links.csv"))) == 5
        assert ["ONLINE", "2", "6", "principal", "求和", "加", "万元", "440", "元"] in rows(
            z.read("subtotals.csv")
        )
        assert len(rows(z.read("coverage.csv"))) == 6
    assert result["coverage"][2] == dict(selected=4, groups=3, outside=0, matched=3)
    for i, source in enumerate(p.inputs()):
        raw = rows(source)
        view = config["views"][i]
        indices = [raw[0].index(col) for col in config["inputs"][i]["fields"]]
        # Each column is a text value in a synthetic, approved view, never an uploaded expression.
        fields = ",".join(f"c{j + 1:03}" for j in range(len(indices)))
        values = ",".join(
            "("
            + str(k + 21)
            + "::bigint,"
            + ",".join("'" + row[j].replace("'", "''") + "'" for j in indices)
            + ")"
            for k, row in enumerate(raw[1:])
        )
        admin(
            f"CREATE VIEW approved.{view}(rp_order,{fields}) AS VALUES {values}; GRANT SELECT ON approved.{view} TO rp_runner;"
        )
    live = job(folder, "assembled-view", views=True)
    assert receipt("assembled-view") == live and live["coverage"] == result["coverage"]
    assert live["hashes"]["output.csv"] == result["hashes"]["output.csv"]
    with zipfile.ZipFile(temp / "assembled-view" / "contributions.zip") as z:
        assert rows(z.read("outside.csv"))[1:] == [["PROFILE", "25"]]
        assert rows(z.read("links.csv"))[1][0] == "21"

    def altered(code, index, edit, reason):
        data = p.inputs()
        grid = rows(data[index])
        edit(grid)
        data[index] = p.csv_bytes(grid)
        save(inputs=data)
        issues = job(folder, code, 2)
        receipt(code)
        assert reason in {r[3] for r in issues}, issues[:4]

    altered("stream-id", 2, lambda r: r.append(r[1]), "流水唯一键重复")
    altered("stream-key", 2, lambda r: r[1].__setitem__(4, "　"), "流水唯一键缺失")
    altered("stream-blank", 2, lambda r: r[1].__setitem__(5, ""), "组成金额缺失或格式无效")
    altered("stream-cross", 2, lambda r: r[1].__setitem__(4, "K05"), "跨源流水重复")
    altered("stream-unit", 2, lambda r: r[1].__setitem__(5, "3.0"), "整型组成金额含小数")
    altered("stream-format", 4, lambda r: r[1].__setitem__(5, "1e3"), "组成金额缺失或格式无效")
    altered("stream-precision", 3, lambda r: r[1].__setitem__(5, "3.333"), "组成金额超过源字段精度")
    altered("stream-spine", 0, lambda r: r.append(r[1]), "主表汇总粒度重复")
    altered("stream-spine-key", 0, lambda r: r[1].__setitem__(0, ""), "主表关联键缺失")
    altered("stream-attribute", 1, lambda r: r.append(r[2]), "关联键重复")
    altered("stream-gap", 1, lambda r: r.pop(1), "来源未命中且未允许缺行")
    altered("stream-orphan", 2, lambda r: r[2].__setitem__(1, "N/A"), "来源记录未关联主表")

    save()
    other = p.workbook()
    other["sheets"][9]["rows"][1][5] = "减"
    alt = temp / "alt"
    program(alt, p.ID, raw=other)
    save(alt)
    job(alt, "reverse")
    assert [r[-2] for r in read("reverse")] == ["1395.94", "294.41", "-60.15", "0.00"]
    for optional in (True, False):
        raw = p.workbook()
        raw["sheets"][8]["rows"][4][9] = "留空"
        if optional:
            for field in raw["sheets"][1]["rows"][-2:]:
                field[6] = "N"
        name = "allow-null" if optional else "reject-null"
        package = temp / ("raw-" + name)
        program(package, p.ID, raw=raw)
        save(package)
        either = job(package, name, 0 if optional else 2)
        if optional:
            assert [r[-2:] for r in read(name)] == [["2002.00", "6"], ["", ""], ["", ""], ["", ""]]
        else:
            assert len(either) == 6 and all(r[3] == "必填字段为空" for r in either)
    raw = p.workbook()
    raw["sheets"][4]["rows"][-1][4] = "DECIMAL(30,10)"
    exact = temp / "too-precise"
    program(exact, p.ID, raw=raw)
    data = p.inputs()
    data[-1] = data[-1].replace(b"0.025001", b"0.0250010001")
    save(exact, data)
    assert "超出目标精度" in job(exact, "tiny-fraction", 2)[0][3]
    # Both snapshots have all required columns. Equal file identities still block both engines.
    grid = rows(p.inputs()[2])
    grid[0].append("principal_yuan")
    for r in grid[1:]:
        r.append("21.00")
    repeated = p.inputs()
    repeated[2] = repeated[3] = p.csv_bytes(grid)
    save(inputs=repeated)
    issues = job(folder, "duplicate-snapshot", 2)
    assert len(issues) == 1 and issues[0][2] == "材料绑定"
    # A new reporting day must apply to all inputs, including view snapshots.
    data = [x.replace(b"2026-11-30", b"2024-02-29") for x in p.inputs()]
    save(inputs=data)
    job(folder, "leap-day", options=("--date", "2024-02-29"))
    assert {r[2] for r in read("leap-day")} == {"2024-02-29"}
    if volume:
        stress(folder, job, volume)


def stress(folder, job, customers):
    for i, cols in enumerate(p.COLUMNS):
        with (folder / f"source_{i + 1}.csv").open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(cols)
            writer.writerows(p.stress_rows(i, customers))
    report = job(folder, "joint-volume")
    assert report["verified"] == customers
    assert [v["selected"] for v in report["coverage"]] == [n * customers for n in (1, 1, 2, 3, 4)]
    assert all(v["groups"] == customers and v["matched"] == customers for v in report["coverage"])
    root = folder.parent / "joint-volume"
    with (root / "output.csv").open(encoding="utf-8-sig", newline="") as f:
        for i, row in enumerate(csv.DictReader(f)):
            assert (row["customer"], row["principal"], row["loan_count"]) == (f"{i:010d}", "2006.55", "9")
        assert i + 1 == customers
    with zipfile.ZipFile(root / "contributions.zip") as z:
        assert z.testzip() is None
        with z.open("members.csv") as f:
            assert sum(1 for _ in f) == 9 * customers + 1
    print(
        f"{11 * customers:,} 输入行 / {customers * 9:,} 流水 / {customers:,} 输出行，逐户核对本金、笔数及证据数量通过。"
    )

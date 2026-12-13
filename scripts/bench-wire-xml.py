"""Generate a structured XML batch and separate CSV file, then verify every changed key and field."""

from argparse import ArgumentParser
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import perf_counter, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import materials, test_wire as tests, batches  # noqa:E402


def verify_quality(t, run_id, n, direct=None):
    from server import test_quality as qa

    q = qa.Quality()
    q.service, q.project = t.s, t.p
    start = perf_counter()
    if direct:
        src = q.call("singlePreview", source=direct)["sample"]["source"]
    else:
        choices = q.call("wireChoices")["items"]
        src = next(c["source"] for c in choices if c["wire"]["run"] == run_id and c["wire"]["side"] == "left")
    plan = qa.config(
        qa.rule("enum", "grade", "甲"),
        qa.rule("unique_with", "unit", "id", id="B"),
        qa.rule("nonnegative", "amt", id="C"),
        keys=["unit", "id"],
    )
    ident = q.call("submit", **q.prepare(src, plan))["id"]
    while (report := q.call("detail", id=ident))["state"] in batches.RUNNING:
        sleep(0.1)
    expected = {i + 1 for i in range(0, n, 431)}
    assert report["state"] == "ready", report["step"]
    assert report["rows"] == n and report["issues"] == len(expected), (report["rows"], report["issues"])
    end = perf_counter()
    print(
        f"报文送测 {n:,} 笔 × 3 条规则 · {report['issues']:,} 处 · 预检至执行 {end - start:.2f}s", flush=True
    )
    hits, page = {}, 1
    while True:
        data = q.call("rows", id=ident, page=page)
        hits.update({r["line"]: r["id"] for r in data["items"]})
        if data["total"] <= data["size"] * page:
            break
        page += 1
    assert hits.keys() == expected
    last = max(expected)
    record = q.call("inspect", id=ident, hit=hits[last])["current"]
    if direct:
        raw = record["original"]
        assert raw["number"] == last
        grade = next(v for v in raw["fields"] if v["name"] == "grade")
        assert (
            grade["line"] == raw["start"] and grade["col"] > raw["col"] and record["values"]["grade"] == "乙"
        )
        assert report["summary"]["singleReport"]["controls"]["count"]["value"] == str(n)
        with t.s.db() as db:
            assert not db.execute("SELECT 1 FROM batch_runs WHERE project=?", (t.p,)).fetchone()
    else:
        raw = t.call("wireRecord", id=record["wire"]["run"], side=record["wire"]["side"], line=record["line"])
        assert {c["name"]: c["value"] for c in raw["fields"]} == record["values"]
    assert raw["start"] == (last - 1) // 100 + 2
    print(
        f"质量问题 {page} 页全量核对正确 · 末项原件第 {raw['start']:,} 行 · 合计 {perf_counter() - end:.3f}s",
        flush=True,
    )


def run(t, n, parent=False, quality=False, direct=False):
    plan = t.plan(
        columns=[
            tests.column("unit", "key"),
            tests.column("id", "key"),
            tests.column("amt", "money"),
            tests.column("grade", "text"),
            tests.column("code", "text"),
        ]
    )
    plan["left"] = dict(method="xml", xml=dict(record="/n1:F/n1:R", count="/n1:F/n1:Total", day="/n1:F/@day"))
    if parent:
        plan["left"]["xml"].update(record="/n1:F/n1:Office/n1:R", inherit=["/n1:F/n1:Office/@unit"])
    expected = set()
    with TemporaryFile() as raw, TemporaryFile() as base:
        raw.write(b'<?xml version="1.0" encoding="UTF-8"?><F xmlns="urn:report:loan" day="20261130">\n')
        base.write(b"unit,id,amt,grade,code\n")
        for i in range(n):
            group, key = f"{i % 100:03d}", f"{i // 100:05d}"
            if parent:
                group, key = key, group
                if i % 100 == 0:
                    raw.write(f'<Office unit="{group}">'.encode())
            delta = i % 997 == 0
            grade = i % 431 == 0
            if delta:
                expected.add((i + 1, 2))
            if grade:
                expected.add((i + 1, 3))
            amount = i % 100000
            category = "乙" if grade else "甲"
            ending = "\n" if (i + 1) % 100 == 0 else ""
            unit = "" if parent else f' unit="{group}"'
            if parent and ((i + 1) % 100 == 0 or i + 1 == n):
                ending = "</Office>" + ending
            raw.write(
                f'<R id="{key}"{unit}><amt>{amount + delta}</amt><grade>{category}</grade><code>CNY</code></R>{ending}'.encode()
            )
            if not direct:
                base.write(f"{group},{key},{amount},甲,CNY\n".encode())
        raw.write(f"<Total>{n}</Total></F>".encode())
        size = raw.tell()
        start = perf_counter()
        for stream, side, filename in [(raw, "left", "test.xml"), (base, "right", "baseline.csv")]:
            if direct and side == "right":
                break
            length = stream.tell()
            stream.seek(0)
            doc = materials.store(t.s, t.p, filename, length, stream)
            plan[side]["id"] = doc["id"]
    staged = perf_counter()
    if direct:
        print(f"XML {size:,} B · 仅一份报文识别与保存 {staged - start:.2f}s", flush=True)
        return verify_quality(t, None, n, plan["left"] | dict(single=dict(date=plan["date"])))
    print(f"XML {size:,} B · 两份材料识别与保存 {staged - start:.2f}s", flush=True)
    form = t.call("wireCheck", plan=plan)
    args = t.call("wireSubmit", plan=plan, stamp=form["stamp"], confirmed=True)
    while (item := t.call("detail", **args))["state"] in batches.RUNNING:
        sleep(0.05)
    assert item["state"] == "ready", item["step"]
    end = perf_counter()
    result = item["summary"]
    wire = result["wire"]
    checked = wire["xml"]["left"]
    assert checked["rows"] == n and checked["controls"]["count"]["value"] == str(n)
    assert wire["diff"] == len(expected) and result["diff"] == len({k for k, _ in expected})
    print(
        f"XML 和 CSV 各 {n:,} 笔 · {result['diff']:,} 笔 {wire['diff']:,} 处 · 预检至执行 {end - staged:.2f}s",
        flush=True,
    )
    actual = set()
    pages_start = perf_counter()
    for p in range(1, (len(expected) + 99) // 100 + 1):
        cells = t.call("wireCells", **args, page=p, size=100)
        actual.update((r["ll"], r["index"]) for r in cells["items"])
    assert expected == actual
    print(f"{(len(expected) + 99) // 100} 页逐条取证合计 {perf_counter() - pages_start:.3f}s", flush=True)
    begin = perf_counter()
    last = t.call("wireRecord", **args, side="left", line=n)
    assert last["start"] == (n - 1) // 100 + 2
    values = {r["name"]: r for r in last["fields"]}
    row, col = f"{(n - 1) // 100:05d}", f"{(n - 1) % 100:03d}"
    assert (values["id"]["value"], values["unit"]["value"]) == ((col, row) if parent else (row, col))
    if parent:
        assert (
            checked["inherited"] == 1
            and values["unit"]["line"] == last["start"]
            and values["unit"]["col"] == 1
        )
        assert values["unit"]["path"] == "/n1:F/n1:Office/@unit"
    print(
        f"逐项吻合 · 尾笔来自第 {last['start']:,} 行第 {last['col']} 列 · 原件定位 {perf_counter() - begin:.3f}s"
    )

    if quality:
        verify_quality(t, item["id"], n)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--rows", type=int, default=20000)
    parser.add_argument("--parent", action="store_true", help="每百笔换机构，逐笔从上级机构属性取号")
    parser.add_argument(
        "--quality", action="store_true", help="同一份 XML 再跑三条质量规则并核对全部命中位置"
    )
    parser.add_argument("--direct", action="store_true", help="项目首期，直接检查单一 XML 报文")
    cfg = parser.parse_args()
    if cfg.direct and cfg.quality:
        parser.error("请选择单份报文或基于比对结果送测")
    if not 1 <= cfg.rows <= 1000000:
        parser.error("行数限 1 至 1,000,000")
    test = tests.WireTest()
    try:
        test.setUp()
        run(test, cfg.rows, cfg.parent, cfg.quality, cfg.direct)
    finally:
        test.doCleanups()

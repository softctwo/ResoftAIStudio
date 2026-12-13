"""Proof that multiple filtered projections share column choices, not outputs or business filters."""

from argparse import ArgumentParser
from pathlib import Path
import sys
from time import monotonic, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import extracts, mapping_store, test_extract_groups as kit  # noqa: E402


def exercise(t, n, each):
    book = kit.ledger(n)
    mapping_store.save(t.s, t.p, book, 1, "合成多分区")
    ids = [s[0] for s in book["sheets"][2]["rows"][3:]]
    assert len(ids) == n
    lines = [kit.HEAD]
    for i in range(each):
        for j in reversed(range(n)):
            category = "A" if j == 0 else "B" if j == 1 else f"X{j:02d}"
            lines.append(f"{j:02d}{i:06d},{j:04d},code,cny,{1000 * i + j},20261130,{category}\n")
    source = t.upload("".join(lines))
    del lines
    v = t.op("review", version=2)
    args = dict(version=2, scenes=ids, digest=v["digest"])
    start = monotonic()
    p = t.op("groupPlan", **args)
    assert len(p["sources"]) == 1 and p["references"] == n
    args.update(scope=p["scope"], bindings=kit.inputs(p, [source]))
    check = t.op("groupCheck", **args)
    assert check["bindings"][0]["renamed"] == ["acct_no"]
    prep = monotonic()
    params = args | dict(token=check["token"], note="合成分区各自联调")
    group = t.op("groupStart", **params)
    assert group == t.op("groupStart", **params)
    submitted = monotonic()
    while monotonic() - submitted < 600:
        status = t.op("groupStatus", id=group["id"])
        if not any(r["state"] in extracts.ACTIVE for r in status["items"]):
            break
        sleep(0.07)
    else:
        raise RuntimeError("联调未按时完成")
    end = monotonic()
    assert len(status["items"]) == len(t.op("runs")) == n
    for i, r in enumerate(status["items"]):
        assert r["id"] == group["keys"][i]
        assert r["state"] == "ready" and r["rows"] == each and not r["issues"], r
        d = t.op("detail", id=r["id"])
        assert d["summary"]["excluded"] == each * (n - 1)
        assert d["config"]["bindings"][0]["columns"]["acct_no"] == "账号"
        assert r["inputs"][0]["sha"] == d["config"]["bindings"][0]["sha"] == source["sha"]
        assert d["output"] and d["output"]["extractId"] == r["id"]
        assert d["family"] == r["id"]
        with extracts.evidence(t.s, t.p, d) as db:
            records = db.execute("SELECT n,line,json_extract(payload,'$[0]') FROM records ORDER BY n")
            for j, (seq, line, key) in enumerate(records):
                assert key == f"{i:02d}{j:06d}" and line == 2 + j * n + (n - 1 - i) and seq == j + 1
    print(f"{n} 个场景共 {n * each:,} 行，1 份源材料，1 次列绑定，{n} 套独立过滤与输出，重试未增加任务")
    print(
        f"预检 {prep - start:.3f}s，提交与重试 {submitted - prep:.3f}s，执行 {end - submitted:.2f}s，核实所有账号与原行 {monotonic() - end:.2f}s"
    )


if __name__ == "__main__":
    opts = ArgumentParser()
    opts.add_argument("--scenes", type=int, default=12)
    opts.add_argument("--rows", type=int, default=100)
    args = opts.parse_args()
    if not 2 <= args.scenes <= 50 or not 1 <= args.rows <= 1_000_000 // args.scenes:
        opts.error("选择 2 至 50 个场景。各场行数合计不超过 100 万行。")
    t = kit.Groups()
    t.setUp()
    try:
        exercise(t, args.scenes, args.rows)
    finally:
        t.doCleanups()

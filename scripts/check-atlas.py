"""Run a disposable, synthetic library through the public API implementation. No team state."""

import argparse
from base64 import b64encode
import csv
from io import StringIO
from pathlib import Path
import sys
import time
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import atlas, atlas_examples as ex, reuse_sandbox, runtime  # noqa: E402


def verify(t, n, use_model):
    def call(op, **payload):
        return atlas.handle(t.s, dict(op=op, project=t.project, **payload))

    call("sample")
    model = 0
    anchors = 0
    queries = [
        ("PRIN_BAL_FEN 字段填报单位是什么", "单位为元"),
        ("贷款本金余额如何排查", "重复除以"),
        ("报告日缺失日终快照怎么处理", "禁止直接以零替代"),
        ("LOAN_NOTE 和 LOAN_DAY 如何关联", "ORG_ID,NOTE_NO"),
        ("LOAN_DAY.NOTE_NO 含义", "借据编号"),
        ("L001 填报标准", "日终未偿本金"),
        ("贷款本金余额豁免条件", ""),
        ("LOAN_NOTE.PRIN_BAL_FEN 业务定义", ""),
        ("不存在的表 ZZZZ_LOAN_DAY", ""),
        ("跨境支付申报编号", ""),
    ]
    for i, (q, phrase) in enumerate(queries):
        res = call("ask", q=q, model=use_model and i < 3, demo=True)
        model += int(res["agent"]["used"])
        if phrase:
            assert any(phrase in v["quote"] for v in res["items"][:3]), q
        else:
            assert not res["items"], q
        for item in res["items"]:
            p = call("page", id=item["doc"], n=item["n"])
            line = p["text"].split("\n")[item["line"] - 1]
            assert p["sha"] == item["sha"] and line[item["offset"] :][:360] == item["quote"]
            anchors += 1
    assert model == (3 if use_model else 0)
    with ZipFile(call("export", demo=True, confirmed=True).stream) as wiki:
        assert not wiki.testzip()
        print(
            f"queries {len(queries)}, model {model}, evidence {anchors}, wiki files {len(wiki.namelist())}",
            flush=True,
        )
    assert not call("ask", q="贷款本金余额")["items"]
    csvfile = StringIO()
    out = csv.writer(csvfile)
    out.writerow(ex.FIELD)
    for i in range(n):
        out.writerow(
            [
                f"T_CONTRACT_{i // 100:04}",
                f"COL_{i:05}",
                f"合成项目字段{i}",
                "NUMBER(15,2)",
                "否",
                "是",
                "取日终数据",
                f"合成指标编号 M{i:05}",
                "元",
            ]
        )
    payload = csvfile.getvalue().encode("utf-8-sig")
    before = time.monotonic()
    info = call(
        "upload",
        meta={
            "kind": "dictionary",
            "role": "结构化字典",
            "vendor": "合成厂商",
            "system": "合同",
            "title": "压力测试数据字典",
            "release": "压力测试",
        },
        filename="字典.csv",
        data=b64encode(payload).decode(),
    )
    key = info["id"]
    assert not info["demo"]
    doc = call("detail", id=key)["doc"]
    call("publish", id=key, version=doc["version"], stamp=doc["stamp"], note="合成压力测试", confirmed=True)
    ready = time.monotonic()
    wanted = f"COL_{n - 1:05}"
    items = call("ask", q=wanted + " 的业务定义")["items"]
    elapsed = time.monotonic() - ready
    assert items and items[0]["via"] == f"T_CONTRACT_{(n - 1) // 100:04}." + wanted
    r = call("dictionary", id=key, query=wanted)
    assert r["hits"] == 1 and r["fields"][0]["code"] == wanted
    print(
        f"fields {doc['summary']['fields']}, tables {doc['summary']['tables']}, bytes {len(payload)}, build+review {ready - before:.3f}s, ask {elapsed:.3f}s, located {wanted}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", action="store_true")
    parser.add_argument("--fields", type=int, default=2000)
    args = parser.parse_args()
    if not 1 <= args.fields <= 24999:
        parser.error("fields must be between 1 and 24999")
    server = runtime.start() if args.model else None
    try:
        with reuse_sandbox.isolated() as t:
            verify(t, args.fields, args.model)
    finally:
        if server:
            server.terminate()
            server.wait(timeout=10)

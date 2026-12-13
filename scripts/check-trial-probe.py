"""Demonstrate that two independent additions close the observable gaps in a fictional loan book."""

from argparse import ArgumentParser
from hashlib import sha256
import io
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import test_trial_probe as example, test_meeting_trials as trials  # noqa:E402


def inspect(t, d, packet):
    h = packet["header"]
    key = h["id"]
    review = t.run_probe(d, packet)
    with t.op("trialData", t.eng, trialId=key).stream as stream:
        inputs = stream.read()
    with t.op("trialReport", t.eng, trialId=key).stream as stream:
        proof = stream.read()
    with t.op("trialProbeFile", t.eng, **d, trialId=key, token=review["token"]).stream as stream:
        findings = stream.read()
    assert len(trials.read(inputs)) == 5 and len(trials.read(proof)) == 6
    data = trials.read(findings)
    assert h["digest"] in str(data[0]) and review["token"] in str(data[0])
    assert sum(review["counts"].values()) == len(data[1]["rows"]) - 1 == 15
    print("验算第", h["number"], "轮", h["stats"]["passed"], "笔独立预期通过", review["counts"])
    return review, {
        "1-独立样例.xlsx": inputs,
        "2-验算底稿.xlsx": proof,
        "3-模拟错误与补测清单.xlsx": findings,
    }


def main(output):
    t = example.Probe()
    try:
        t.setUp()
        d = t.ready()
        first = t.run_case(d)
        base, raw = inspect(t, d, first)
        second = t.run_case(d, **trials.encode(example.supplemented(first)))
        amended, supp = inspect(t, d, second)
        assert first["data"]["cases"] == second["data"]["cases"][:-2]
        assert first["data"]["inputs"][0] == second["data"]["inputs"][0][:-2]
        assert first["data"]["inputs"][1:] == second["data"]["inputs"][1:]
        assert base["counts"] == dict(hit=12, gap=2, block=1)
        assert amended["counts"] == dict(hit=14, gap=0, block=1)
        assert amended["items"][4]["ids"] == ["A07"] and amended["items"][13]["ids"] == ["A08"]
        assert len(t.op("trialList", t.eng, trialId=second["header"]["id"])["items"]) == 2
        if not output:
            return
        guide = """贷款报送项目 · 验算补测练习

全部为虚构样例。文件供离线研讨。独立样例按演练项目和访谈编号绑定，不可直接导入其他项目。
在自己工作台的需求访谈中载入「多源示例」，核实联合关联和所有字段后预检，载入合成样例并验算，进入「检查样例检出能力」。

1. 第一次验算的 6 笔全部通过。打开第一轮补测清单，查看「未检出」两行，思考原来六笔都没测到什么。
2. 在第二轮的独立样例中对照 A07 和 A08。其余输入和原有预期保持不变。A07 在同一机构下换另一客户且没有对应维表行，A08 缺本金但其他必填值有效。
3. 看第二轮检出证据。若漏掉客户号关联，A07 会误取其他客户的行业和电话。若漏掉余额的必填检查，A08 会从应拦截变为纳入。
4. 两轮都有一项被联调拦截。去掉机构号后，维表客户号不唯一，程序在执行投影前就报错。这一项不计入业务预期检出数。

这里只尝试列明的 15 种单项改动。零个未检出项不能说明程序没有其他错误。确认人、原话、值和审批不得直接沿用。
"""
        files = {"00-先读我.txt": guide.encode("utf-8-sig")}
        for name, part in [("01-原六笔", raw), ("02-补两笔", supp)]:
            files.update({name + "/" + k: v for k, v in part.items()})
        output.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(output, "w", ZIP_DEFLATED) as bundle:
            for k, v in files.items():
                bundle.writestr(k, v)
            bundle.writestr(
                "SHA256SUMS", "\n".join(sha256(v).hexdigest() + "  " + k for k, v in files.items()) + "\n"
            )
        with ZipFile(output) as bundle:
            assert bundle.testzip() is None
            for k in bundle.namelist():
                if k.endswith(".xlsx"):
                    with ZipFile(io.BytesIO(bundle.read(k))) as book:
                        assert book.testzip() is None
        print(output.name, "6 份底稿", output.stat().st_size, "B")
    finally:
        t.doCleanups()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--output", type=Path, help="本地合成演练 ZIP 路径")
    main(parser.parse_args().output)

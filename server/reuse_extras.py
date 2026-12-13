"""Cross-cutting checks for shared regression templates. Inputs here are entirely synthetic."""

from __future__ import annotations
import io
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
from . import deltas, grid_example, materials, report_grids, team
from .reuse_runs import investigation, lookup


def proof(t):
    value = "合同,金额\nA,100"
    ref = t.material("独立底稿.csv", value)
    change = t.file("变更底稿.csv", value.replace("100", "101"))
    with t.s.db() as db:
        doc = materials.get(db, t.project, ref["id"])
    path = materials.verify(t.s, t.project, doc)
    content = path.read_bytes()
    try:
        path.write_bytes(change)
        blocked = False
        try:
            materials.verify(t.s, t.project, doc)
        except ValueError as e:
            blocked = "校验值已变化" in str(e)
    finally:
        path.write_bytes(content)
    t.check(
        "同大小的底稿被改写",
        "拦截",
        "源文件校验",
        "已登记的 100 元在临时副本中变为 101 元。核对原件摘要并还原。",
        {"原件可复核": True, "变更被拦截": True},
        {"原件可复核": materials.verify(t.s, t.project, doc).read_bytes() == content, "变更被拦截": blocked},
    )


def rollup(t):
    _, facts = t.compare("查重", "A,100", "A,90")
    data = "A,01,60,20261130\nA,01,40,20261130"
    bad = lookup(t, facts, "流水重复", data, True)["A"]
    good = lookup(t, facts, "核实流水", data.replace("01,40", "02,40"), True)["A"]
    t.check(
        "分录流水重复",
        "拦截",
        "逐笔标识与汇总",
        "先给两笔分录相同流水号，核实为两笔独立分录后再核对。",
        {"冲突": "流水标识重复", "停用该组": True, "复核后合计（元）": "100"},
        {
            "冲突": bad.get("error"),
            "停用该组": not bad.get("ready") and not bad.get("value"),
            "复核后合计（元）": good.get("value"),
        },
    )


def offset(t):
    _, facts = t.compare("净抵消", "A,0", "A,10")
    r = lookup(t, facts, "入账与冲销", "A,01,10,20261130\nA,02,-10,20261130", True)["A"]
    t.check(
        "净额为零仍保留原笔数",
        "检出",
        "分录汇总",
        "同一报告日先入账 10 元再冲销 10 元。",
        {"笔数": 2, "净额（元）": "0", "绝对发生额（元）": "20"},
        {"笔数": r.get("hits"), "净额（元）": r.get("value"), "绝对发生额（元）": r.get("gross")},
    )


def compound(t):
    _, facts = t.compare("拆因", "A,103", "A,100")
    f = investigation(
        facts, ["系统加工逻辑", "历史报送差错"], ["独立复算", "加工依据", "历史报送"], base="101"
    )
    raw = f["allocations"] = {}
    p = t.inspect(facts, f)["coverage"]["items"]
    remaining = []
    for segment in p:
        amount = segment["target"]
        raw[segment["id"]] = [
            dict(
                anchor=segment["anchor"],
                cause="系统加工逻辑" if amount == "2" else "历史报送差错",
                value=amount,
                receipt="复算凭据 " + amount,
                note="已核实该段差额",
                owner="加工岗" if amount == "2" else "报送岗",
            )
        ]
        remaining.append(t.inspect(facts, f)["coverage"]["remaining"])
    t.check(
        "同一键两段差额",
        "拦截",
        "逐段覆盖",
        "本次 103 元，复算 101 元，原提交 100 元。先说明一段，再说明另外一段。",
        {"两段差额（元）": "1、2", "仅解释一段后待核": 1, "解释两段后待核": 0},
        {
            "两段差额（元）": "、".join(sorted(str(r["target"]) for r in p)),
            "仅解释一段后待核": remaining[0] if remaining else None,
            "解释两段后待核": remaining[1] if len(remaining) > 1 else None,
        },
    )


def key(t):
    rows, _ = t.compare(
        "分列对照",
        "1,23,101\n12,3,99\n1,03,103",
        "12,3,100\n1,23,100\n1,03,100",
        "机构,合同,金额",
        ("机构", "合同"),
    )
    delta = {"/".join(r["key"]): r["delta"] for r in rows}
    t.check(
        "逐列区分业务身份",
        "检出",
        "联合键匹配",
        "机构与合同分别为 1/23、12/3、1/03，打乱行序并保留前导零。",
        {"1/23（元）": "1", "12/3（元）": "-1", "1/03（元）": "3"},
        {v + "（元）": delta.get(v) for v in ("1/23", "12/3", "1/03")},
    )


def variant(xml):
    out = io.BytesIO()
    with ZipFile(io.BytesIO(grid_example.example(1))) as original, ZipFile(out, "w") as book:
        for name in original.namelist():
            data = original.read(name)
            if name == "xl/worksheets/sheet1.xml":
                data = re.sub(rb'(<row r="6"[^>]*>.*?)</row>', rb'\1<c r="D6">' + xml + b"</c></row>", data)
            book.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    return out.getvalue()


def grid(t):
    p = dict(
        name="指标核对",
        date="2026-09-30",
        org="0017",
        currency="CNY",
        report="EX01",
        units=dict(left="元", right="万元"),
        scheme="历史报送",
        layouts={},
    )
    for k, n in zip(("left", "right"), (1, 0), strict=True):
        p[k] = t.material(("本次" if n else "基准") + ".xlsx", grid_example.example(n)) | dict(sheet="余额表")
        view = report_grids.inspect(t.s, t.project, dict(source=p[k]))
        p["layouts"][k] = view["options"][0]["layout"]

    def preview():
        return report_grids._preflight(t.s, t.project, dict(plan=p))[0]

    first = preview()
    spot = next((v for v in first["sample"] if v["row"] == "02" and v["col"] == "A"), {})
    t.check(
        "报表行列换位",
        "检出",
        "按行列编码认格",
        "两张报表轴向不同，追溯个人贷款期末数，合计与明细分开核对。",
        {"换位格数": 10, "本次位置": "C7", "基准位置": "D7", "空白格": 1},
        {
            "换位格数": first["summary"]["moved"],
            "本次位置": spot.get("left", {}).get("addr"),
            "基准位置": spot.get("right", {}).get("addr"),
            "空白格": first["sources"]["left"]["empty"],
        },
    )
    p["left"] = t.material("填零.xlsx", variant(b"<v>0</v>")) | dict(sheet="余额表")
    filled = report_grids.inspect(t.s, t.project, dict(source=p["left"]))
    raw = filled["rows"][5][3]
    blocked = False
    try:
        p["left"] = t.material("公式.xlsx", variant(b"<f>1-1</f><v>0</v>")) | dict(sheet="余额表")
        report_grids.inspect(t.s, t.project, dict(source=p["left"]))
    except ValueError as e:
        blocked = "公式" in str(e)
    t.check(
        "空值、零值与公式",
        "拦截",
        "逐格取值检查",
        "D6 从空白改为显式零，再换为带缓存值的公式。公式应停下核实。",
        {"填零后空白格": 0, "零值": "0", "公式被拦截": True},
        {
            "填零后空白格": sum(not v.strip() for r in filled["rows"][5:10] for v in r[2:4]),
            "零值": raw,
            "公式被拦截": blocked,
        },
    )


def send(t, facts, form):
    def op(mode, user, **args):
        return deltas.handle(
            t.s, dict(project=t.project, actor=user.name, op=mode, confirmed=True) | args, user
        )

    author = team.Principal("author", "合成编制人", False, {t.project: "owner"})
    checker = team.Principal("reviewer", "合成复核人", False, {t.project: "reviewer"})
    body = dict(
        run=facts["run"]["id"],
        keys=[r["k"] for r in facts["items"]],
        view="results",
        stamp=facts["stamp"],
        form=form,
    )
    proof = op("preview", author, **body)
    row = op("submit", author, **body, proof=proof["digest"])

    def sign(mode, result, by_author=False, **extra):
        return op(
            mode,
            author if by_author else checker,
            id=result["id"],
            version=result["current"],
            digest=result["digest"],
            note="已核实凭据",
            **extra,
        )

    return row, sign


def mandatory(t):
    _, facts = t.compare("复核授权", "A,100", "A,98")
    form = investigation(
        facts, ["人工调整"], ["独立复算", "历史报送", "调整记录", "审批凭证"], base="100", before="100"
    )
    form.update(adjustment="合成报送岗调整 2 元", risk="审批可核对", approval="合成审批单")
    row, sign = send(t, facts, form)
    denied = False
    try:
        sign("approve", row, True, receipt="合成核查单")
    except team.Denied as e:
        denied = "未参与撰写" in str(e)
    approved = sign("approve", row, receipt="合成核查单")
    paused = False
    try:
        sign("verify", approved, receipt="合成核查单")
    except ValueError as e:
        paused = "复测" in str(e)
    t.check(
        "换人复核并核实复测",
        "拦截",
        "团队模式双人复核",
        "独立身份核实审批，复测前不能完成验证。",
        {"编制人自批被拒": True, "独立复核后": "待验证", "未复测拦截": True},
        {"编制人自批被拒": denied, "独立复核后": approved["state"], "未复测拦截": paused},
    )


def replacement(t):
    rows, facts = t.compare("原报送", "A,100", "A,97")
    form = investigation(facts, ["历史报送差错"], ["独立复算", "历史报送"], base="100")
    form["route"] = "更正基准复测"
    row, sign = send(t, facts, form)
    approved = sign("approve", row)
    blocked = False
    try:
        sign("verify", approved, retest="demo")
    except ValueError as e:
        blocked = "更正凭证" in str(e)
    clean, _ = t.compare("更正", "A,100", "A,100")
    t.check(
        "留存两份基准",
        "拦截",
        "更正复测核实",
        "未登记更正凭证，不得以另一个批次代替原报送。另核对单独更正后的效果。",
        {"凭证缺失拦截": True, "原报送差异（元）": "3", "另比新基准差异": 0},
        {"凭证缺失拦截": blocked, "原报送差异（元）": rows[0]["delta"], "另比新基准差异": len(clean)},
    )

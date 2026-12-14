"""Synthetic customer principal across three loan systems. No client or vendor specifications."""

from __future__ import annotations

import csv
import io
import zipfile

from . import blueprint, compose_contract as c, mapping_excel

DAY = "2026-11-30"
ID = "JOINT"
JOIN = "org_id,client_id,report_day,ccy"
FK = "unit,customer_id,as_of,currency"
SOURCE = [
    ("BASE", "统一授信", "CUSTOMER_SCOPE", "主表"),
    ("PROFILE", "客户主数据", "CLIENT", "属性"),
    ("CREDIT", "信贷系统", "LOAN", "明细"),
    ("SMALL", "小微贷系统", "LOAN", "明细"),
    ("ONLINE", "网贷系统", "LOAN", "明细"),
]
F = [
    ("F01", "org_id", "机构号", "VARCHAR(8)", "Y", "org_id"),
    ("F02", "customer", "客户号", "VARCHAR(18)", "Y", "client_id"),
    ("F03", "as_of", "报送日", "DATE", "Y", "report_day"),
    ("F04", "ccy", "币种", "VARCHAR(3)", "Y", "ccy"),
    ("F05", "credit_class", "授信类别", "VARCHAR(12)", "N", "category"),
    ("F06", "segment", "客户类型", "VARCHAR(16)", "N", "client_type"),
    ("F07", "principal", "未偿本金（元）", "DECIMAL(22,2)", "N", ""),
    ("F08", "loan_count", "借据笔数", "INTEGER", "N", ""),
]
COLUMNS = [
    ["org_id", "client_id", "report_day", "ccy", "category"],
    ["org_id", "client_id", "client_type", "valid_day"],
    *[FK.split(",") + ["loan_no", col] for col in ("principal_fen", "principal_yuan", "unpaid_wan")],
]
LABELS = [
    ("机构号", "客户号", "报送日", "币种", "授信类别"),
    ("机构号", "客户号", "客户类型", "有效日"),
    *[("机构", "客户号", "报送日", "币种", "借据号", f"本金（{unit}）") for unit in ("分", "元", "万元")],
]
K = ["VARCHAR(8)", "VARCHAR(18)", "DATE", "VARCHAR(3)"]
TYPES = [
    K + ["VARCHAR(12)"],
    K[:2] + ["VARCHAR(16)", "DATE"],
    *[K + ["VARCHAR(24)", kind] for kind in ("INTEGER", "DECIMAL(20,2)", "DECIMAL(20,6)")],
]


def workbook():
    data = blueprint.empty()
    data[c.LANES] = [c.LAYOUT[c.LANES].split()]
    data[c.TERMS] = [c.LAYOUT[c.TERMS].split()]
    data["目标表目录"].append(["C01", "RPT_CUSTOMER_LOAN", "分客户贷款本金", "融资", "业务组"])
    data["取数场景"].append([ID, "C01", "同日分机构、客户和币种合计", "report_day = :date", "贷款岗"])
    for fid, name, label, typ, key, col in F:
        data["目标字段"].append(["C01", fid, name, label, typ, key, "Y"])
        selected = SOURCE[1 if fid == "F06" else 0]
        source = [*selected[1:3], col, "直取"] if col else ["", "", "", c.COMPOSE]
        data["字段映射"].append([ID, fid, *source, *[""] * 6, "访谈稿 A01，字段 " + fid])
    for i, (alias, system, table, role) in enumerate(SOURCE):
        params = [""] * 7
        if i == 1:
            params = ["org_id,client_id", "org_id,client_id", "", "valid_day = :date", "拒绝", "登记", ""]
        elif i > 1:
            params = [JOIN, FK, "unit,loan_no,as_of,currency", "as_of = :date", "按零", "拒绝", "全行借据"]
            col = COLUMNS[i][-1]
            unit = ("分", "元", "万元")[i - 2]
            data[c.TERMS].extend(
                [
                    [ID, "F07", alias, col, "求和", "加", unit, "元", "A03 未偿本金，不含应收利息"],
                    [ID, "F08", alias, "", "计数", "加", "笔", "笔", "A04 一笔借据计算一次"],
                ]
            )
        data[c.LANES].append(
            [
                ID,
                alias,
                system,
                table,
                role,
                *params,
                "A02 按日快照。借据号跨渠道统一，确认该路无借据才按零。",
            ]
        )
        for col, name, kind in zip(COLUMNS[i], LABELS[i], TYPES[i], strict=True):
            data["源字段目录"].append([system, table, col, name, kind, system + "演练表"])
    data["填写说明"].extend(
        [
            [
                c.LANES,
                "按场区分主表、属性、明细。主表过滤条件在取数场景中填写。角色、未命中和选外策略需业务确认。",
            ],
            [
                c.TERMS,
                "字段映射的加工逻辑填写组合取值，清空对应的单一来源。主表或属性按单值，明细先按键独立求和或计数。",
            ],
            [
                "跨源防重组",
                "组内采用相同语义及顺序的稳定业务键，不使用各系统自行编号的流水键。缺行按零需单独确认，空金额仍拦截。",
            ],
        ]
    )
    return dict(name="三路贷款本金合计.xlsx", sheets=blueprint.sheets(data))


def samples():
    a = ["001", "0001", DAY, "CNY"]
    b = ["001", "0002", DAY, "CNY"]
    d = ["001", "0001", DAY, "USD"]
    z = ["001", "0003", DAY, "CNY"]
    return [
        [
            a + ["小企业"],
            b + ["零售"],
            d + ["小企业"],
            z + ["零售"],
            ["001", "0005", "2026-10-31", "CNY", "零售"],
        ],
        [
            ["001", "0001", "企业", DAY],
            ["001", "0002", "个人", DAY],
            ["001", "0003", "个人", DAY],
            ["001", "0001", "旧分类", "2026-10-31"],
            ["001", "0004", "个人", DAY],
        ],
        [a + ["K01", "10101"], a + ["K02", "20202"], b + ["K07", "70560"], d + ["K08", "6015"]],
        [a + ["K03", "1000.77"], a + ["K04", "258.20"], ["001", "0001", "2026-10-31", "CNY", "OLD", "80"]],
        [a + ["K05", "0.025001"], a + ["K06", "0.018999"], b + ["K09", "0.100001"]],
    ]


def csv_bytes(rows):
    fp = io.StringIO(newline="")
    csv.writer(fp, quoting=csv.QUOTE_ALL).writerows(rows)
    return fp.getvalue().encode("utf-8-sig")


def inputs():
    return [csv_bytes([c, *data]) for c, data in zip(COLUMNS, samples(), strict=True)]


def conflicting():
    rows = samples()[-1]
    rows[0][-2] = "K01"
    return csv_bytes([COLUMNS[-1], *rows])


def package():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("00-操作说明.txt", HELP.encode("utf-8-sig"))
        z.writestr("01-三路贷款本金合计.xlsx", mapping_excel.write_workbook(workbook()["sheets"]))
        for i, (s, raw) in enumerate(zip(SOURCE, inputs(), strict=True), 2):
            z.writestr(f"{i:02}-{s[0]}-{s[1]}.csv", raw)
        z.writestr("07-ONLINE-跨系统重号.csv", conflicting())
    return out.getvalue()


HELP = """组合取数与本金核对练习（全部为合成数据，无真实客户和制度）
1. 新建独立的空白项目。在 ETL 开发导入 01 并保存工作簿。保留账号、机构号前导零。
2. 核对后两张表。取数来源中的主表指定应报客户，属性补充同日客户分类，三路 LOAN 分别提供分、元、万元。流水键按机构、借据、日期和币种防重。只有业务明确没有该渠道借据时才允许按零。
3. 在源表联调选择 2026-11-30，按代号依次绑定 02 至 06，核对列名后执行。每路过滤后再汇总，不将三路明细直接逐行关联。
4. 结果共四笔。0001 人民币，303.03 + 1,258.97 + 440.00 = 2,002.00 元，共六笔借据；0002 人民币 1,705.61 元，两笔；0001 美元 60.15，一笔；0003 人民币 0.00，零笔。客户主数据有一条选外记录，单独登记。
5. 改用 07 替换网贷系统 06 后联调，K01 跨系统重复应被拦截。不能用删除来源行、把无效金额置零等方法消除异常。
"""


def stress_rows(i, n):
    for j in range(n):
        account = f"{j:010d}"
        prefix = ["001", account, DAY, "CNY"]
        if not i:
            yield [*prefix, "小企业"]
        elif i == 1:
            yield ["001", account, "企业", DAY]
        else:
            # Each customer has 2, 3 and 4 loans. Direct detail joins would yield 24 rows.
            amounts = {
                2: ["10101", "20202"],
                3: ["1000.77", "258.20", "1.33"],
                4: ["0.025001", "0.018999", "0.000321", "0.000001"],
            }
            for k, value in enumerate(amounts[i]):
                yield [*prefix, f"{account}-{i}-{k}", value]

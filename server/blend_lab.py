"""Synthetic intake from a completely blank target and five approved dictionary files."""

from __future__ import annotations

from . import compose_practice as loan, mapping_excel, blueprint

BASE = "P1"
SCOPE = "统一授信"
NAMES = ["应报客户清单", "客户主数据", "对公贷款借据明细", "小微贷款借据明细", "网贷借据明细"]
HEAD = ["table", "field", "type", "name", "nullable", "pk", "table_label"]


def interface():
    data = blueprint.empty()
    data["目标表目录"].append(["C01", "RPT_CUSTOMER_LOAN", "分客户贷款本金", "融资", "业务组"])
    data["取数场景"].append([BASE, "C01", "月末应报客户余额", "", "贷款岗"])
    for fid, name, label, typ, key, _ in loan.F:
        data["目标字段"].append(["C01", fid, name, label, typ, key, "Y"])
        data["字段映射"].append([BASE, fid])
    return dict(name="客户贷款报送接口.xlsx", sheets=blueprint.sheets(data))


def dictionary(i, ambiguous=False):
    _, _, physical, _ = loan.SOURCE[i]
    rows = []
    for n, (f, label, typ) in enumerate(zip(loan.COLUMNS[i], loan.LABELS[i], loan.TYPES[i], strict=True)):
        is_key = n < 4 if not i else n < 2 if i == 1 else n in {0, 2, 3, 4}
        if i > 1:
            if n == 0:
                label = "机构号"
            if n == 5:
                label = "未偿本金" + label[2:]
        rows.append([physical, f, typ, label, "N", "Y" if is_key else "N", NAMES[i]])
    if ambiguous:
        rows.append([physical, "loan_fen", "INTEGER", "未偿本金（分）", "N", "N", NAMES[i]])
    return rows


def files():
    for i, (_, system, *_) in enumerate(loan.SOURCE):
        yield system, loan.csv_bytes([HEAD, *dictionary(i)])


def combined():
    rows = [["system", *HEAD]]
    for i, (_, system, *_) in enumerate(loan.SOURCE):
        rows.extend([system, *v] for v in dictionary(i))
    return loan.csv_bytes(rows)


def workbook():
    return mapping_excel.write_workbook(
        [
            dict(name=system, headerRow=1, rows=[HEAD, *dictionary(i)])
            for i, (_, system, *_) in enumerate(loan.SOURCE)
        ]
    )


def package():
    from io import BytesIO
    from zipfile import ZIP_DEFLATED, ZipFile

    out = BytesIO()
    with ZipFile(out, "w", compression=ZIP_DEFLATED) as z:
        z.writestr("01-" + interface()["name"], mapping_excel.write_workbook(interface()["sheets"]))
        z.writestr("02-五系统数据字典.xlsx", workbook())
        z.writestr("备选合并字典.csv", combined())
        for system, data in files():
            z.writestr("备选字典CSV/" + system + ".csv", data)
        for (_, system, *_), data in zip(loan.SOURCE, loan.inputs(), strict=True):
            z.writestr("03-快照/" + system + ".csv", data)
        z.writestr("04-反例/网贷系统.csv", loan.conflicting())
        z.writestr("00-合成访谈记录.txt", MINUTES.encode("utf-8-sig"))
    return out.getvalue()


MINUTES = """演练访谈 A-11　2026 年 11 月末客户贷款本金
本材料完全合成，供核对系统功能。接口只有目标字段。02 为一本五页的字典，也可改用备选合并字典按系统列拆分，或批选五份 CSV，三选一。03 是同日联调材料，04 用于反例。
A-11.1　应报范围为统一授信系统报告日客户清单，一行对应一个机构、客户、日期、币种。授信类别来自该清单。客户分类按机构和客户号关联客户主数据的当日有效快照，缺少分类应阻断，清单外的客户可登记但不报送。
A-11.2　本金不含利息。信贷系统以分、小微贷系统以元、网贷系统以万元提供未偿本金，均按报送日取数。每路按四列应报粒度独立汇总，折为元后相加。未命中代表该路无借据，按零处理。有借据但无本金应拦截。清单外明细一律拒绝。
A-11.3　每笔唯一借据计一笔，三路笔数相加。三系统共用机构、报送日、币种、借据号编号，跨来源重复应停报，待核实后重跑。
复算底稿　2026-11-30，001 机构。0001 客户人民币 2002.00 元 6 笔，美元 60.15 元 1 笔。0002 人民币 1705.61 元 2 笔。0003 人民币为零元零笔。
"""

"""Optional, deterministic dictionary expansion for the offline Mapping laboratory.

Each lane starts with the original metadata and adds unrelated synthetic
source tables only. Never train on, transform, or query reference values here.
"""

from server.agent_scoring import signature

LEVELS = {"plus180": 180, "plus900": 900, "plus4500": 4500}
TOPICS = [
    ("bill", "票据", "bill_no:票号 drawee:付款人名称 drawer:出票人名称 disc_date:贴现日期"),
    ("supply", "供应链融资", "contract_no:合同编号 supplier:供应商编号 invoice_id:发票号码 due_date:到期日"),
    ("card", "信用卡", "credit_limit:授信额度 cust_no:客户编号 card_no:卡号 repay_day:还款日"),
    ("bond", "债券", "bond_id:债券代码 issuer_id:发行人编号 denomination:面额 issue_date:发行日期"),
    ("retail", "个人消费信贷", "loan_no:借据号 principal:贷款余额 cust_no:借款人编号 start_date:贷款发放日"),
    ("payout", "支付结算", "ref_no:交易流水号 txn_amt:交易金额 dr_acct:付款账号 cr_acct:收款账号"),
    ("forex", "结售汇", "biz_no:业务编号 rate:汇率 trade_date:交易日期 ccy:币种"),
    ("deposit", "定期存款", "product_no:产品编号 balance:账户余额 cust_no:客户编号 maturity:到期日期"),
    ("security", "担保", "guar_id:担保人编号 contract_no:合同编号 guar_type:担保方式 value:担保金额"),
    ("custody", "资产托管", "asset_no:资产编号 amount:余额 risk_level:风险等级 mgr_id:管理人编号"),
    ("clearing", "跨行清算", "batch_no:批次号 settle_no:清算流水号 settle_amt:清算金额 dr_cr:借贷标志"),
    ("lease", "融资租赁", "contract_id:合同号 lease_no:租赁物编号 interest:应收利息 arrears:逾期余额"),
]
COMMON = "serial_no:业务流水号 data_date:数据日期 org_code:机构号 account_no:账号 client_id:客户号 currency:币种代码 amount_cny:人民币金额 status:状态 open_date:开户日期 create_time:创建时间 update_time:更新时间"
PLACES = ["总行", "分行", "子公司", "境外机构", "异地分中心"]
ACTIVITIES = ["签约明细", "审核流水", "核算记录", "调账凭证", "撤销清单"]


def generate(n):
    out = []
    for code, zh, specific in TOPICS:
        for z in range(n):
            for j, item in enumerate((COMMON + " " + specific).split()):
                key, title = item.split(":")
                dtype = "VARCHAR(32)"
                if key.endswith("_date"):
                    dtype = "DATE"
                elif title.endswith(("金额", "利息", "面额", "余额")):
                    dtype = "DECIMAL(18,2)"
                out.append(
                    dict(
                        system="syn_" + code,
                        table=f"{code}_{z:02d}",
                        label=PLACES[z // len(ACTIVITIES)] + zh + ACTIVITIES[z % len(ACTIVITIES)],
                        field=key,
                        name=title,
                        type=dtype,
                        required="Y" if j == 0 else "",
                        key="Y" if j == 0 else "",
                        domain="",
                    )
                )

    return out


SYSTEMS = frozenset("syn_" + code for code, *_ in TOPICS)


def expand(doc, mode):
    originals = doc["sources"]
    if len(originals) + LEVELS[mode] > 100_000:
        raise ValueError("扩库后最多 10 万个源字段。请缩小字典或去掉 --expand-sources")
    if any(r["system"].casefold() in SYSTEMS for r in originals):
        raise ValueError("合成系统代号与项目来源重名，请去掉 --expand-sources")
    extra = generate(LEVELS[mode] // 180)
    if len(extra) != LEVELS[mode]:
        raise ValueError("合成字典与声明的规模不符")
    fields = sorted(originals + extra, key=lambda r: (r["system"], r["table"], r["field"]))
    return dict(targets=doc["targets"], sources=fields)


def change(before, after):
    """Compare fixed reference slots. Pure reordering of branches is not a new mapping."""
    if (before["group"], before["fid"]) != (after["group"], after["fid"]):
        raise ValueError("扩库结果的场景或字段未对齐")
    if bool(before["branch"]) != bool(after["branch"]):
        return "新增覆盖" if after["branch"] else "丢失分支"
    if before["main"] != after["main"]:
        return "主表变化"
    if signature(before["pred"]) != signature(after["pred"]):
        return "来源或取法变化"
    return ""


def synthetic(row):
    return any(r[0].casefold() in SYSTEMS for r in row["pred"].get("refs", []))


def assess(original, results):
    """Compare already scored rows. Never feed alignment or reference values into a predictor."""
    for code, item in results.items():
        changed = selected = direct = 0
        for a, b in zip(original[code]["audit"], item["audit"], strict=True):
            if any(ref[0].casefold() in SYSTEMS for ref in b["ref"]["refs"]):
                raise ValueError("参考答案与合成系统代号冲突，不能计分。请去掉 --expand-sources")
            b["change"] = change(a, b)
            b["synthetic"] = synthetic(b)
            if b["ref"]["present"]:
                changed += bool(b["change"])
                selected += b["synthetic"]
                direct += b["synthetic"] and b["score"] and b["ref"]["kind"] == "直取"
        item["stats"]["changed"] = changed
        item["stats"]["synthetic"] = selected
        item["stats"]["synthetic_direct"] = direct

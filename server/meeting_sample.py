"""Fictitious interview used to exercise the complete, reviewable workflow."""


def sample(version, day):
    return dict(
        version=version,
        title="贷款余额取数访谈 · 合成练习",
        day=day,
        owner="业务甲",
        participants="业务甲、数据乙、实施丙",
        scene="",
        table=dict(
            table="RPT_LOAN_TRACE",
            label="贷款余额明细",
            domain="信贷",
            sceneName="自营贷款 · 月末存量",
            fields=[
                ["LOAN_ID", "借据编号", "VARCHAR(32)", "Y", "Y"],
                ["ORG_NO", "机构号", "VARCHAR(12)", "N", "Y"],
                ["BALANCE", "本金余额（元）", "DECIMAL(18,2)", "N", "Y"],
                ["CCY", "币种", "VARCHAR(3)", "N", "Y"],
                ["AS_OF", "数据日期", "DATE", "N", "Y"],
                ["OFFBOOK", "线下调整额", "DECIMAL(18,2)", "N", "N"],
            ],
        ),
        source=dict(
            asset="",
            system="示例信贷系统",
            table="ODS_LOAN",
            columns=[
                ["NOTE_NO", "借据编号", "VARCHAR(32)", "N", "Y"],
                ["BRANCH_ID", "机构号", "VARCHAR(12)", "N", "N"],
                ["PRIN_FEN", "本金余额（分）", "DECIMAL(18,0)", "N", "N"],
                ["CURRENCY", "币种", "VARCHAR(3)", "N", "N"],
                ["LEDGER_DAY", "账务日期", "DATE", "N", "N"],
                ["BUSINESS_TYPE", "业务类别", "VARCHAR(8)", "N", "N"],
                ["MANUAL_AMT", "线下调整额", "DECIMAL(18,2)", "Y", "N"],
            ],
        ),
        text="""记录粒度：一个报告日内，每笔借据一条，借据编号唯一。
统计范围：纳入自营在账贷款，不含委托贷款。
取数时点：按报告日当日日终快照。
过滤条件：LEDGER_DAY = :date AND BUSINESS_TYPE = 'SELF'
缺失与例外：必填项为空进入异常清单，线下调整由业务复核后补录，不用零替代。
核验方法：以两笔自营借据和一笔委托借据复算，核对笔数与本金合计。
业务甲：借据编号取自 ODS_LOAN.NOTE_NO，原样报送。
机构号取自 BRANCH_ID，去掉首尾空格。
本金余额（元）取自 PRIN_FEN，按分转元。
币种取自 CURRENCY，转大写。
数据日期使用报告日。
线下调整额来自手工台账，是否已入库待确认。""",
    )

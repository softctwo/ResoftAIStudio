"""Reconcile dispatched exceptions against their immutable issue cohort, including moved units."""

from __future__ import annotations

import json
import re
from . import quality_evidence as evidence, quality_cases, interview_form

LIMIT = 2500
SCOPE = re.compile(
    r"机构|部门|支行|分行|组织|条线|账套|业务域|来源系统|系统名|地区|分部|网点|^org|branch|dept|institution|department|unit_code",
    re.I,
)
PRIVATE = re.compile(
    r"身份证|证件|账户|账号|电话|手机|银行[卡号]|客户|合同|借据|密码|口令|姓名|邮箱|地址|证照|账号|证书|卡号|客户号|证件号|合同号|[Pp]assword|secret|credential|token|e[-_]?mail|phone|card|account|contract|client|customer|mobile|addr|cust_no|acct",
    re.I,
)


def latest(db, project, run_id, *, current=False):
    from . import quality

    target = quality._get(db, project, run_id)
    if target["state"] != "ready" or json.loads(target["config"])["plan"]["kind"] not in (
        "test",
        "compliance",
    ):
        raise ValueError("请选择已完成的单表测试或合规校验")
    recent = quality_cases.newest(db, target)
    if target["id"] != recent:
        if current:
            raise ValueError("请从最新一轮刷新整改清单")
        target = quality._get(db, project, recent)
        if target["state"] != "ready":
            raise ValueError("新一轮测试进行中，完成后再核实整改范围")
    return target


def dimensions(cfg):
    cols = [
        k
        for k in cfg["headers"]
        if (k not in cfg["plan"]["keys"] or SCOPE.search(k)) and not PRIVATE.search(k)
    ]
    return sorted(cols, key=lambda c: not SCOPE.search(c))


def dimension(cfg, key):
    if not key:
        return "''"
    if key not in cfg["headers"]:
        raise ValueError("分组字段不在本轮表头")
    return f"json_extract(r.raw, '$[{cfg['headers'].index(key)}]')"


def unit_name(raw):
    # Preserve leading zeroes and spaces, never collapse real codes into a missing-value bucket.
    if not isinstance(raw, str) or len(raw) > 100 or raw and not raw.isprintable():
        raise ValueError("分组值须为 100 字以内的单行机构或部门标识")
    if re.search(r"@|(?<!\d)\d{11,}(?!\d)|https?://", raw, re.I):
        raise ValueError("分组字段含疑似个人标识或链接，请改用机构或业务部门代码")
    return raw


def code(rule, unit):
    return interview_form.digest([rule, unit])[:24]


def groups(service, run, field):
    cfg = json.loads(run["config"])
    if field and field not in dimensions(cfg):
        raise ValueError("请按机构或部门列分组，避免以个人信息、业务键或明细编号分派")
    col = dimension(cfg, field)
    result = {}
    with evidence.evidence(service, run) as db:
        query = f"""SELECT h.rule,{col} unit,COUNT(*) n,min(h.line) first_line,
           SUM(r.k IS NULL) unknown,SUM(h.change='复发') recurrence,SUM(h.change='新增') added
          FROM hits h JOIN records r ON h.line=r.line
          GROUP BY h.rule,2 ORDER BY n DESC,h.rule,2 LIMIT ?"""
        for r in db.execute(query, (LIMIT + 1,)):
            if len(result) == LIMIT:
                raise ValueError(f"分组超过 {LIMIT} 组，请改用责任部门或上级机构")
            unit = unit_name(r["unit"])
            key = code(r["rule"], unit)
            if key in result:
                raise ValueError("分组标识冲突，请更换分组字段")
            result[key] = dict(
                rule=r["rule"],
                unit=unit,
                count=r["n"],
                unknown=r["unknown"],
                first=r["first_line"],
                recurrence=r["recurrence"],
                added=r["added"],
            )
    if sum(v["count"] for v in result.values()) != json.loads(run["summary"])["issues"]:
        raise ValueError("异常分组笔数与测试底稿不符")
    return result


def rows(service, run, field, item, body):
    page = body.get("page", 1)
    if type(page) is not int or not 1 <= page <= 50000:
        raise ValueError("异常明细页码无效")
    size = 25
    name = dimension(json.loads(run["config"]), field)
    with evidence.evidence(service, run) as db:
        params = (item["rule"], item["unit"])
        query = f" FROM hits h JOIN records r ON r.line=h.line WHERE h.rule=? AND {name}=?"
        total = db.execute("SELECT COUNT(*)" + query, params).fetchone()[0]
        found = db.execute(
            "SELECT h.rowid AS hit,h.line,h.actual,h.change,h.reason,r.k AS identity"
            + query
            + " ORDER BY h.line LIMIT ? OFFSET ?",
            (*params, size, (page - 1) * size),
        )
        return dict(total=total, page=page, size=size, items=[dict(row) for row in found])

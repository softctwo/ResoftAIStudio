"""Project-private review queue and aggregate product signals."""

from __future__ import annotations

import json
import re
import time
from uuid import uuid4

from . import knowledge, knowledge_screen, product, operations
from .reconciliation import TIPS, required
from .workbench import checked, NAMES

PROPOSALS = {
    "主键重复": (
        "复合主键唯一性检查",
        "装载后同一业务主键出现多条记录。",
        "补充关联基数和装载幂等性检查，列出每个重复键对应的全部源行。",
        "重复键不参与一对一金额比较，重复记录均可定位，去重后复测不再命中。",
    ),
    "疑似单位偏差": (
        "金额单位转换校验",
        "两侧金额在单位换算后仍存在固定倍数差异。",
        "在字段映射中显式登记原始与目标单位，检查转换比例和重复换算。",
        "使用同一组分、元、万元样例验证，转换结果精确一致且错误样例可定位。",
    ),
    "金额差异": (
        "金额差异逐笔追溯",
        "汇总结果与业务明细的差异无法直接定位。",
        "保留计算前后值、映射版本、原始行和汇总维度，按绝对差额排序。",
        "正负差额相互抵销时仍可下钻到全部异常记录。",
    ),
    "汇总不平": (
        "报送分组与明细双向核对",
        "分组笔数或金额不一致，单看报表难以核实。",
        "统一机构、日期、币种和金额单位。支持从汇总组联查明细与异常规则。",
        "汇总差异可下钻，细项逐笔相加与分组结果一致，跨日期及币种时提示复核。",
    ),
    "符号相反": (
        "借贷方向和冲销场景校验",
        "同一业务键金额绝对值一致，符号相反。",
        "标记冲销、借贷方向和源账符号，仅在口径明确时进行转换。",
        "正负方向异常单独标记，修复后保留前后版本对照。",
    ),
    "基准缺失": (
        "新出现记录的范围复核",
        "初始化数据中出现基准侧没有的记录。",
        "对照取数范围、纳入条件和业务主键，保留新增与历史漏报两类人工判断。",
        "单侧记录不会被当作零值；复测移除时仍保留确认记录。",
    ),
    "本次缺失": (
        "历史记录漏取定位",
        "历史基准中存在本次未取到的记录。",
        "逐项排查数据分区、机构过滤、关联条件和编码变化。",
        "定位所有未取到的键值并显示基准行，复测时记录恢复情况。",
    ),
}
DEFAULTS = {
    "产品问题": (
        "异常场景回归检查",
        "相同操作在特定输入下未达到预期结果。",
        "补充最小复现条件、期望行为和失败提示，将该场景纳入产品回归集。",
        "使用去标识的正常与异常样例验证，记录受影响版本和回归结论。",
    ),
    "口径问题": (
        "报送口径变更追溯",
        "报送口径调整后，取数和校验规则可能不同步。",
        "关联制度版本、适用范围、字段转换和规则依据，核对生效日期。",
        "核对新旧口径、边界日期和影响清单，并由业务人员确认。",
    ),
    "实施问题": (
        "实施步骤可重复验证",
        "数据接入与执行环境存在差异，需保留可复现步骤。",
        "记录前置条件和可重复执行步骤，在独立沙箱回放并验证失败处理。",
        "重复执行的输出一致，失败可定位，恢复步骤可验证。",
    ),
    "数据问题": (
        "异常数据定位与复测",
        "测试数据未通过质量检查，需明确影响范围和来源。",
        "按业务键和原始行回查数据质量规则，核实字段取值及上游处理逻辑。",
        "保留失败样例和修复后同一批次复测证据，核对结果符合已确认口径。",
    ),
}


def extract(db, project, body):
    ticket = checked(body.get("ticket", ""), 50)
    kind = checked(body.get("kind"), 20)
    if kind not in ("产品需求", "解决方案"):
        raise ValueError("请选择解决方案或产品需求")
    info = db.execute(
        """SELECT c.content,t.kind,b.reason FROM cases c LEFT JOIN tasks t
         ON t.id=json_extract(c.content,'$.task') AND t.project=c.project
         LEFT JOIN batch_issues b ON b.ticket=c.id WHERE c.id=? AND c.project=?""",
        (ticket, project),
    ).fetchone()
    if not info:
        raise ValueError("来源问题不存在")
    category = json.loads(info["content"])["category"]
    reason = info["reason"]
    title, context, solution, acceptance = PROPOSALS.get(reason, DEFAULTS.get(category, DEFAULTS["数据问题"]))
    if reason in TIPS and reason not in PROPOSALS:
        title = reason + "的定位与复测"
        solution = TIPS[reason]
    area = "交付批次" if reason else NAMES.get(info["kind"], "报送实施")
    return dict(
        kind=kind,
        title=title,
        area=area,
        context=context,
        solution=solution,
        acceptance=acceptance,
        status="待评估" if kind == "产品需求" else "已发布",
    )


def related(db, body):
    # Compare only the draft wording with previously approved, shared content.
    def terms(value):
        vals = re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]+", value.lower())
        return set(
            x
            for v in vals
            for x in ([v] if v.isascii() or len(v) < 3 else [v[i : i + 2] for i in range(len(v) - 1)])
        )

    src = terms(checked(body.get("title", ""), 100) + " " + checked(body.get("area", ""), 60))
    info = []
    if not src:
        return []
    kind = body.get("kind")
    for r in db.execute("SELECT id,version,content FROM knowledge"):
        d = json.loads(r["content"])
        if d["kind"] != kind or r["id"] == body.get("id"):
            continue
        target = terms(d["title"] + " " + d["area"])
        shared = src & target
        score = len(shared) / max(1, len(src | target))
        if score >= 0.20 and (len(shared) >= 2 or score == 1):
            info.append(
                dict(
                    id=r["id"],
                    version=r["version"],
                    title=d["title"],
                    status=d["status"],
                    context=d["context"][:160],
                    score=round(score * 100),
                )
            )
    return sorted(info, key=lambda v: -v["score"])[:4]


def _submit(db, project, body, person):
    old, data, sources, hits, reason = knowledge.validate(db, project, body)
    if data["kind"] == "产品需求":
        if old:
            before = json.loads(old["content"])
            if before["status"] != "待评估":
                raise ValueError("排期后请在产品需求池推进，说明调整需先退回待评估")
            data.update(status=before["status"], release=before["release"])
        else:
            data.update(status="待评估", release="")
        if sources["ticket"]:
            existing = db.execute(
                "SELECT item FROM product_signals WHERE project=? AND ticket=?", (project, sources["ticket"])
            ).fetchone()
            if existing and (not old or old["id"] != existing["item"]):
                raise ValueError("来源问题已关联需求，请查看需求池")
    content = data | sources | dict(
        id=old["id"] if old else "",
        version=old["version"] if old else 0,
        screenExempt=body.get("screenExempt") is True,
        screenReason=body.get("screenReason") or "",
        actor=person.name if person else body.get("actor") or "",
    )
    if db.execute(
        """SELECT 1 FROM knowledge_inbox WHERE project=? AND state='待复核'
        AND (json_extract(content,'$.title')=? OR (?<>'' AND json_extract(content,'$.id')=?))""",
        (project, data["title"], content["id"], content["id"]),
    ).fetchone():
        raise ValueError("相同条目已待复核，请勿重复提交")
    key = uuid4().hex
    actor = person.name if person else required(body.get("actor"), 40, "请填写提交人")
    db.execute(
        "INSERT INTO knowledge_inbox(id,project,creator,author,created,state,content) VALUES(?,?,?,?,?,'待复核',?)",
        (
            key,
            project,
            person.id if person else actor,
            actor,
            int(time.time()),
            json.dumps(content, ensure_ascii=False),
        ),
    )
    knowledge.record_override(db, project, body | dict(actor=actor), data, hits, reason)
    return dict(id=key)


def _resolve(db, project, body, person):
    key = checked(body.get("id"), 50)
    r = db.execute("SELECT * FROM knowledge_inbox WHERE id=? AND project=?", (key, project)).fetchone()
    if not r or r["state"] != "待复核":
        raise ValueError("复核单不存在或已处理，请刷新")
    actor = person.name if person else required(body.get("actor"), 40, "请填写复核人")
    user = person.id if person else actor
    action = checked(body.get("decision"), 16)
    if action not in ("发布", "退回", "撤回"):
        raise ValueError("请选择复核动作")
    note = checked(body.get("comment", ""), 1000)
    if action == "撤回":
        if user != r["creator"]:
            raise ValueError("仅提报人可以撤回")
    elif user == r["creator"]:
        raise ValueError("请由另一位成员复核")
    if action != "撤回" and not note:
        raise ValueError("请填写复核意见")
    item = ""
    if action == "发布":
        if body.get("confirmed") is not True:
            raise ValueError("请先检查脱敏结果")
        payload = json.loads(r["content"])
        if payload["kind"] == "产品需求" and payload["ticket"]:
            link = db.execute(
                "SELECT item FROM product_signals WHERE project=? AND ticket=?", (project, payload["ticket"])
            ).fetchone()
            if link and link["item"] != payload["id"]:
                raise ValueError("来源已并入其他需求，请退回提报")
        from . import library_exchange

        library_exchange.check_review(db, project, key, payload)
        item = knowledge.publish(db, project, payload | dict(confirmed=True))
        library_exchange.finish_review(db, key, item)
    db.execute(
        "UPDATE knowledge_inbox SET state=?,reviewer=?,reviewed=?,comment=?,item=? WHERE id=?",
        ("已" + action, actor, int(time.time()), note, item, key),
    )
    return dict(id=key, item=item)


def _inbox(db, project):
    return [
        dict(
            id=r["id"],
            author=r["author"],
            creator=r["creator"],
            created=r["created"],
            state=r["state"],
            draft=json.loads(r["content"]),
            exchange=(
                dict(revision=r["rev"], digest=r["fingerprint"], authenticated=bool(r["verified"]))
                if r["rev"]
                else None
            ),
            reviewer=r["reviewer"],
            reviewed=r["reviewed"],
            comment=r["comment"],
            item=r["item"],
        )
        for r in db.execute(
            """SELECT i.*,e.rev,m.fingerprint,m.verified FROM knowledge_inbox i
            LEFT JOIN library_records e ON e.inbox=i.id LEFT JOIN library_moves m ON m.id=e.move
            WHERE i.project=? ORDER BY i.state='待复核' DESC,i.created DESC,i.rowid DESC""",
            (project,),
        )
    ]


def versions(db, body):
    row = knowledge.original(db, body)
    if not row:
        raise ValueError("请选择条目")
    history = [
        dict(version=r["version"], updated=r["updated"], data=json.loads(r["content"]))
        for r in db.execute(
            "SELECT * FROM knowledge_versions WHERE item=? ORDER BY version DESC", (row["id"],)
        )
    ]
    return [
        dict(
            version=row["version"],
            updated=row["updated"],
            data={k: v for k, v in json.loads(row["content"]).items() if k != "history"},
        ),
        *history,
    ]


def handle(service, body, person=None):
    project = checked(body.get("project"), 50)
    op = checked(body.get("op"), 24)
    with service.db() as db:
        operations._require_project(db, project)
        if op == "extract":
            return extract(db, project, body)
        if op == "related":
            return related(db, body)
        if op == "inbox":
            return _inbox(db, project)
        if op == "versions":
            return versions(db, body)
        if op in ("products", "export", "trialOptions", "trialRecord"):
            db.execute("BEGIN")
        if op == "trialRecord":
            return product.project_record(db, project, body)
        if op == "trialOptions":
            return product.candidates(db, project, body)
        if op == "products":
            return product.dashboard(db, project)
        if op == "export":
            return product.export(db, project)
        db.execute("BEGIN IMMEDIATE")
        if op == "submit":
            if body.get("preview") is True:
                return knowledge_screen.preview(db, project, body, knowledge.SENSITIVE)
            if body.get("saveWords") is True:
                return dict(words=knowledge_screen.save_words(db, project, body.get("words")))
            return _submit(db, project, body, person)
        if op in ("resolve", "withdraw"):
            if (op == "withdraw") != (body.get("decision") == "撤回"):
                raise ValueError("操作与决策不一致")
            return _resolve(db, project, body, person)
        if op == "signal":
            product.signal(db, project, body)
        elif op == "move":
            product.move(service, db, body)
        elif op == "feedback":
            product.feedback(service, db, project, body)
        else:
            raise ValueError("未知协作动作")
        return dict(ok=True)

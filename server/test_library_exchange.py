"""Knowledge migration between isolated databases without project IDs or test evidence."""

import base64
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import (
    access,
    collaboration,
    knowledge,
    library_packet as packet,
    library_exchange as exchange,
    team,
    workbench,
)


def b64(data):
    return base64.b64encode(data).decode()


def solution(title="币种对齐", **extras):
    return (
        dict(
            kind="解决方案",
            title=title,
            area="汇总核对",
            context="分项数据使用三位代码",
            solution="先校验字典再按原币分组",
            acceptance="跨币种合并应被阻断",
            confirmed=True,
            status="已发布",
            release="",
        )
        | extras
    )


def add(db, project, **details):
    with db.db() as conn:
        key = knowledge.publish(conn, project, solution(**details))
        version = conn.execute("SELECT version FROM knowledge WHERE id=?", (key,)).fetchone()[0]
    return dict(id=key, version=version)


def act(db, project, op, person=None, **args):
    data = dict(project=project, op=op, actor="受控操作人") | args
    access.guard(db, person, "/api/library", data)
    return exchange.handle(db, data, person)


def send(db, project, *refs):
    preview = act(db, project, "preview", selected=refs and list(refs))
    transfer = act(db, project, "export", selected=list(refs), token=preview["token"], confirmed=True)
    with transfer.stream as f:
        return b64(f.read())


def receive(db, project, encoded, person=None):
    plan = act(db, project, "inspect", person, encoded=encoded)
    return act(
        db,
        project,
        "receive",
        person,
        encoded=encoded,
        token=plan["token"],
        confirmed=True,
        origins=[v["origin"] for v in plan["items"] if v["eligible"]],
    )


class Transfer(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patcher = patch.dict(os.environ, RESOFT_OLLAMA_PORT="0", RESOFT_LIBRARY_KEY_FILE="")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.a = self.instance("a")
        self.b = self.instance("b")
        self.p = self.a.new_project("虚构来源项目甲")["id"]
        self.q = self.b.new_project("虚构接收项目乙")["id"]

    def instance(self, name):
        s = workbench.Workbench(self.root / name)
        self.addCleanup(s.workers.shutdown)
        return s

    def inspect(self, encoded):
        return act(self.b, self.q, "inspect", encoded=encoded)["items"][0]

    def test_whitelist_and_round_trip(self):
        first = add(self.a, self.p, title="旧名称", release="内部旧版")
        ref = add(self.a, self.p, **first, release="私有构建", title="新名称")
        with self.a.db() as db:
            db.execute("UPDATE knowledge SET ticket='内部工单字段',task='内部任务' WHERE id=?", (ref["id"],))
        data = send(self.a, self.p, ref)
        raw = base64.b64decode(data).decode()
        for text in (
            self.p,
            "虚构来源项目甲",
            "受控操作人",
            "内部工单字段",
            "内部任务",
            ref["id"],
            "私有构建",
            "旧名称",
            "内部旧版",
            "history",
            "status",
            "release",
        ):
            self.assertNotIn(text, raw)
        self.assertEqual(self.inspect(data)["status"], "可新增")
        received = receive(self.b, self.q, data)
        self.assertEqual(received["count"], 1)
        local = knowledge.handle(self.b, dict(project=self.q))[0]
        self.assertEqual(
            (local["version"], local["title"], local["ticket"], local["task"]), (1, "新名称", "", "")
        )
        self.assertEqual(self.inspect(data)["status"], "已收录")
        self.assertEqual(send(self.b, self.q, local), data)
        self.assertEqual(act(self.a, self.p, "inspect", encoded=data)["items"][0]["status"], "已收录")
        self.assertEqual(act(self.b, self.q, "history")[1]["items"][0]["revision"], 2)
        with self.assertRaisesRegex(ValueError, "预检通过"):
            receive(self.b, self.q, data)
        self.assertEqual(len(act(self.b, self.q, "history")), 2)

    def test_version_update_and_referenced_snapshots(self):
        ref = add(self.a, self.p)
        v1 = send(self.a, self.p, ref)
        receive(self.b, self.q, v1)
        other = self.b.new_project("虚构引用项目丙")["id"]
        first = knowledge.handle(self.b, dict(project=other))[0]
        with self.assertRaisesRegex(ValueError, "已引用"):
            send(self.b, other, first)
        knowledge.handle(self.b, dict(project=other, op="adopt", id=first["id"], version=1))
        self.assertEqual(send(self.b, other, first), v1)
        two = add(self.a, self.p, **ref, solution="补充空值保护")
        v2 = send(self.a, self.p, two)
        self.assertEqual(self.inspect(v2)["status"], "可更新")
        self.assertEqual(act(self.b, other, "inspect", encoded=v2)["items"][0]["status"], "归属冲突")
        receive(self.b, self.q, v2)
        updated = knowledge.handle(self.b, dict(project=other))[0]
        self.assertEqual((updated["version"], updated["adopted"]), (2, 1))
        self.assertEqual(updated["snapshot"]["solution"], solution()["solution"])
        self.assertEqual(self.inspect(v1)["status"], "旧版本")
        with self.assertRaisesRegex(ValueError, "已引用"):
            send(self.b, other, updated)
        three = add(self.a, self.p, **two, solution="补充关联核对")
        v3 = send(self.a, self.p, three)
        plan = act(self.b, self.q, "inspect", encoded=v3)
        edited = add(self.b, self.q, id=first["id"], version=2, solution="本地补充")
        with self.assertRaisesRegex(ValueError, "重新预检"):
            act(
                self.b,
                self.q,
                "receive",
                encoded=v3,
                origins=[plan["items"][0]["origin"]],
                confirmed=True,
                token=plan["token"],
            )
        self.assertEqual(self.inspect(v3)["status"], "本地已修改")
        fork = self.inspect(send(self.b, self.q, edited))
        self.assertNotEqual(fork["origin"], self.inspect(v3)["origin"])
        self.assertEqual(knowledge.handle(self.b, dict(project=self.q))[0]["solution"], "本地补充")

    def test_rules_product_partial_and_strict_fields(self):
        product = add(self.a, self.p, kind="产品需求", status="待评估", title="增加自动差额核算")
        planned = add(
            self.a,
            self.p,
            **product,
            kind="产品需求",
            status="已排期",
            release="内部版本-3.6",
            title="增加自动差额核算",
        )
        csv = "id,check,field,arg,message\nA1,required,ccy,,币种必填"
        rule = add(self.a, self.p, kind="测试规则", title="必填口径", rules=csv)
        same = add(self.a, self.p, title="本地已编写")
        add(self.b, self.q, title="本地已编写", solution="由现场核实")
        data = send(self.a, self.p, planned, rule, same)
        items = act(self.b, self.q, "inspect", encoded=data)["items"]
        self.assertEqual([r["status"] for r in items], ["可新增", "可新增", "同名冲突"])
        result = receive(self.b, self.q, data)
        self.assertEqual(result["count"], 2)
        imported = {r["kind"]: r for r in knowledge.handle(self.b, dict(project=self.q))}
        self.assertEqual(imported["产品需求"]["status"], "待评估")
        self.assertEqual(imported["产品需求"]["release"], "")
        self.assertIn("A1,ccy,required", imported["测试规则"]["rules"])
        self.assertEqual(imported["解决方案"]["solution"], "由现场核实")
        bad = add(
            self.a,
            self.p,
            kind="测试规则",
            title="额外列",
            rules=csv.replace("message", "message,私密备注") + ",内部属性",
        )
        with self.assertRaisesRegex(ValueError, "扩展列"):
            send(self.a, self.p, bad)

    def test_authentication_required_and_no_downgrade(self):
        ref = add(self.a, self.p)
        unsigned = send(self.a, self.p, ref)
        path = self.root / "private"
        path.write_bytes(os.urandom(32))
        path.chmod(0o600)
        with patch.dict(os.environ, RESOFT_LIBRARY_KEY_FILE=str(path)):
            with self.assertRaisesRegex(ValueError, "组织校验"):
                self.inspect(unsigned)
            data = send(self.a, self.p, ref)
            self.assertTrue(act(self.b, self.q, "inspect", encoded=data)["authenticated"])
            path.write_bytes(os.urandom(32))
            with self.assertRaisesRegex(ValueError, "组织校验"):
                self.inspect(data)
            if os.name == "posix":
                path.chmod(0o644)
                with self.assertRaisesRegex(ValueError, "普通文件"):
                    self.inspect(data)
            path.unlink()
            with self.assertRaisesRegex(ValueError, "管理员"):
                self.inspect(data)
        with self.assertRaisesRegex(ValueError, "尚未配置"):
            self.inspect(data)

    def test_malformed_packets_and_screening_at_each_site(self):
        item = add(self.a, self.p)
        data = send(self.a, self.p, item)
        raw = base64.b64decode(data)
        original = json.loads(raw)
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.inspect(b64(raw.replace("币种对齐".encode(), "调整".encode())))
        for bad in [raw + b" ", b"invalid", b'{"items":1,"items":[]}', b"\xff", b"[]", b'{"items":null}']:
            with self.subTest(bad=bad[:20]), self.assertRaises(ValueError):
                self.inspect(b64(bad))
        v = original["items"][0]
        for change in [
            dict(project=self.p),
            dict(revision=True),
            dict(origin="invalid"),
            dict(entry=v["entry"] | dict(ticket="extra")),
            dict(entry=v["entry"] | dict(title="ab\u202ex")),
        ]:
            with self.assertRaises(ValueError):
                self.inspect(b64(packet.pack([v | change])[0]))
        with self.assertRaises(ValueError):
            self.inspect(b64(packet.pack([v, v])[0]))
        blocked = add(self.a, self.p, title="虚构接收项目乙场景")
        r = self.inspect(send(self.a, self.p, blocked))
        self.assertEqual((r["status"], r["entry"]), ("已阻止", None))
        self.a.new_project("币种对齐")
        with self.assertRaisesRegex(ValueError, "脱敏"):
            send(self.a, self.p, item)

    def test_selection_confirmation_and_project_privacy(self):
        ref = add(self.a, self.p)
        meta = act(self.a, self.p, "preview", selected=[ref])
        with self.assertRaisesRegex(ValueError, "授权"):
            act(self.a, self.p, "export", selected=[ref], token=meta["token"])
        with self.assertRaisesRegex(ValueError, "不同"):
            act(self.a, self.p, "preview", selected=[ref, ref])
        add(self.a, self.p, **ref, solution="本地修改")
        with self.assertRaisesRegex(ValueError, "已更新"):
            act(self.a, self.p, "export", selected=[ref], token=meta["token"], confirmed=True)
        self.assertEqual(act(self.a, self.p, "history"), [])
        other = self.a.new_project("其他内部组")["id"]
        self.assertEqual(act(self.a, other, "history"), [])
        viewer = team.Principal("a", "只读", False, {self.p: "reader"})
        for op in ("inspect", "receive", "export", "preview", "invalid"):
            with self.assertRaises(team.Denied):
                act(self.a, self.p, op, viewer)
        with self.assertRaises(team.Denied):
            act(self.a, other, "history", viewer)

    def test_team_authority_review_reject_retry_and_stale(self):
        base = self.root / "team"
        team.bootstrap(base, "管理员", initial="内部知识维护")
        s = self.instance("team")
        key = s.projects()[0]["id"]
        maker = team.Principal("a", "提交甲", False, {key: "engineer"})
        approver = team.Principal("b", "审核乙", False, {key: "reviewer"})
        one = add(self.a, self.p)
        data = send(self.a, self.p, one)
        with self.assertRaises(team.Denied):
            act(s, key, "export", maker)

        def resolve(actor, inbox, decision="发布"):
            args = dict(
                project=key, op="resolve", id=inbox, decision=decision, confirmed=True, comment="核实脱敏"
            )
            access.guard(s, actor, "/api/collaboration", args)
            return collaboration.handle(s, args, actor)

        self.assertTrue(receive(s, key, data, approver)["pending"])
        self.assertEqual(knowledge.handle(s, dict(project=key)), [])
        inbox = collaboration.handle(s, dict(project=key, op="inbox"))[0]
        self.assertEqual(inbox["exchange"]["revision"], 1)
        with self.assertRaisesRegex(ValueError, "另一位"):
            resolve(approver, inbox["id"])
        resolve(team.Principal("o", "负责人", False, {key: "owner"}), inbox["id"], "退回")
        self.assertEqual(act(s, key, "history")[0]["items"][0]["state"], "已退回")
        receive(s, key, data, maker)
        self.assertEqual(act(s, key, "inspect", maker, encoded=data)["items"][0]["status"], "待复核")
        req = collaboration.handle(s, dict(project=key, op="inbox"))[0]
        item = resolve(approver, req["id"])["item"]
        self.assertEqual(act(s, key, "history")[0]["items"][0]["item"], item)
        self.assertEqual(act(s, key, "history")[0]["actor"], maker.name)
        two = add(self.a, self.p, **one, solution="复核修订")
        update = send(self.a, self.p, two)
        receive(s, key, update, maker)
        req = collaboration.handle(s, dict(project=key, op="inbox"))[0]
        add(s, key, id=item, version=1, solution="已人工调整条目")
        with self.assertRaisesRegex(ValueError, "退回重新预检"):
            resolve(approver, req["id"])
        self.assertEqual(knowledge.handle(s, dict(project=key))[0]["solution"], "已人工调整条目")

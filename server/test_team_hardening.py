"""团队加固基线与缺口清单测试。使用合成目录，不连接客户库。"""

import io
import json
import tempfile
import unittest
from pathlib import Path

from . import access, team, team_hardening, vault_io, workbench


class TeamHardening(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.admin = team.bootstrap(self.root, "管理员甲")
        self.s = workbench.Workbench(self.root)
        self.addCleanup(self.s.workers.shutdown)
        self.project = self.s.new_project("隔离项目乙")["id"]

    def principal(self, token=None):
        with self.s.db() as db:
            person = team._principal(db, token or self.admin)
        self.assertTrue(person)
        return person

    def test_origin_matrix_requires_https_off_loopback(self):
        rows = team_hardening.origin_matrix()
        self.assertTrue(all(row["ok"] for row in rows))
        self.assertTrue(
            access.origin_allowed(
                {"Host": "team.example.invalid", "Origin": "https://team.example.invalid"}, True
            )
        )
        self.assertFalse(
            access.origin_allowed(
                {"Host": "team.example.invalid", "Origin": "http://team.example.invalid"}, True
            )
        )
        self.assertIn("; Secure", team.cookie_value("session", True))
        self.assertNotIn("; Secure", team.cookie_value("session", False))

    def test_inspect_passes_baseline_and_lists_open_gaps(self):
        report = team_hardening.inspect(self.root)
        self.assertTrue(report["passed"])
        self.assertTrue(report["team"])
        names = {item["name"] for item in report["checks"]}
        self.assertIn("成员凭证只保存摘要", names)
        self.assertEqual(
            {item["id"] for item in report["gaps"]},
            {"static-encryption", "tamper-proof-audit", "enterprise-identity"},
        )
        self.assertTrue(all(item["observed"] for item in report["observations"]))
        dumped = json.dumps(report, ensure_ascii=False)
        self.assertNotIn(self.admin, dumped)
        self.assertIsNone(team_hardening.CREDENTIAL.search(dumped))

    def test_admin_and_member_rotation_invalidate_old_credentials(self):
        added = team.manage(
            self.s,
            self.principal(),
            dict(project=self.project, op="add", name="成员乙", grants={self.project: "tester"}),
        )
        member = added["token"]
        session = team.login(self.s, member)
        rotated_member = team.manage(
            self.s,
            self.principal(),
            dict(project=self.project, op="rotate", id=added["id"], version=1),
        )["token"]
        rotated_admin = team.bootstrap(self.root, rotate=True)
        report = team_hardening.inspect(self.root)
        self.assertTrue(report["passed"])
        with self.s.db() as db:
            self.assertIsNone(team._principal(db, self.admin))
            self.assertIsNone(team._principal(db, member))
            self.assertIsNone(team._principal(db, session, True))
            self.assertTrue(team._principal(db, rotated_admin))
            self.assertTrue(team._principal(db, rotated_member))
            stored = [row[0] for row in db.execute("SELECT token FROM team_users")]
        self.assertTrue(all(team_hardening.DIGEST.fullmatch(value) for value in stored))
        self.assertNotIn(rotated_admin, stored)
        self.assertNotIn(rotated_member, stored)

    def test_restore_revokes_credentials_until_they_are_reissued(self):
        added = team.manage(
            self.s,
            self.principal(),
            dict(project=self.project, op="add", name="成员丙", grants={self.project: "reader"}),
        )
        session = team.login(self.s, self.admin)
        buf = io.BytesIO()
        vault_io.backup(self.root, buf)
        recovered = tempfile.TemporaryDirectory()
        self.addCleanup(recovered.cleanup)
        destination = Path(recovered.name) / "restored"
        vault_io.restore(buf, destination)
        before = team_hardening.inspect(destination)
        self.assertFalse(before["passed"])
        self.assertFalse(
            next(item["ok"] for item in before["checks"] if item["name"] == "恢复后的凭证已全部重新签发")
        )
        restored = workbench.Workbench(destination)
        self.addCleanup(restored.workers.shutdown)
        with restored.db() as db:
            self.assertIsNone(team._principal(db, session, True))
            self.assertIsNone(team._principal(db, self.admin))
            self.assertIsNone(team._principal(db, added["token"]))
        rotated = team.bootstrap(destination, rotate=True)
        still_blocked = team_hardening.inspect(destination)
        self.assertFalse(still_blocked["passed"])
        person = None
        with restored.db() as db:
            person = team._principal(db, rotated)
        team.manage(
            restored,
            person,
            dict(project=self.project, op="rotate", id=added["id"], version=1),
        )
        after = team_hardening.inspect(destination)
        self.assertTrue(after["passed"])

    def test_disabled_member_can_keep_restore_revocation_marker(self):
        kept = team.manage(
            self.s,
            self.principal(),
            dict(project=self.project, op="add", name="成员丁", grants={self.project: "reader"}),
        )
        retired = team.manage(
            self.s,
            self.principal(),
            dict(project=self.project, op="add", name="成员戊", grants={self.project: "reader"}),
        )
        team.manage(
            self.s,
            self.principal(),
            dict(project=self.project, op="disable", id=retired["id"], version=1),
        )
        buf = io.BytesIO()
        vault_io.backup(self.root, buf)
        recovered = tempfile.TemporaryDirectory()
        self.addCleanup(recovered.cleanup)
        destination = Path(recovered.name) / "restored"
        vault_io.restore(buf, destination)
        restored = workbench.Workbench(destination)
        self.addCleanup(restored.workers.shutdown)
        rotated = team.bootstrap(destination, rotate=True)
        with restored.db() as db:
            person = team._principal(db, rotated)
            marker = db.execute("SELECT token,enabled FROM team_users WHERE id=?", (retired["id"],)).fetchone()
        self.assertEqual(marker["enabled"], 0)
        self.assertEqual(marker["token"], "disabled:" + retired["id"])
        team.manage(
            restored,
            person,
            dict(project=self.project, op="rotate", id=kept["id"], version=1),
        )
        report = team_hardening.inspect(destination)
        self.assertTrue(report["passed"])

    def test_audit_allows_member_name_with_credential_prefix(self):
        team.manage(
            self.s,
            self.principal(),
            dict(project=self.project, op="add", name="rp_admin", grants={self.project: "reader"}),
        )
        report = team_hardening.inspect(self.root)
        self.assertTrue(report["passed"])
        with self.s.db() as db:
            db.execute(
                "UPDATE team_events SET actor=? WHERE seq=(SELECT max(seq) FROM team_events)",
                (self.admin,),
            )
        leaked = team_hardening.inspect(self.root)
        self.assertFalse(leaked["passed"])
        self.assertFalse(next(item["ok"] for item in leaked["checks"] if item["name"] == "审计字段不含访问凭证"))

    def test_plain_workspace_fails_until_team_mode_is_enabled(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        root = Path(other.name)
        service = workbench.Workbench(root)
        service.workers.shutdown()
        report = team_hardening.inspect(root)
        self.assertFalse(report["passed"])
        self.assertFalse(report["team"])

    def test_hardening_doc_lists_acceptance_steps_and_gaps(self):
        text = Path("docs/team-hardening.md").read_text(encoding="utf-8")
        for heading in ("HTTPS 网关验收", "凭证轮换验收", "备份与恢复验收", "缺口清单"):
            self.assertIn(heading, text)
        for gap in ("数据库静态加密", "审计日志防篡改", "企业身份源"):
            self.assertIn(gap, text)
        self.assertIn("python3 -m server.team_hardening --data", text)

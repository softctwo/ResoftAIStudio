"""Coverage defects become ordinary project work, with guarded release and signed evidence."""

from copy import deepcopy
from unittest import TestCase

from . import (
    materials,
    operations,
    scope_returns as returns,
    team,
    test_close_support,
    test_quality as qa,
    test_quality_population as base,
)


class Returns(TestCase):
    setUp = qa.Quality.setUp
    call = qa.Quality.call
    source = qa.Quality.source
    finish = qa.Quality.finish

    def file(self, raw=base.BAD, member=None, **options):
        body = (
            dict(
                source=options.get("source") or self.source(raw),
                plan=base.plan(),
                owner="源系统甲",
                due="2026-11-04",
                note="核对源表取数批次与机构清单",
                confirmed=True,
            )
            | options
        )
        if body.get("parent"):
            body.pop("plan")
        pre = self.call("check", member, **body)
        self.assertFalse(pre["digest"])
        self.assertIn("returnToken", pre)
        return self.call("scopeFile", member, token=pre["returnToken"], **body)["id"]

    def detail(self, key, member=None, **options):
        return self.call("scopeDetail", member, id=key, **options)

    def args(self, d, raw=base.GOOD):
        x = d["selected"]
        cfg = x["config"]
        body = dict(
            plan=cfg["plan"],
            source=self.source(raw),
            confirmed=True,
            parent=x["parent"],
            scopeRetry=dict(ticket=d["ticket"]["id"], token=d["token"]),
        )
        if cfg.get("book") and not x["parent"]:
            body.update(book={k: cfg["book"][k] for k in ("id", "day", "digest")})
        return body

    def submit(self, body, member=None):
        snapshot = self.call("check", member, **body)
        return self.call(
            "submit", member, digest=snapshot["digest"], populationProof=snapshot["populationProof"], **body
        )["id"]

    def close(self, d, member=None, **options):
        test_close_support.enable_team(self.service)
        body = (
            dict(
                id=d["ticket"]["id"],
                token=d["token"],
                decision=d["decision"],
                confirmed=True,
                category="实施问题",
                basis="业务验收记录 75",
                note="检查源系统取数批次与修正确认单",
            )
            | options
        )
        return self.call("scopeResolve", member, **body)

    def test_preflight_side_effect_free_then_explicit_binding_and_dedup(self):
        body = dict(
            source=self.source(base.BAD),
            plan=base.plan(),
            due="2026-11-04",
            owner="源系统甲",
            note="核对源表取数批次与机构清单",
            confirmed=True,
        )
        pre = self.call("check", **body)
        listing = dict(project=self.project, channel="scope")
        self.assertEqual(operations.case_list(self.service, listing)["total"], 0)
        body["token"] = pre["returnToken"]
        for override in (
            dict(owner="待分派"),
            dict(due="2026-02-29"),
            dict(note="？"),
            dict(confirmed=False),
            dict(token="fake"),
            dict(source=self.source(base.GOOD)),
            dict(plan=base.plan(mode="strict")),
        ):
            with self.assertRaises(ValueError):
                self.call("scopeFile", **(body | override))
        key = self.call("scopeFile", **body)["id"]
        self.assertEqual(self.call("scopeFile", **body), {"id": key, "existing": True})
        self.assertEqual(self.file(), key)
        tickets = operations.case_list(self.service, listing)
        self.assertEqual(tickets["total"], 1)
        item = tickets["items"][0]
        self.assertEqual(item["scopeRef"]["revision"], 1)
        self.assertEqual(item["id"], key)
        self.assertNotIn("old_bad", str(item))
        self.assertNotIn("0002", item["evidence"].split("记录 ")[0])
        self.assertNotIn("not_a_test", str(self.detail(key)))
        self.assertEqual(self.detail(key)["selected"]["stats"], pre["population"])
        with self.assertRaisesRegex(ValueError, "材料已用于"):
            materials.drop(self.service, self.project, body["source"]["id"])
        with self.assertRaisesRegex(ValueError, "送测退回"):
            self.detail(key, project=self.other)
        with self.assertRaisesRegex(ValueError, "送测退回"):
            operations.record(
                self.service, item | dict(project=self.project, status="已关闭", note="尚未通过")
            )
        with self.service.db() as db, self.assertRaisesRegex(ValueError, "送测退回"):
            operations.write_ticket(db, key, item | dict(status="已关闭"), 1000, scope_review="fake")
        with self.service.db() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM quality_runs WHERE project=?", (self.project,)).fetchone()[
                    0
                ],
                0,
            )

    def test_record_new_blockage_then_retest_scope_without_closing_business_issues(self):
        key = self.file()
        initial = self.detail(key)
        args = self.args(initial, base.BAD.replace("20260229", "20260228"))
        self.assertEqual(self.file(**args), key)
        d = self.detail(key)
        self.assertEqual([x["revision"] for x in d["cards"]], [1, 2])
        self.assertEqual(d["ticket"]["status"], "修复中")
        self.assertEqual(d["selected"]["stats"]["invalid"], 1)
        self.assertEqual(self.detail(key, revision=1)["selected"], initial["selected"])
        with self.assertRaisesRegex(ValueError, "已变化"):
            self.submit(self.args(initial))
        run = self.finish(self.submit(self.args(d)))
        self.assertEqual(run["state"], "ready")
        self.assertEqual(run["scopeTicket"], key)
        self.assertEqual(len(run["tickets"]), 1)
        self.assertEqual(run["issues"], 1)
        info = self.detail(key)
        self.assertEqual(info["ticket"]["status"], "待复测")
        self.assertEqual(info["verified"], run["id"])
        self.assertEqual(info["decision"], returns.PASS)
        self.assertEqual(info["runs"][0]["included"], 2)
        with self.assertRaises(ValueError):
            self.close(info, decision=returns.WITHDRAW, withdraw=True)
        with self.assertRaises(ValueError):
            self.submit(self.args(info))
        signed = self.close(info)
        self.assertEqual(signed["ticket"]["status"], "已关闭")
        self.assertEqual(signed["history"][0]["proof"], run["sha"])
        self.assertEqual(signed["history"][0]["original"], info["cards"][0]["digest"])
        self.assertEqual(self.call("detail", id=run["id"])["tickets"][0]["status"], "待处理")
        with self.assertRaises(ValueError):
            self.close(info)

    # The original hearing and all re-deliveries must share the same substantive test.
    def test_plan_day_input_and_trial_boundaries_are_locked(self):
        key = self.file()
        info = self.detail(key)
        for transform in (
            lambda a: a.update(source=self.source(base.BAD)),
            lambda a: a["plan"]["population"].update(mode="strict"),
            lambda a: a["plan"]["population"].update(asOf="2026-10-30"),
            lambda a: a["plan"]["population"].update(groups=[base.group("org", "0001")]),
            lambda a: a["plan"].update(rules=[qa.rule("required")]),
            lambda a: a.update(source=self.source(base.GOOD.replace("amt", "amt,x"))),
            lambda a: a.update(scopeRetry=[]),
            lambda a: a["scopeRetry"].update(ticket="oops"),
        ):
            args = deepcopy(self.args(info))
            transform(args)
            with self.assertRaises(ValueError):
                self.call("check", **args)
        sample = self.call("demo", stage=1)
        fake = sample["plan"] | dict(population=dict(mode="strict", groups=[base.group("机构号", "0107")]))
        body = dict(plan=fake, source=sample["preview"]["source"])
        preview = self.call("check", **body)
        self.assertTrue(preview["population"]["blocks"])
        self.assertNotIn("returnToken", preview)
        with self.assertRaisesRegex(ValueError, "演练"):
            self.call("scopeFile", confirmed=True, **body)
        # Same rule, reordered columns.
        changed = "\n".join(",".join(r.split(",")[::-1]) for r in base.GOOD.splitlines()) + "\n"
        run = self.finish(self.submit(self.args(info, changed)))
        self.assertEqual(run["state"], "ready")

    def test_origin_is_an_existing_retest_requires_same_family(self):
        first = self.finish(
            self.submit(dict(plan=base.plan(), source=self.source(base.GOOD), confirmed=True))
        )
        key = self.file(parent=first["id"])
        info = self.detail(key)
        with self.assertRaisesRegex(ValueError, "重送"):
            self.submit(self.args(info) | dict(parent=""))
        child = self.finish(self.submit(self.args(info, base.GOOD.replace("abc", "20"))))
        self.assertEqual(child["family"], first["id"])
        self.assertEqual(child["summary"]["changes"], {"本轮未检出": 1})
        self.assertEqual(self.close(self.detail(key))["history"][0]["run"], child["id"])

    def test_pending_link_is_exclusive_and_failed_submit_never_claims_success(self):
        from unittest.mock import patch

        key = self.file()
        info = self.detail(key)
        args = self.args(info)
        with patch.object(self.service.workers, "submit"):
            ident = self.submit(args)
        open_state = self.detail(key)
        self.assertTrue(open_state["active"])
        self.assertEqual(open_state["decision"], "")
        self.assertNotIn("verified", open_state["ticket"])
        with self.assertRaises(ValueError):
            self.close(info, withdraw=True)
        with self.assertRaises(ValueError):
            self.submit(args)
        from . import quality

        with self.service.db() as db:
            quality.init(db)
        held = self.detail(key)
        self.assertEqual(held["runs"][0]["id"], ident)
        self.assertEqual(held["runs"][0]["state"], "queued")
        self.assertEqual(held["ticket"]["status"], "待处理")
        self.assertFalse(held["verified"])
        quality.resume(self.service)
        self.assertEqual(self.finish(ident)["state"], "ready")
        self.assertEqual(self.detail(key)["decision"], returns.PASS)

    def test_revocation_is_a_distinct_resolution_with_immutable_history(self):
        key = self.file()
        first = self.detail(key)
        with self.assertRaisesRegex(ValueError, "撤回"):
            self.close(first)
        with self.assertRaises(ValueError):
            self.close(first, decision=returns.PASS)
        edited = operations.record(
            self.service, first["ticket"] | dict(project=self.project, owner="数据主管")
        )
        with self.assertRaisesRegex(ValueError, "变化"):
            self.close(first, withdraw=True)
        state = self.close(self.detail(key), withdraw=True)
        self.assertEqual(edited["owner"], state["ticket"]["owner"])
        self.assertEqual(state["history"][0]["decision"], returns.WITHDRAW)
        self.assertFalse(state["history"][0]["proof"])
        self.assertFalse(state["runs"])
        operations.record(self.service, state["ticket"] | dict(project=self.project, status="修复中"))
        reopened = self.detail(key)
        self.assertEqual(len(reopened["history"]), 1)
        with self.assertRaises(ValueError):
            operations.record(self.service, reopened["ticket"] | dict(project=self.project, status="已关闭"))
        run = self.finish(self.submit(self.args(reopened)))
        accepted = self.close(self.detail(key))
        self.assertEqual(accepted["history"][1]["run"], run["id"])
        with self.service.db() as db:
            db.execute("UPDATE scope_signoffs SET digest='' WHERE ticket=?", (key,))
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.detail(key)

    def test_same_account_must_not_review_regardless_of_display_name(self):
        applicant = team.Principal("lead", "作者", False, {self.project: "owner"})
        handler = team.Principal("operator", "测试组", False, {self.project: "owner"})
        changed = team.Principal("lead", "更名后", False, {self.project: "owner"})
        reviewer = team.Principal("review", "复核人", False, {self.project: "reviewer"})
        viewer = team.Principal("read", "观察", False, {self.project: "viewer"})
        key = self.file(member=applicant)
        before = self.detail(key, changed)
        self.assertFalse(before["independent"])
        with self.assertRaises(team.Denied):
            self.close(before, changed, withdraw=True)
        args = self.args(before)
        run = self.finish(self.submit(args, handler))
        self.assertEqual(run["actor"], "测试组")
        info = self.detail(key, reviewer)
        for p in [viewer, applicant, changed, handler]:
            with self.assertRaises(team.Denied):
                self.close(info, p)
        self.assertTrue(info["independent"])
        self.assertEqual(self.close(info, reviewer)["history"][-1]["actor"], "复核人")

    def test_tampered_source_and_execution_are_detected(self):
        key = self.file()
        info = self.detail(key)
        run = self.finish(self.submit(self.args(info)))
        d = self.detail(key)
        path = self.root / self.project / "quality" / (run["id"] + ".sqlite3")
        path.write_bytes(b"damaged proof")
        with self.assertRaisesRegex(ValueError, "底稿"):
            self.close(d)
        with self.service.db() as db:
            db.execute("UPDATE scope_returns SET digest='bad' WHERE ticket=?", (key,))
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.detail(key)

    # Weekly reporting distinguishes correction attempts, withdrawal and signed coverage.
    def test_weekly_events_do_not_rewrite_history_or_disclose_original_values(self):
        from unittest.mock import patch
        from datetime import datetime, date
        from . import progress_report
        from .report import CST

        def on(day):
            return patch("time.time", return_value=int(datetime(2026, 11, day, 12, tzinfo=CST).timestamp()))

        with on(1):
            key = self.file()
        with on(2):
            self.file(**self.args(self.detail(key), base.BAD.replace("20260229", "20260228")))
            self.close(self.detail(key), withdraw=True)
        with on(6):
            item = self.detail(key)["ticket"]
            operations.record(self.service, item | dict(project=self.project, status="修复中"))
        with on(7):
            run = self.finish(self.submit(self.args(self.detail(key))))
            self.assertEqual(run["state"], "ready")
        with on(10):
            self.close(self.detail(key))
        events = progress_report.events(self.service, self.project)
        for value in ("核对源表", "源系统甲", "日终.csv", "业务验收记录", "旧材料", "old_bad"):
            self.assertNotIn(value, str(events["scopeReturns"]))

        def at(a, b):
            blocks, stats = [], {}
            progress_report.append(events, date(2026, 11, a), date(2026, 11, b), blocks, [], stats)
            self.assertNotIn("日终.csv", str(blocks))
            return stats["scopeReturns"]

        blank = dict(opened=0, additional=0, ready=0, signed=0, withdrawn=0, reopened=0, pending=0)
        self.assertEqual(at(1, 1), blank | dict(opened=1, pending=1))
        self.assertEqual(at(1, 5), blank | dict(opened=1, additional=1, withdrawn=1))
        self.assertEqual(at(6, 9), blank | dict(reopened=1, pending=1, ready=1))
        self.assertEqual(at(9, 12), blank | dict(signed=1))
        self.assertEqual(
            at(1, 16), blank | dict(opened=1, additional=1, ready=1, signed=1, withdrawn=1, reopened=1)
        )

    # The internal export recomputes the exact historical selection and all bad lines, not just the preview.
    def test_evidence_pack_checks_all_source_lines_and_never_copies_row_values(self):
        from . import mapping_excel
        from zipfile import ZipFile
        import base64
        import io
        import json
        import hashlib

        data = base.BAD + "".join(f"{i},20261131,0001,CNY,private-balance\n" for i in range(49))
        key = self.file(data)
        initial = self.detail(key)
        self.assertEqual(len(initial["selected"]["stats"]["examples"]["invalid"]), 12)
        self.file(**self.args(initial, base.BAD))
        self.finish(self.submit(self.args(self.detail(key))))
        self.close(self.detail(key))
        info = self.detail(key, revision=1)
        body = dict(id=key, revision=1, token=info["token"], confirmed=True)
        for override in ({"confirmed": False}, {"token": initial["token"]}, {"revision": 3}):
            with self.assertRaises(ValueError):
                self.call("scopePack", **(body | override))
        with self.assertRaises(team.Denied):
            self.call("scopePack", team.Principal("v", "查看", False, {self.project: "viewer"}), **body)
        with self.call("scopePack", **body).stream as stream, ZipFile(stream) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["revision"], 1)
            self.assertEqual(manifest["input"], hashlib.sha256(data.encode()).hexdigest())
            for item in manifest["files"]:
                raw = archive.read(item["name"])
                self.assertEqual(hashlib.sha256(raw).hexdigest(), item["sha256"])
                if item["name"].endswith(".csv"):
                    text = raw.decode("utf8")
                    self.assertEqual(len(text.splitlines()), 56)
                    self.assertEqual(text.count("无法判定"), 51)
                    self.assertIn("58,无法判定", text)
                    self.assertNotIn("private-balance", text)
                else:
                    with ZipFile(io.BytesIO(raw)) as doc:
                        self.assertNotIn(b"private-balance", b"".join(doc.read(f) for f in doc.namelist()))
                        if item["name"].endswith(".docx"):
                            self.assertIn("第 1 次退回", doc.read("word/document.xml").decode())
            tabs = mapping_excel.read_workbook(
                "proof.xlsx", base64.b64encode(archive.read("送测退回底稿.xlsx")).decode()
            )["sheets"]
            self.assertEqual(len(next(t for t in tabs if t["name"] == "历次退回")["rows"]), 3)
            self.assertIn(returns.PASS, str(tabs))
        with self.service.db() as db:
            doc = materials.get(db, self.project, initial["selected"]["config"]["source"]["id"])
            materials.verify(self.service, self.project, doc).write_bytes(
                data.replace("private", "tamper!").encode()
            )
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.call("scopePack", **body)


def test_review_checks_every_version_and_cannot_claim_another_return(self):
    key = self.file()
    info = self.detail(key)
    later = base.BAD.replace("20260229", "20260228")
    other = self.file(later)
    self.assertNotEqual(other, key)
    with self.assertRaisesRegex(ValueError, "另一张"):
        self.file(**self.args(info, later))
    self.file(**self.args(info, later.replace("400,", "700,")))
    self.file(**self.args(self.detail(key), later.replace("400,", "800,")))
    sel = self.detail(key, revision=2)["selected"]
    self.finish(self.submit(self.args(self.detail(key))))
    with self.service.db() as db:
        doc = materials.get(db, self.project, sel["config"]["source"]["id"])
        materials.verify(self.service, self.project, doc).write_bytes(b"damaged")
    with self.assertRaisesRegex(ValueError, "材料缺失或校验值"):
        self.close(self.detail(key))
    self.assertFalse(self.detail(key)["history"])

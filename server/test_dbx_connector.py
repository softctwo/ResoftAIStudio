"""Isolated CLI protocol, endpoint authorization and Excel hand-off. No server or DBX installation required."""

from __future__ import annotations

from argparse import Namespace
from base64 import b64encode
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch

from . import dbx_connector as cx, dbx_registration as reg, mapping_excel


class Connector(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        binary = self.root / "DBX Original.exe"
        binary.touch()
        key = self.root / "key"
        key.touch()
        self.local = dict(binary=str(binary), state=str(self.root), keyFile=str(key))
        self.project = "proj-01"
        self.endpoint = dict(
            name="DB_Only",
            type="postgres",
            host="db.invalid",
            database="hidden",
            port=5432,
        )
        self.endpoint["password"] = "NEVEREXPOSE"
        self.xls = reg.workbook(self.project)
        self.alias = ["reporting=DB_Only"]
        with patch.object(cx, "_call", return_value=dict(connections=[self.endpoint])):
            self.raw = reg.assemble(self.xls, self.project, self.alias, self.local)
        self.profile = cx.validate(self.raw, self.project)[0]
        self.view = cx.find(self.profile, "loans")
        self.bounds = dict(day="2026-03-31", orgs=["001"], batch="B03")
        self.columns = ["DATA_DATE", "ORG_ID", "BATCH_ID", "LOAN_BAL"]

    def excel_change(self, index, fn):
        sheets = mapping_excel.read_workbook("f.xlsx", b64encode(self.xls).decode())[
            "sheets"
        ]
        fn(sheets[index]["rows"])
        return mapping_excel.write_workbook(sheets)

    def test_registration_workbook_and_read_only_fields(self):
        self.assertEqual(len(self.profile["views"]), 5)
        self.assertEqual(self.profile["orgs"], ["001", "002"])
        self.assertEqual(self.view["fields"]["value"], "LOAN_BAL")
        self.assertEqual(self.view["scope"]["org"], "ORG_ID")
        public = json.dumps(cx.public(self.profile))
        for value in (
            "DB_Only",
            "hidden",
            "password",
            "DBX Original",
            "db.invalid",
            "keyFile",
            "NEVEREXPOSE",
        ):
            self.assertNotIn(value, public)
        self.assertNotIn("NEVEREXPOSE", json.dumps(self.raw))
        self.assertEqual(cx.validate(self.raw, "proj-02"), [])
        for override in (
            dict(password="unneeded"),
            dict(dsn="ignored"),
            dict(dialect="driver"),
            dict(pin=""),
            dict(binary="relative.exe"),
        ):
            with self.subTest(override=override), self.assertRaises(ValueError):
                cx._link(self.raw["links"]["reporting"] | override)

    def test_excel_cannot_choose_target_project_or_endpoint(self):
        with patch.object(cx, "endpoints") as endpoints:
            for project, aliases in (
                ("other", self.alias),
                (self.project, []),
                (self.project, ["foreign=DB_Only"]),
                (self.project, self.alias * 2),
            ):
                with self.assertRaises(ValueError):
                    reg.assemble(self.xls, project, aliases, self.local)
            endpoints.assert_not_called()
        for index, fn in (
            (1, lambda r: r[1].__setitem__(4, "001|001")),
            (1, lambda r: r[1].__setitem__(5, "1000001")),
            (2, lambda r: r[1].__setitem__(5, "not a valid name")),
            (2, lambda r: r[1].__setitem__(3, "unexpected")),
            (3, lambda r: r.append(r[-1])),
            (3, lambda r: r[2].__setitem__(3, "报告日")),
            (3, lambda r: r.pop(1)),
            (3, lambda r: r[3].__setitem__(0, "wrong")),
        ):
            with (
                self.subTest(index=index),
                patch.object(
                    cx, "_call", return_value=dict(connections=[self.endpoint])
                ),
                self.assertRaises(ValueError),
            ):
                reg.assemble(
                    self.excel_change(index, fn), self.project, self.alias, self.local
                )

    def test_command_creates_a_new_copy_and_never_queries_business_rows(self):
        book = self.root / "book.xlsx"
        book.write_bytes(self.xls)
        target = self.root / "review.json"
        args = Namespace(
            binary=self.local["binary"],
            state=self.local["state"],
            key_file=None,
            check=None,
            prepare=book,
            project=self.project,
            link=self.alias,
            output=target,
        )

        def protocol(link, cmd, *args):
            if cmd[:2] == ["connections", "list"]:
                return dict(connections=[self.endpoint])
            self.assertEqual(cmd[:2], ["schema", "describe"])
            return self.schema(cmd[3])

        with (
            patch.object(cx, "_call", side_effect=protocol),
            patch.object(cx, "read", side_effect=AssertionError),
        ):
            out = cx.command(args)
            self.assertEqual(out["views"], 5)
            if os.name != "nt":
                self.assertEqual(target.stat().st_mode & 0o077, 0)
            original = target.read_bytes()
            with self.assertRaises(FileExistsError):
                cx.command(args)
            self.assertEqual(original, target.read_bytes())
            check = cx.check_registration(str(target), self.project)
            self.assertEqual(check[0]["views"]["loans"], 8)
            with self.assertRaises(ValueError):
                cx.check_registration(str(target), "other")
            target.write_text('{"version":1, "version":2}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "重复"):
                cx.check_registration(str(target), self.project)

    def test_isolated_aliases_use_only_the_explicit_state_and_key(self):
        db = self.root / "other state"
        db.mkdir()
        second = self.root / "separate"
        second.touch()
        book = self.excel_change(2, lambda rows: rows[1].__setitem__(3, "loans"))
        aliases = [*self.alias, "loans=DB_Only"]
        contexts = []

        def catalog(ctx):
            contexts.append(ctx)
            return [
                dict(
                    name="DB_Only",
                    dialect="postgres",
                    pin=("a" if ctx == self.local else "b") * 64,
                )
            ]

        states = ["loans=" + str(db)]
        for key in ("", str(second)):
            contexts.clear()
            with patch.object(cx, "endpoints", side_effect=catalog):
                data = reg.assemble(
                    book,
                    self.project,
                    aliases,
                    self.local,
                    states=states,
                    keys=["loans=" + key] if key else [],
                )
            self.assertEqual(len(contexts), 2)
            links = data["links"]
            self.assertNotEqual(links["loans"]["pin"], links["reporting"]["pin"])
            self.assertEqual(links["loans"]["state"], str(db.resolve()))
            self.assertEqual(
                links["loans"].get("keyFile", ""), str(second.resolve()) if key else ""
            )
            self.assertEqual(links["reporting"]["keyFile"], self.local["keyFile"])
            self.assertNotEqual(links["loans"].get("keyFile"), self.local["keyFile"])

        with patch.object(cx, "endpoints", side_effect=AssertionError):
            for wrong in (
                dict(states=states * 2),
                dict(states=["unregistered=" + str(db)]),
                dict(states=states, keys=["reporting=" + str(second)]),
                dict(
                    states=["loans=" + self.local["state"]],
                    keys=["loans=" + str(second)],
                ),
                dict(keys=["loans=" + str(second)]),
                dict(states=["loans=relative"]),
            ):
                with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                    reg.assemble(book, self.project, aliases, self.local, **wrong)

    def test_cli_process_receives_no_writes_no_connection_override_and_no_shell(self):
        cli = MagicMock()
        cli.__enter__.return_value = cli
        cli.stdout = BytesIO(b'{"rows":[]}')
        cli.wait.return_value = 0
        created = []

        def start(command, **kw):
            self.assertNotIn("shell", kw)
            self.assertEqual(command[0], self.local["binary"])
            self.assertNotIn("SELECT", str(command))
            self.assertTrue("--json" in command and "--file" in command)
            sql = Path(command[-1])
            created.append(sql)
            self.assertEqual(sql.read_text(encoding="utf8"), "SELECT 1")
            self.assertEqual(kw["env"]["DBX_DATA_DIR"], self.local["state"])
            self.assertNotIn("DBX_ALLOW_WRITE", kw["env"])
            self.assertNotIn("DBX_CONNECTION", kw["env"])
            self.assertNotIn("PGPASSWORD", kw["env"])
            self.assertTrue(sql.is_file())
            return cli

        with (
            patch.dict(
                os.environ,
                DBX_ALLOW_WRITE="true",
                DBX_CONNECTION="other",
                PGPASSWORD="secret",
            ),
            patch.object(cx.subprocess, "Popen", side_effect=start),
        ):
            self.assertEqual(
                cx._call(self.local, ["query", "DB_Only"], "SELECT 1"), dict(rows=[])
            )
        self.assertFalse(created[0].exists())

    def test_malformed_or_oversize_output_does_not_echo_secrets(self):
        for data, code in (
            (b"NEVEREXPOSE", 0),
            (b'{"error":"NEVEREXPOSE"}', 0),
            (b'{"truncated":true}', 0),
            (b'{"ok":true}', 1),
            (b" " * 33, 0),
        ):
            with (
                self.subTest(data=data),
                patch.object(cx, "MAX_BYTES", 32),
                patch.object(cx.subprocess, "Popen") as launch,
                self.assertRaises(ValueError) as err,
            ):
                cli = launch.return_value.__enter__.return_value
                cli.stdout = BytesIO(data)
                cli.wait.return_value = code
                cx._call(self.local, ["connections", "list"])
            self.assertNotIn("NEVEREXPOSE", str(err.exception))

    def test_migration_error_only_offers_fixed_instructions(self):
        with (
            patch.object(cx.subprocess, "Popen") as launch,
            self.assertRaisesRegex(ValueError, "密钥存储升级") as error,
        ):
            cli = launch.return_value.__enter__.return_value
            cli.stdout = BytesIO(b'{"error":"DATA_MIGRATION_REQUIRED: NEVEREXPOSE"}')
            cli.wait.return_value = 1
            cx.endpoints(self.local)
        self.assertNotIn("NEVEREXPOSE", str(error.exception))

    def schema(self, table):
        v = next(v for v in self.profile["views"] if v["table"] == table)
        return dict(
            connection="DB_Only",
            table=table,
            schema="public",
            columns=[
                dict(name=c, data_type="varchar", is_nullable=False)
                for c in [*v["columns"], "NEVEREXPOSE"]
            ],
        )

    def test_sqlite_cli_can_omit_database_but_file_remains_pinned(self):
        sample = self.root / "synthetic loans.sqlite3"
        sample.touch()
        row = dict(name="DB_Only", type="sqlite", host=str(sample), port=0)
        book = self.excel_change(
            2, lambda rows: [v.__setitem__(4, "main") for v in rows[1:]]
        )
        with patch.object(cx, "_call", return_value=dict(connections=[row])):
            found = cx.endpoints(self.local)
            self.assertNotIn(str(sample), str(found))
            expected = cx.digest(["DB_Only", "sqlite", str(sample), 0, None])
            self.assertEqual(found[0]["pin"], expected)
            generated = reg.assemble(book, self.project, self.alias, self.local)
            selected = generated["links"]["reporting"]
            self.assertEqual(selected["pin"], expected)
            cx._pin(selected)
        for replacement in (
            [row | dict(host=str(self.root / "other.sqlite"))],
            [row | dict(database="main")],
            [row | dict(host="relative.sqlite")],
            [row, row | dict(name="db_only", host="")],
        ):
            with (
                patch.object(cx, "_call", return_value=dict(connections=replacement)),
                self.assertRaisesRegex(ValueError, "端点"),
            ):
                cx._pin(selected)

    def test_incomplete_or_unsupported_names_cannot_hide_a_duplicate(self):
        pg = {k: v for k, v in self.endpoint.items() if k != "database"}
        with (
            patch.object(cx, "_call", return_value=dict(connections=[pg])),
            self.assertRaisesRegex(ValueError, "数据库名"),
        ):
            reg.assemble(self.xls, self.project, self.alias, self.local)
        missing = pg | dict(name="other")
        items = [missing, self.endpoint, pg | dict(type="other", name="unsupported")]
        with patch.object(cx, "_call", return_value=dict(connections=items)):
            found = cx.endpoints(self.local)
            self.assertFalse(found[0]["pin"])
            self.assertFalse(found[2]["pin"])
            self.assertEqual(found[1]["pin"], self.raw["links"]["reporting"]["pin"])
            self.assertNotIn("NEVEREXPOSE", str(found))
            self.assertEqual(
                reg.assemble(self.xls, self.project, self.alias, self.local), self.raw
            )
            items.append(pg | dict(name="db_only"))
            with self.assertRaisesRegex(ValueError, "同名"):
                reg.assemble(self.xls, self.project, self.alias, self.local)
        for change in (
            dict(port=True),
            dict(host=None),
            dict(database=[]),
            dict(port=-1),
        ):
            with (
                patch.object(cx, "_call", return_value=dict(connections=[pg | change])),
                self.assertRaisesRegex(ValueError, "连接标识"),
            ):
                cx.endpoints(self.local)

    def test_metadata_schema_and_endpoint_pins(self):
        good = self.schema(self.view["table"])
        for patch_schema in (
            {},
            dict(schema="other"),
            dict(connection="changed"),
            dict(table="other"),
            dict(columns=[]),
        ):
            with (
                self.subTest(changed=patch_schema),
                patch.object(
                    cx,
                    "_call",
                    side_effect=[
                        dict(connections=[self.endpoint]),
                        good | patch_schema,
                    ],
                ),
            ):
                if patch_schema:
                    with self.assertRaises(ValueError):
                        cx.inspect(self.profile, [self.view])
                else:
                    columns = cx.inspect(self.profile, [self.view])["loans"]
                    self.assertNotIn("NEVEREXPOSE", str(columns))
                    self.assertEqual(len(columns), 8)
        for items in (
            [],
            [self.endpoint, self.endpoint | dict(name="db_only")],
            [self.endpoint | dict(database="changed")],
            [self.endpoint | dict(port=1234)],
        ):
            with (
                self.subTest(items=len(items)),
                patch.object(
                    cx, "_call", return_value=dict(connections=items)
                ) as launch,
                self.assertRaisesRegex(ValueError, "端点"),
            ):
                try:
                    cx.read(self.profile, self.view, self.bounds, self.columns)
                finally:
                    self.assertEqual(launch.call_count, 1)

    def test_dialects_and_literal_restrictions(self):
        for engine, quote, cast in (
            ("mysql", chr(96), "CHAR"),
            ("sqlite", '"', "TEXT"),
            ("postgres", '"', "TEXT"),
        ):
            self.profile["links"]["reporting"]["dialect"] = engine
            sql = cx.select(self.profile, self.view, self.bounds, self.columns)
            expected = "CHAR CHARACTER SET utf8mb4" if engine == "mysql" else cast
            self.assertIn(f"CAST({quote}LOAN_BAL{quote} AS {expected})", sql)
            self.assertIn("COUNT(*) OVER ()", sql)
            self.assertIn("IN ('001')", sql)
            self.assertIn("'2026-03-31'", sql)
            self.assertIn("'B03'", sql)
            self.assertIn("LIMIT 20001", sql)
            self.assertNotIn("RISK_CLASS", sql)
        for opts in (
            dict(batch="B'"),
            dict(orgs=["xxx"]),
            dict(day="20260331"),
            dict(where="true"),
        ):
            with self.assertRaises(ValueError):
                cx.select(self.profile, self.view, self.bounds | opts, self.columns)

    def test_exact_key_count_text_and_recheck_endpoint(self):
        row = dict(
            rp_0=self.bounds["day"],
            rp_1="001",
            rp_2="B03",
            rp_3="100000000000000000.01",
            rp_total="1",
        )
        data = dict(columns=list(row), connection="DB_Only", rows=[row], row_count=1)
        pin = dict(connections=[self.endpoint])
        with patch.object(cx, "_call", side_effect=[pin, data, pin]) as launch:
            out = cx.read(self.profile, self.view, self.bounds, ["LOAN_BAL"])
            self.assertEqual(out[0]["LOAN_BAL"], row["rp_3"])
            self.assertEqual(launch.call_count, 3)
            cmd = launch.call_args_list[1].args
            self.assertEqual(
                cmd[1], ["query", "DB_Only", "--timeout", "12s", "--limit", "2000"]
            )
            self.assertEqual(
                cmd[2],
                cx._page_sql(
                    cx.select(self.profile, self.view, self.bounds, self.columns),
                    "postgres",
                    2000,
                    0,
                ),
            )
        for changes in (
            dict(row_count=2),
            dict(columns=[]),
            dict(connection="wrong"),
            *(
                dict(rows=[row | patch_row])
                for patch_row in (
                    dict(rp_1="002"),
                    dict(rp_total="3"),
                    dict(rp_3=1.1),
                    dict(rp_0="2026-01-31"),
                    dict(rp_2="B02"),
                    dict(extra="foo"),
                )
            ),
        ):
            with (
                self.subTest(changed=changes),
                patch.object(cx, "_call", side_effect=[pin, data | changes, pin]),
                self.assertRaises(ValueError),
            ):
                cx.read(self.profile, self.view, self.bounds, self.columns)
        with (
            patch.object(cx, "_call", side_effect=[pin, data, dict(connections=[])]),
            self.assertRaisesRegex(ValueError, "端点"),
        ):
            cx.read(self.profile, self.view, self.bounds, self.columns)

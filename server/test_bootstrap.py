"""Workspace upgrades and scratch trials use a single atomic schema transaction."""

import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import bootstrap, operations, workbench


class Bootstrap(TestCase):
    def test_migration_stays_inside_transaction(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("BEGIN IMMEDIATE")
        bootstrap.install(
            db,
            """
        CREATE TABLE a(k TEXT);CREATE TABLE b(k TEXT);
        -- trigger statements contain internal semicolons
        CREATE TRIGGER t AFTER INSERT ON a BEGIN
          INSERT INTO b VALUES('abc;def');
          INSERT INTO b VALUES(NEW.k);
        END;
        INSERT INTO a VALUES ('first')
        """,
        )
        self.assertEqual(db.execute("SELECT * FROM b").fetchall(), [("abc;def",), ("first",)])
        self.assertTrue(db.in_transaction)
        db.rollback()
        self.assertFalse(db.execute("SELECT name FROM sqlite_master").fetchall())

    def test_failed_startup_cannot_partially_update_project(self):
        with TemporaryDirectory() as root:
            service = workbench.Workbench(root, seed_examples=False)
            service.workers.shutdown()
            with service.db() as db:
                db.execute("INSERT INTO tasks(id,project,status) VALUES('task','huadong','running')")

            def late_failure(db):
                self.assertTrue(db.in_transaction)
                db.execute("CREATE TABLE broken(id INTEGER)")
                raise ValueError("stop upgrade")

            with (
                patch.object(operations, "backfill", late_failure),
                self.assertRaisesRegex(ValueError, "stop upgrade"),
            ):
                workbench.Workbench(root, seed_examples=False)
            with service.db() as db:
                self.assertEqual(db.execute("SELECT status FROM tasks").fetchone()[0], "running")
                self.assertFalse(db.execute("SELECT name FROM sqlite_master WHERE name='broken'").fetchall())
            service = workbench.Workbench(root, seed_examples=False)
            service.workers.shutdown()
            with service.db() as db:
                self.assertEqual(db.execute("SELECT status FROM tasks").fetchone()[0], "failed")
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

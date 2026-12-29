"""Exercise the desktop child shutdown pipe with a private temporary project."""

import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from http.client import HTTPConnection
from pathlib import Path
from queue import Queue
from threading import Thread
from time import sleep
from uuid import uuid4


class ParentPipe(unittest.TestCase):
    def test_exit_on_eof_and_publish_ready_after_bind(self):
        with tempfile.TemporaryDirectory(prefix="安装 验证 ") as folder:
            env = {k: v for k, v in os.environ.items() if not k.startswith("RESOFT_")}
            env.update(RESOFT_TOKEN=uuid4().hex, RESOFT_DATA_DIR=folder, RESOFT_OLLAMA_PORT="0")
            with subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-Es",
                    "-u",
                    "-X",
                    "utf8",
                    "-m",
                    "server.app",
                    "--port",
                    "0",
                    "--parent-pipe",
                ],
                cwd=Path(__file__).resolve().parents[1],
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ) as child:
                try:
                    output = Queue()
                    Thread(target=lambda: output.put(child.stdout.readline()), daemon=True).start()
                    match = re.fullmatch(rb"RESOFT_READY (\d+)\r?\n", output.get(timeout=15))
                    self.assertIsNotNone(match)
                    http = HTTPConnection("127.0.0.1", int(match[1]), timeout=5)
                    try:
                        http.request(
                            "GET", "/api/state", headers={"Authorization": "Bearer " + env["RESOFT_TOKEN"]}
                        )
                        response = http.getresponse()
                        self.assertEqual(response.status, 200)
                        self.assertTrue(json.loads(response.read())["projects"])
                    finally:
                        http.close()
                    child.stdin.close()
                    self.assertEqual(child.wait(timeout=10), 0)
                    self.assertNotIn(b"Fatal Python error", child.stderr.read())
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait(timeout=4)
            db = sqlite3.connect(Path(folder) / "workbench.sqlite3")
            try:
                self.assertEqual(db.execute("PRAGMA quick_check").fetchone()[0], "ok")
            finally:
                db.close()

    def test_loopback_without_token_logs_local_api_notice(self):
        with tempfile.TemporaryDirectory(prefix="回环 提示 ") as folder:
            env = {k: v for k, v in os.environ.items() if not k.startswith("RESOFT_")}
            env.update(RESOFT_DATA_DIR=folder, RESOFT_OLLAMA_PORT="0")
            with subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-Es",
                    "-u",
                    "-X",
                    "utf8",
                    "-m",
                    "server.app",
                    "--port",
                    "0",
                    "--parent-pipe",
                ],
                cwd=Path(__file__).resolve().parents[1],
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ) as child:
                try:
                    output = Queue()

                    def read_startup():
                        output.put([child.stdout.readline() for _ in range(3)])

                    Thread(target=read_startup, daemon=True).start()
                    lines = output.get(timeout=15)
                    self.assertRegex(lines[0], rb"RESOFT_READY \d+\r?\n")
                    self.assertIn("本机回环且未配置团队或令牌".encode(), lines[2])
                    child.stdin.close()
                    self.assertEqual(child.wait(timeout=10), 0)
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait(timeout=4)

    def test_loopback_notice_survives_ascii_stdout(self):
        with tempfile.TemporaryDirectory(prefix="回环 编码 ") as folder:
            env = {k: v for k, v in os.environ.items() if not k.startswith("RESOFT_")}
            env.update(
                RESOFT_DATA_DIR=folder,
                RESOFT_OLLAMA_PORT="0",
                PYTHONIOENCODING="ascii",
                PYTHONUTF8="0",
            )
            with subprocess.Popen(
                [
                    sys.executable,
                    "-u",
                    "-m",
                    "server.app",
                    "--port",
                    "0",
                    "--parent-pipe",
                ],
                cwd=Path(__file__).resolve().parents[1],
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ) as child:
                try:
                    output = Queue()

                    def read_ready():
                        output.put(child.stdout.readline())

                    Thread(target=read_ready, daemon=True).start()
                    ready = output.get(timeout=15)
                    self.assertRegex(ready, rb"RESOFT_READY \d+\r?\n")
                    sleep(0.4)
                    self.assertIsNone(child.poll())
                    child.stdin.close()
                    self.assertEqual(child.wait(timeout=10), 0)
                    self.assertNotIn(b"UnicodeEncodeError", child.stderr.read())
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait(timeout=4)

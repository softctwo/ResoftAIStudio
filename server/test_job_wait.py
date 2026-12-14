"""Wait on the real test service without flooding the SQLite writer with detail reads."""

import os
import time
from unittest import TestCase
from unittest.mock import Mock


def await_job(read, active=("queued", "running", "stopping"), *, timeout=None):
    # Hosted Windows disks may stall for longer than one full SQLite busy timeout.
    # Always inspect a terminal state, including when a read straddles the deadline.
    seconds = (90 if os.name == "nt" else 15) if timeout is None else timeout
    start = time.monotonic()
    delay = 0.01
    while True:
        row = read()
        if row["state"] not in active:
            return row
        elapsed = time.monotonic() - start
        if elapsed >= seconds:
            raise AssertionError(
                f"后台任务经过 {elapsed:.1f}s 仍未结束，状态 {row['state']}，"
                f"步骤 {row.get('step', '')}，已处理 {row.get('processed', 0)}"
            )
        time.sleep(min(delay, seconds - elapsed))
        delay = min(0.25, delay * 1.6)


class WaitStatusTests(TestCase):
    def test_always_return_actual_terminal_state(self):
        read = Mock(side_effect=[dict(state="queued"), dict(state="failed")])
        self.assertEqual(await_job(read)["state"], "failed")
        self.assertEqual(read.call_count, 2)
        self.assertEqual(await_job(lambda: dict(state="cancelled"), timeout=0)["state"], "cancelled")

    def test_report_stalled_step_without_payload(self):
        with self.assertRaisesRegex(AssertionError, "running.*检查材料.*19") as e:
            await_job(
                lambda: dict(state="running", step="检查材料", processed=19, secret="private"), timeout=0
            )
        self.assertNotIn("private", str(e.exception))

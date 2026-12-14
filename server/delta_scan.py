"""Scan expensive material outside the project database transaction, then repeat all version and access checks."""

from __future__ import annotations
import json
import threading
import time
import weakref
from contextvars import ContextVar
from collections import OrderedDict


MAX_BYTES = 8 * 1024 * 1024
# Amount lookups, field stages/replacements, replay, trial alignment, candidate and returned workbook.
MAX_SCANS = 20
TTL = 300
_recent = weakref.WeakKeyDictionary()
_lock = threading.Lock()
_request = ContextVar("delta_scans", default=None)


class NeedScan(Exception):
    def __init__(self, key, scan):
        super().__init__("需要核实底稿")
        self.key = key
        self.scan = scan


def cache(service, key, data=None):
    now = time.monotonic()
    with _lock:
        entries = _recent.setdefault(service, OrderedDict())
        for known in list(entries):
            if now - entries[known][0] >= TTL:
                del entries[known]
        if data is not None and len(data) <= MAX_BYTES:
            entries[key] = (now, data)
            entries.move_to_end(key)
            while sum(len(v) for _, v in entries.values()) > MAX_BYTES or len(entries) > 16:
                entries.popitem(last=False)
        if key in entries:
            entries.move_to_end(key)
            return entries[key][1]


def get(service, key, scan, verify):
    current = _request.get()
    if current is None:
        return scan()
    data = current.get(key) or cache(service, key)
    if data is None:
        raise NeedScan(key, scan)
    # A cache hit never exempts the operation from checking the current file bytes.
    verify()
    current[key] = data
    return json.loads(data)


def run(service, work):
    prepared = {}
    token = _request.set(prepared)
    try:
        # Enter the normal handler again from the beginning
        # to check project, owner, source validity, material bytes and the optimistic revision.
        for _ in range(MAX_SCANS + 1):
            try:
                return work()
            except NeedScan as need:
                key, scan = need.key, need.scan
            if key in prepared or len(prepared) >= MAX_SCANS:
                break
            value = scan()
            data = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
            prepared[key] = data
            cache(service, key, data)
        raise ValueError("核实过程中调查范围有变化，请重新预检")
    finally:
        _request.reset(token)

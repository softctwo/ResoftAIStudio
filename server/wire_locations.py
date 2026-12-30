"""Read-only XML locations in compressed, bounded groups next to a batch's existing local results."""

from __future__ import annotations

import json
import zlib

BATCH = 256
LIMIT = 512 * 1024


class Writer:
    def __init__(self, db, side):
        db.execute("""CREATE TABLE IF NOT EXISTS xml_locations(
                   side INTEGER, first INTEGER, last INTEGER, records BLOB,
                   PRIMARY KEY(side,first)) WITHOUT ROWID""")
        self.db = db
        self.side = side
        held = db.execute("SELECT coalesce(max(last),0) FROM xml_locations WHERE side=?", (side,)).fetchone()[0]
        self.kept = held
        self.first = held + 1
        self.entries = []
        self.size = 0

    def add(self, number, start, col, end, fields):
        if number <= self.kept:
            return
        if number != self.first + len(self.entries):
            raise ValueError("XML 记录序号不连续")
        record = json.dumps([start, col, end, fields], ensure_ascii=False, separators=(",", ":")).encode()
        if len(record) > LIMIT:
            raise ValueError("XML 记录定位超出单笔上限")
        if len(self.entries) >= BATCH or self.size + len(record) > LIMIT:
            self.flush()
        self.entries.append(record)
        self.size += len(record) + 1

    def flush(self):
        if not self.entries:
            return
        last = self.first + len(self.entries) - 1
        chunk = zlib.compress(b"\n".join(self.entries), 1)
        self.db.execute("INSERT INTO xml_locations VALUES(?,?,?,?)", (self.side, self.first, last, chunk))
        self.entries.clear()
        self.size = 0
        self.first = last + 1


class Reader:
    """One window per request. Validate the source digest before accessing the snapshot."""

    def __init__(self, db, side, spec, *, schema="main"):
        if schema not in ("main", "old"):
            raise ValueError("无法关联 XML 原件位置")
        self.schema = schema
        self.db = db
        self.side = int(side == "right")
        self.spec = spec
        self.first = 0
        self.last = 0
        self.lines = []

    def at(self, n):
        if not self.first <= n <= self.last:
            row = self.db.execute(
                f"SELECT first,last,records FROM {self.schema}.xml_locations WHERE side=? AND first<=? ORDER BY first DESC LIMIT 1",
                (self.side, n),
            ).fetchone()
            if not row or not row[0] <= n <= row[1] or row[1] - row[0] >= BATCH:
                raise ValueError("找不到 XML 对应的记录位置")
            self.first, self.last, blob = row
            try:
                decoder = zlib.decompressobj()
                content = decoder.decompress(blob, LIMIT + 1)
                if not decoder.eof or decoder.unused_data or len(content) > LIMIT:
                    raise ValueError("XML 定位数据不完整")
                self.lines = content.split(b"\n")
            except zlib.error:
                raise ValueError("XML 定位数据无法读取") from None
            if len(self.lines) != self.last - self.first + 1:
                raise ValueError("XML 定位序号不一致")
        try:
            start, col, end, values = json.loads(self.lines[n - self.first])
            fields = [
                dict(name=key, path=path, line=v[0], col=v[1], value=v[2])
                for key, path, v in zip(self.spec["names"], self.spec["xml"]["paths"], values, strict=True)
            ]
        except (TypeError, ValueError, IndexError, KeyError):
            raise ValueError("XML 字段位置与批次约定不符") from None
        return dict(number=n, start=start, col=col, end=end, fields=fields)

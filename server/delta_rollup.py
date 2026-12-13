"""Optional additive roll-up of independently identified movements in a source ledger."""

from __future__ import annotations
import hashlib
import sqlite3
from collections import Counter
from contextlib import closing
from decimal import Decimal

from . import reconciliation as rec
from .reconciliation import required, text

MAX_ID = 128
KEYS = 4


def options(raw, cfg):
    item = raw.get("aggregate")
    if not isinstance(item, dict) or item.get("method") != "sum":
        raise ValueError("明细汇总仅支持核实后的逐笔加总")
    fields = item.get("identity")
    if not isinstance(fields, list) or not 1 <= len(fields) <= KEYS:
        raise ValueError("请为每笔底稿流水选择 1 至 4 个标识列")
    fields = [required(f, 128, "请指定有效的明细标识列") for f in fields]
    if (
        len(set(fields)) != len(fields)
        or set(fields) <= set(cfg["keys"])
        or set(fields) & {cfg["amount"], cfg["day"], cfg["currency"]}
    ):
        raise ValueError("明细标识必须区分同一业务键的流水，不能重复、仅含调查键或使用金额、日期及币种")
    note = required(item.get("note"), 180, "请说明逐笔加总的范围、方向和冲销处理")
    if len(note) < 4 or not note.isprintable():
        raise ValueError("请说明逐笔加总的范围、方向和冲销处理，至少 4 字")
    expected = item.get("expected")
    if expected is not None and (type(expected) is not int or not 1 <= expected <= 1_000_000):
        raise ValueError("核对总行数应为 1 至 1,000,000 之间的整数")
    return dict(method="sum", identity=fields, note=note, expected=expected)


def signature(values):
    # Separators and leading zeroes inside a composite ID are significant.
    h = hashlib.sha256()
    for v in values:
        data = v.encode()
        h.update(len(data).to_bytes(4, "big"))
        h.update(data)
    return h.digest()


def feed(hasher, n, identity, raw):
    hasher.update(n.to_bytes(8, "big"))
    hasher.update(identity)
    hasher.update(raw.encode("utf-8"))
    hasher.update(b"\0")


def mark(row, reason, n, detail=""):
    if not row:
        return
    errs = row.setdefault("violations", {})
    errs[reason] = errs.get(reason, 0) + 1
    if "error" not in row:
        row["error"] = reason
        row["observed"] = f"第 {n} 行" + (" · " + detail[:54] if detail else "")


def positions(cfg, pos):
    try:
        return [pos[h] for h in cfg["aggregate"]["identity"]]
    except KeyError:
        raise ValueError("明细标识列不在所选工作表中，请重新指定") from None


def scan(data, cfg, pos, stats, index, rows):
    from .delta_lookup import day_value

    identity = positions(cfg, pos)
    expected = cfg["aggregate"]["expected"]
    key_pos = [pos[k] for k in cfg["keys"]]
    a = pos[cfg["amount"]]
    c = pos.get(cfg["currency"])
    t = pos.get(cfg["day"])
    report_day = cfg["reportDay"]
    unit = rec.UNITS[cfg["unit"]]
    totals = {r: Counter() for r in rows}
    fingerprints = {r: hashlib.sha256() for r in rows}
    stats.update(duplicates=0, badIds=0, otherDay=0)
    # Temporary non-persistent index. It contains hashes and row locators, never the source values.
    with closing(sqlite3.connect("")) as db:
        db.executescript("""
            PRAGMA journal_mode=OFF;
            PRAGMA synchronous=OFF;
            PRAGMA cache_size=-16384;
            CREATE TABLE seen (id BLOB PRIMARY KEY, ref TEXT, n INTEGER) WITHOUT ROWID;
        """)
        cur = db.cursor()
        for n, values in data:
            stats["read"] += 1
            key = tuple(values[i].strip() for i in key_pos)
            record = index.get(key)
            if not all(key):
                stats["empty"] += 1
                record = None
            elif not record:
                stats["outside"] += 1
            ref = record["ref"] if record else ""
            x = rows.get(ref)
            day = day_value(values[t].strip()) if t is not None else report_day
            if cfg["onlyDay"] and day and day != report_day:
                if x:
                    stats["filtered"] += 1
                    x["filtered"] += 1
                else:
                    stats["otherDay"] += 1
                continue
            if x:
                x["hits"] += 1
                if len(x["lines"]) < 6:
                    x["lines"].append(n)
                x["last"] = n
            ids = [values[i].strip() for i in identity]
            if not all(ids) or any(len(v) > MAX_ID or not v.isprintable() for v in ids):
                mark(x, "流水标识无效", n, "空白、超长或含控制字符")
                stats["badIds"] += 1
                continue
            unique = signature(ids)
            # A duplicate can be outside the investigation, or occur before the selected row.
            cur.execute("INSERT OR IGNORE INTO seen VALUES(?,?,?)", (unique, ref, n))
            if not cur.rowcount:
                stats["duplicates"] += 1
                prior, first = cur.execute("SELECT ref,n FROM seen WHERE id=?", (unique,)).fetchone()
                mark(x, "流水标识重复", n, f"与第 {first} 行重复")
                if prior and prior != ref:
                    mark(rows[prior], "流水标识重复", first, f"与第 {n} 行重复")
                continue
            if not x:
                continue
            code = values[c].strip() if c is not None else cfg["fixed"]
            original = values[a].strip()
            num = rec.numeric(original)
            if day != report_day:
                mark(x, "日期不符" if day else "日期无效", n, values[t].strip() or "日期为空")
            elif code != x["currency"] or not code:
                mark(x, "币种不符", n, code or "币种为空")
            elif num is None:
                mark(x, "金额无效", n, original or "金额为空")
            else:
                s = totals[ref]
                s["raw"] += num
                s["positive" if num > 0 else "negative" if num < 0 else "zeros"] += num if num != 0 else 1
                feed(fingerprints[ref], n, unique, original)
                examples = x.setdefault("examples", [])
                example = dict(line=n, ids=ids, raw=original, value=text(num * unit))
                if len(examples) < 3:
                    examples.append(example)
                else:
                    examples[-1] = example
    if expected is not None and stats["read"] != expected:
        raise ValueError(f"底稿有 {stats['read']} 条非空数据，和确认的 {expected} 条不符，请核实取数完整性")
    for ref, x in rows.items():
        if x.get("error") or not x["hits"]:
            x.pop("examples", None)
            continue
        s = totals[ref]
        up = Decimal(s["positive"]) * unit
        down = Decimal(s["negative"]) * unit
        x.update(
            raw=text(s["raw"]),
            value=text(s["raw"] * unit),
            positive=text(up),
            negative=text(down),
            gross=text(up - down),
            offset=text(min(up, -down)),
            zeros=s["zeros"],
            fingerprint=fingerprints[ref].hexdigest(),
        )

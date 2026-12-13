"""External-memory ledger reconciliation. Monetary values never pass through binary floats."""

from __future__ import annotations

import datetime
import json
import re
import sqlite3
from collections import Counter
from decimal import Decimal, localcontext
from itertools import groupby

from . import data_enhanced, materials, batch_conditions
from .workbench import checked

UNITS = {
    "分": Decimal(".01"),
    "元": Decimal(1),
    "千元": Decimal(1000),
    "万元": Decimal(10000),
    "亿元": Decimal(100000000),
}
SIDES = ("left", "right")
NAMES = {"left": "本次", "right": "基准"}
MONEY = re.compile(r"[+-]?(?:[0-9]{1,24}|[0-9]{1,3}(?:,[0-9]{3}){1,7})(?:\.[0-9]{1,8})?")
CURRENCY = {
    "ccy",
    "currency",
    "currencycode",
    "currencytype",
    "ccycd",
    "ccycode",
    "币种",
    "币种代码",
    "币种编码",
    "货币代码",
    "货币种类",
    "bz",
}
DATES = {
    "asofdate",
    "reportdate",
    "reportingdate",
    "datadate",
    "statdate",
    "rptdate",
    "sjrq",
    "数据日期",
    "报送日期",
    "报表日期",
    "业务日期",
    "统计日期",
}
OK = ("一致", "容差内")
TIPS = {
    "报文字段无效": "检查原始报文、必填要求和日期数值格式，无效值不能按一致或零处理。",
    "币种不符": "核对机构与业务键的币种代码及口径，禁止将不同币种直接相减。",
    "主键缺失": "检查主键字段空值、拼接逻辑和文件导出格式。空值不能作为同一业务记录的依据。",
    "主键重复": "核实业务粒度、关联表一对多关系和重复装载。请按两侧原始行排查，未将重复行合并成同一笔。",
    "分组缺失": "检查机构、币种等汇总字段的空值与字典映射，确认分组口径完整。",
    "金额无效": "排查空值、科学计数法、精度和千分位。该金额未按零计入，相关合计不可用。",
    "本次缺失": "回查本次取数范围、装载分区和过滤条件，确认基准记录是否应在本次出现。",
    "基准缺失": "核实本次新增记录、历史漏报或编码差异，查看主键和历史版本。",
    "金额差异": "按源账余额、取数日期、符号、舍入与汇率逐项核实。差额按本次减基准计算。",
    "疑似单位偏差": "换算到元后仍有固定倍数偏差，请检查取数单位、字典和 ETL 中重复换算的可能。",
    "符号相反": "两侧绝对值相等、正负相反，请核对借贷方向及红字冲销规则。",
    "维度差异": "相同主键对应不同汇总维度，请核对机构归属或币种映射。",
    "属性差异": "主键匹配后仍有属性取值不一致，请复核代码转换、空值和字段口径。",
    "规则未通过": "本次记录触发质量规则。查看规则编号、预期口径和行号后再做归因。",
    "笔数差异": "本组笔数不一致，即使净额相等也需追查漏数、重复或汇总粒度。",
    "容差内": "差额非零且未超过指定容差。可在汇总核对中复核累计差额。",
    "一致": "按本批次配置的字段与规则未检出差异。请确认核对范围与实际报送范围一致。",
    "已移除": "上版仅本次出现，本版双方都没有该主键。请确认删除合理性，不能据此判定修复。",
}
_SCHEMA = """
CREATE TABLE raw(side INTEGER, line INTEGER, k TEXT, g TEXT, raw TEXT, amount TEXT, fields TEXT,
                 miss INTEGER, badgroup INTEGER, PRIMARY KEY(side,line)) WITHOUT ROWID;
CREATE TABLE checks(k TEXT, line INTEGER, rule TEXT, actual TEXT, expected TEXT);
CREATE TABLE unique_keys(rule TEXT, value TEXT, line INTEGER);
CREATE TABLE results(k TEXT PRIMARY KEY, g TEXT, reason TEXT, flag INTEGER, lc INTEGER, rc INTEGER,
  lv TEXT,rv TEXT,delta TEXT,ll INTEGER,rl INTEGER, tags TEXT, change TEXT,prior TEXT,
  failures INTEGER, ord TEXT);
CREATE TABLE rollups(k TEXT PRIMARY KEY,g TEXT,reason TEXT,flag INTEGER,lc INTEGER,rc INTEGER,
  lv TEXT,rv TEXT,delta TEXT,ll INTEGER,rl INTEGER,tags TEXT,change TEXT,prior TEXT,
  failures INTEGER,ord TEXT);
"""


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def numeric(value):
    if not MONEY.fullmatch(value):
        return None
    return Decimal(value.replace(",", ""))


def text(value):
    if value is None:
        return None
    if not value:
        return "0"
    return format(value, "f").rstrip("0").rstrip(".") if value.as_tuple().exponent < 0 else str(value)


def required(value, limit, message="请完成必填信息"):
    value = checked(value, limit)
    if not value or "\n" in value or "\r" in value:
        raise ValueError(message)
    return value


def _pair(value, optional=False):
    if not isinstance(value, dict):
        raise ValueError("请选择两侧对应的字段")
    return {
        side: (
            checked(value.get(side, ""), 128)
            if optional
            else required(value.get(side), 128, "请选择两侧对应字段")
        )
        for side in SIDES
    }


def _pairs(body, name, minimum, maximum):
    items = body.get(name, [])
    if not isinstance(items, list) or not minimum <= len(items) <= maximum:
        raise ValueError(f"该项需配置 {minimum} 至 {maximum} 对核对字段")
    pairs = [_pair(item) for item in items]
    for side in SIDES:
        if len(set(p[side] for p in pairs)) != len(pairs):
            raise ValueError("同一组内的核对字段不可重复")
    return pairs


def _rules(value):
    if not isinstance(value, list) or len(value) > 50:
        raise ValueError("单批次可配置最多 50 条质量规则")
    result = []
    for rule in value:
        if not isinstance(rule, dict):
            raise ValueError("请检查规则格式")
        result.append(
            {
                k: checked(rule.get(k, ""), n)
                for k, n in (
                    ("id", 50),
                    ("message", 250),
                    ("field", 64),
                    ("arg", 400),
                    ("check", 30),
                    ("reference", 250),
                    ("severity", 10),
                )
            }
        )
    if sum(r["check"] in ("unique", "unique_with") for r in result) > 5:
        raise ValueError("每批最多 5 条独立唯一性检查")
    data_enhanced.validate_rules(result)
    return result


def configure(db, project, body):
    if not isinstance(body, dict):
        raise ValueError("请先配置核对口径")
    name = required(body.get("name"), 96, "请填写批次名称")
    date = checked(body.get("date"), 10)
    try:
        if datetime.date.fromisoformat(date).isoformat() != date:
            raise ValueError
    except ValueError:
        raise ValueError("请指定有效的报送日期") from None
    scheme = body.get("scheme")
    mode = body.get("mode")
    if scheme not in ("历史报送", "跨制度", "双轨并行") or mode not in ("detail", "total"):
        raise ValueError("请选择核对场景和粒度")
    detail = mode == "detail"
    keys = _pairs(body, "keys", 1 if detail else 0, 10 if detail else 0)
    groups = _pairs(body, "groups", 0 if detail else 1, 8)
    fields = _pairs(body, "fields", 0, 12 if detail else 0)
    value, units, dates = (
        _pair(body.get("value")),
        _pair(body.get("units")),
        _pair(body.get("dates", {}), True),
    )
    config = dict(
        name=name,
        date=date,
        scheme=scheme,
        mode=mode,
        keys=keys,
        groups=groups,
        fields=fields,
        value=value,
        units=units,
        dates=dates,
        rules=_rules(body.get("rules", [])),
    )
    for label in ("tolerance", "groupTolerance"):
        amount = numeric(checked(body.get(label, "0"), 36))
        if amount is None or amount < 0:
            raise ValueError("请填写非负金额容差，最多 8 位小数，单位为元")
        config[label] = text(amount)
    docs = {}
    for side in SIDES:
        item = body.get(side)
        if not isinstance(item, dict) or units[side] not in UNITS:
            raise ValueError("请指定材料和金额单位")
        if value[side] in {p[side] for p in keys + groups + fields}:
            raise ValueError("金额字段不能同时作为主键、汇总或属性字段")
        if set(p[side] for p in fields) & set(p[side] for p in keys + groups):
            raise ValueError("属性比对无需重复选择主键和汇总字段")
        docs[side] = materials.get(db, project, item.get("id"))
        config[side] = materials.select(docs[side], item)
    # Two worksheets of the same file are legitimate independent sources.
    config["sameSource"] = (
        docs["left"]["sha"] == docs["right"]["sha"] and config["left"]["sheet"] == config["right"]["sheet"]
    )
    return config


def _canonical(col):
    return re.sub(r"[_\s-]+", "", col).casefold()


def _input_value(v, line):
    v = v.strip()
    if len(v) > 512:
        raise ValueError(f"第 {line} 行核对字段过长，单值最多 512 字")
    return v


def _ingest(dest, service, project, config, doc, side, progress, currencies, scope):
    first = side == "left"
    name = NAMES[side]
    unit = UNITS[config["units"][side]]
    if config.get("grid"):
        from . import report_grids

        source = report_grids.table(dest, service, project, doc, config, side)
    else:
        source = materials.table(service, project, doc, config[side])
    with source as (header, rows):
        pos = {v: i for i, v in enumerate(header)}
        used = [
            config["value"][side],
            *[p[side] for p in config["keys"] + config["groups"] + config["fields"]],
        ]
        date_col = config["dates"][side]
        if date_col:
            used.append(date_col)
        unknown = set(used) - set(header)
        if unknown:
            raise ValueError(f"{name}材料缺少字段 {'、'.join(sorted(unknown)[:5])}，请核实表头和复测口径")
        if not date_col and any(_canonical(c) in DATES for c in header):
            raise ValueError(f"{name}材料含报送日期列，请指定日期字段，避免多个报送日混算")
        key_cols, group_cols, field_cols = (
            [pos[p[side]] for p in config[k]] for k in ("keys", "groups", "fields")
        )
        currency_cols = [pos[c] for c in header if _canonical(c) in CURRENCY and pos[c] not in group_cols]
        amt = pos[config["value"][side]]
        rules = config["rules"] if first else []
        compiled = data_enhanced.validate_rules(rules, [pos])
        checks = [
            (r, test) for r, test in zip(rules, compiled) if r["check"] not in ("unique", "unique_with")
        ]
        unique = [
            (r, [pos[c] for c in [r["field"]] + (r["arg"].split("|") if r["arg"] else [])])
            for r in rules
            if r["check"] in ("unique", "unique_with")
        ]
        index, invalid, missing = 0, 0, 0
        buffer, failed, distinct = [], [], []

        def flush():
            scope.flush(dest)
            dest.executemany("INSERT INTO raw VALUES(?,?,?,?,?,?,?,?,?)", buffer)
            dest.executemany("INSERT INTO checks VALUES(?,?,?,?,?)", failed)
            dest.executemany("INSERT INTO unique_keys VALUES(?,?,?)", distinct)
            buffer.clear()
            failed.clear()
            distinct.clear()

        for index, (line, row) in enumerate(rows, 1):
            if date_col:
                rawdate = row[pos[date_col]].strip()
                if rawdate not in (
                    config["date"],
                    config["date"].replace("-", ""),
                    config["date"].replace("-", "/"),
                    config["date"] + " 00:00:00",
                ):
                    raise ValueError(
                        f"{name}第 {line} 行与批次日期 {config['date']} 不符，请确认格式并按单一报送日拆分"
                    )
            for col in currency_cols:
                currencies.add(_input_value(row[col], line).casefold())
                if len(currencies) > 1:
                    raise ValueError("检测到多币种，请将币种列作为汇总维度后重新核对")
            groups = [_input_value(row[i], line) for i in group_cols]
            keys = [_input_value(row[i], line) for i in key_cols] if key_cols else groups
            fields = [_input_value(row[i], line) for i in field_cols]
            raw = _input_value(row[amt], line)
            amount = numeric(raw)
            k, g = dump(keys), dump(groups)
            if amount is None:
                invalid += 1
            if not all(keys):
                missing += 1
            buffer.append(
                (
                    int(not first),
                    line,
                    k,
                    g,
                    raw,
                    text(amount * unit) if amount is not None else None,
                    dump(fields),
                    int(not all(keys)),
                    int(not all(groups)),
                )
            )
            if checks:
                record = {h: v.strip() for h, v in zip(header, row)}
                active = scope.evaluate_line(line, dict(zip(header, row, strict=True))) if scope.rules else 0
                for r, test in checks:
                    mask = scope.bits.get(r["id"])
                    if mask and not active & mask:
                        continue
                    passed, expected = test(0, record)
                    if not passed:
                        failed.append((k, line, r["id"], record[r["field"]][:512], expected[:600]))
            for r, cols in unique:
                distinct.append((r["id"], dump([_input_value(row[i], line) for i in cols]), line))
            if index % 2000 == 0:
                flush()
                progress("读取" + name + "材料", index)
        flush()
        return dict(rows=index, missing=missing, invalid=invalid, columns=len(header))


def _check_distinct(db):
    if db.execute("SELECT 1 FROM unique_keys LIMIT 1").fetchone():
        db.executescript("""
          CREATE INDEX unique_values ON unique_keys(rule,value);
          INSERT INTO checks
            SELECT r.k,u.line,u.rule,substr(u.value,1,512),'重复出现 '||d.n||' 次'
            FROM unique_keys u JOIN (
                SELECT rule,value,count(*) n FROM unique_keys GROUP BY rule,value HAVING count(*)>1
            ) d USING(rule,value) JOIN raw r ON r.side=0 AND u.line=r.line;
        """)
    db.executescript("""
    DROP TABLE unique_keys;
    CREATE INDEX raw_key ON raw(k,side,line);
    CREATE INDEX raw_group ON raw(g,side,line);
    CREATE INDEX checks_key ON checks(k,line);
    CREATE INDEX checks_rule ON checks(rule);
    """)


def classify(lv, rv, tolerance):
    delta = lv - rv
    if abs(delta) <= tolerance:
        return "一致" if not delta else "容差内", text(delta), ""
    if lv == -rv:
        return "符号相反", text(delta), ""
    for factor in (100, 1000, 10000, 1000000, 100000000):
        if lv and rv and (lv == rv * factor or rv == lv * factor):
            note = "本次为基准" if lv == rv * factor else "基准为本次"
            return "疑似单位偏差", text(delta), f"{note}的 {factor:,} 倍"
    return "金额差异", text(delta), ""


class Total:
    def __init__(self):
        self.value = Decimal(0)
        self.valid = True

    def step(self, value):
        if value is None:
            self.valid = False
        else:
            self.value += Decimal(value)

    def finalize(self):
        return text(self.value) if self.valid else None


def _ordered(value):
    # SQLite numeric conversions round long amounts. Format a sortable 48-digit fixed-point absolute value.
    if value is None:
        return ""
    return str(int(abs(Decimal(value)) * Decimal("10000000000"))).zfill(50)


def _compare(db, cfg, groups, progress):
    """One row per business key. Never create an m×n join for duplicate keys."""
    is_total = cfg["mode"] == "total" or groups
    tol = Decimal(cfg["groupTolerance" if is_total else "tolerance"])
    by, table = ("g", "rollups") if groups else ("k", "results")
    currency_indices = [
        i for i, p in enumerate(cfg["groups"]) if any(_canonical(p[s]) in CURRENCY for s in SIDES)
    ]
    if is_total:
        rows = db.execute(f"""SELECT {by},side,count(*),min(line),money_sum(amount),max(badgroup),max(badgroup),
            {by},'[]' FROM raw GROUP BY {by},side ORDER BY {by},side""")
    else:
        rows = db.execute("""SELECT k,side,count(*),min(line),CASE WHEN count(*)=1 THEN max(amount) END,
          max(miss),max(badgroup),min(g),min(fields) FROM raw GROUP BY k,side ORDER BY k,side""")
    failure = db.execute("SELECT k,count(*) FROM checks GROUP BY k ORDER BY k") if not groups else iter(())
    record = next(failure, None)
    zero = (None, None, 0, None, None, False, False, None, None)
    counts = Counter()
    buffer = []

    def flush():
        db.executemany(f"INSERT INTO {table} VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", buffer)
        buffer.clear()

    for index, (k, cluster) in enumerate(groupby(rows, lambda r: r[0]), 1):
        items = {r[1]: r for r in cluster}
        a, b = items.get(0, zero), items.get(1, zero)
        lc, rc, lv, rv = a[2], b[2], a[4], b[4]
        errors = 0
        if record and k == record[0]:
            errors = record[1]
            record = next(failure, None)
        delta, tags, reasons = None, [], []
        if a[5] or b[5]:
            reasons.append("分组缺失" if is_total else "主键缺失")
        if not is_total and (lc > 1 or rc > 1):
            reasons.append("主键重复")
        if not lc or not rc:
            reasons.append("本次缺失" if not lc else "基准缺失")
        if not is_total and (a[6] or b[6]):
            reasons.append("分组缺失")
        if (lc and lv is None and (is_total or lc == 1)) or (rc and rv is None and (is_total or rc == 1)):
            reasons.append("金额无效")
        outcome = "一致"
        comparable = not (a[5] or b[5])
        if lc and rc and not is_total and lc == rc == 1 and not (a[5] or b[5]):
            if a[7] != b[7]:
                reasons.append("维度差异")
                if any(json.loads(a[7])[i] != json.loads(b[7])[i] for i in currency_indices):
                    comparable = False
                    tags.append("币种不同，未计算金额差")
            if a[8] != b[8]:
                reasons.append("属性差异")
                tags.extend(
                    pair["left"] + " 取值不同"
                    for pair, x, y in zip(cfg["fields"], json.loads(a[8]), json.loads(b[8]))
                    if x != y
                )
        if lv is not None and rv is not None and comparable:
            outcome, delta, note = classify(Decimal(lv), Decimal(rv), tol)
            if outcome not in OK:
                reasons.append(outcome)
            if note:
                tags.append(note)
        if groups and lc and rc and lc != rc:
            reasons.append("笔数差异")
        if errors:
            reasons.append("规则未通过")
        reason = reasons[0] if reasons else outcome
        counts[reason] += 1
        if len(reasons) > 1:
            tags.extend(reasons[1:])
        buffer.append(
            (
                k,
                a[7] or b[7],
                reason,
                int(bool(reasons)),
                lc,
                rc,
                lv,
                rv,
                delta,
                a[3],
                b[3],
                dump(tags),
                "首检" if reasons else "",
                "",
                errors,
                _ordered(delta),
            )
        )
        if index % 3000 == 0:
            flush()
            progress("汇总核对" if groups else "逐组核对" if is_total else "逐笔核对", index)
    flush()
    db.execute(f"CREATE INDEX {table}_reason ON {table}(reason)")
    db.execute(f"CREATE INDEX {table}_sort ON {table}(flag DESC,ord DESC,k)")
    return dict(counts)


def _regression(db, parent):
    db.executescript("""
       CREATE TABLE seen(k TEXT PRIMARY KEY) WITHOUT ROWID;
       INSERT INTO seen SELECT k FROM results WHERE flag=1;
    """)
    if not parent:
        return {}
    db.execute("ATTACH DATABASE ? AS prev", (parent.as_uri() + "?mode=ro",))
    history = (
        "prev.seen"
        if db.execute("SELECT 1 FROM prev.sqlite_master WHERE type='table' AND name='seen'").fetchone()
        else "(SELECT k FROM prev.results WHERE flag=1)"
    )
    db.executescript("""
       UPDATE results AS r SET
         prior=p.reason,
         change=CASE WHEN NOT r.flag THEN '未再检出'
           WHEN p.reason=r.reason AND p.lv IS r.lv AND p.rv IS r.rv AND p.lc=r.lc AND p.rc=r.rc
            AND p.tags=r.tags AND p.failures=r.failures AND p.g=r.g
            AND NOT EXISTS(
              SELECT g,raw,amount,fields,count(*) FROM main.raw WHERE k=r.k AND side=0 GROUP BY g,raw,amount,fields
              EXCEPT
              SELECT g,raw,amount,fields,count(*) FROM prev.raw WHERE k=r.k AND side=0 GROUP BY g,raw,amount,fields)
            AND NOT EXISTS(
              SELECT rule,actual,expected,count(*) FROM main.checks WHERE k=r.k GROUP BY rule,actual,expected
              EXCEPT
              SELECT rule,actual,expected,count(*) FROM prev.checks WHERE k=r.k GROUP BY rule,actual,expected)
            THEN '持续'
           ELSE '有变化' END
         FROM prev.results AS p WHERE p.k=r.k AND p.flag;
       UPDATE results SET change='新增' WHERE flag=1 AND change='首检';
       INSERT INTO results
         SELECT p.k,p.g,'已移除',0,0,0,NULL,NULL,NULL,NULL,NULL,'[]','已移除',p.reason,0,''
         FROM prev.results p WHERE p.flag=1 AND NOT EXISTS (SELECT 1 FROM results r WHERE r.k=p.k);
       CREATE INDEX results_change ON results(change);
    """)
    db.execute(f"UPDATE results SET change='复发' WHERE change='新增' AND k IN (SELECT k FROM {history})")
    db.execute(f"INSERT OR IGNORE INTO seen SELECT k FROM {history}")
    return dict(db.execute("SELECT change,count(*) FROM results WHERE change<>'' GROUP BY change"))


def calculate(path, service, project, config, docs, progress, parent=None, *, run=None):
    db = sqlite3.connect(path, uri=True)
    try:
        with localcontext() as context:
            context.prec = 64
            db.create_aggregate("money_sum", 1, Total)
            # This private scratch file only becomes visible after successful atomic publication.
            db.executescript(
                "PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA temp_store=FILE; PRAGMA cache_size=-16384;"
                + _SCHEMA
            )

            def finish(data):
                if run is not None and (data["diff"] or data["groupDiff"] or data["changes"].get("已移除")):
                    from . import delta_index

                    progress("按字段与现象整理待查项", 0)
                    delta_index.create(db, project, run["id"], config, progress)
                return data

            if config.get("wire"):
                from . import wire_engine

                return finish(wire_engine.calculate(db, service, project, config, docs, progress, parent))
            scope = batch_conditions.Coverage(db, config)
            profiles = {}
            currencies = set()
            for side in SIDES:
                progress("读取" + NAMES[side] + "材料", 0)
                profiles[side] = _ingest(
                    db, service, project, config, docs[side], side, progress, currencies, scope
                )
            progress("识别主键与质量规则", 0)
            _check_distinct(db)
            progress("核对两侧数据", 0)
            detail = _compare(db, config, False, progress)
            groups = _compare(db, config, True, progress) if config["mode"] == "detail" else detail
            rule_counts = dict(db.execute("SELECT rule,count(*) FROM checks GROUP BY rule"))
            progress("对照上版结果" if parent else "汇总核对结果", 0)
            changes = _regression(db, parent)
            condition_stats = scope.reconcile(
                db,
                parent,
                run["revision"] if run else 1,
                lambda: batch_conditions.earlier(service, project, run, config),
            )
            if parent and condition_stats:
                changes = dict(
                    db.execute("SELECT change,count(*) FROM results WHERE change<>'' GROUP BY change")
                )

            def flagged(counts):
                return sum(n for r, n in counts.items() if r not in OK)

            total = sum(detail.values())
            issues = flagged(detail)
            db.commit()
            return finish(
                dict(
                    **condition_stats,
                    profiles=profiles,
                    reasons=detail,
                    groups=groups,
                    ruleCounts=rule_counts,
                    changes=changes,
                    total=total,
                    matched=total - issues,
                    diff=issues,
                    groupCount=sum(groups.values()),
                    groupDiff=flagged(groups),
                    failures=sum(rule_counts.values()),
                )
            )
    finally:
        db.close()

"""Discover alternative output populations, enrichment keys and finer grains from a project's catalog."""

from __future__ import annotations

from collections import defaultdict, Counter
from itertools import groupby
import re
from . import customer, source_design, source_rank as rank, standard_spec as spec, volume_limits
from .reconciliation import required
from .workbench import checked

DAY = re.compile(
    r"(?:报告|报送|统计|业务|数据|基准|记账|交易|截止|起息|开户|结算|到期)(?:日|日期)|日期|时点|date|as_of|(?:^|_)dt(?:_|$)",
    re.I,
)
PERIOD = re.compile(r"报告日|报送日|数据日|统计日|业务日|基准日|as_of|report_date|data_dt|biz_date", re.I)
CCY = re.compile(r"币种|货币|currency|ccy", re.I)
SYSTEM = re.compile(r"(?:来源|源|业务|渠道)系统|(?:source|src)_(?:system|sys)", re.I)
AMOUNT = re.compile(
    r"金额|本金|余额|利息|费用|利费|发生额|估值|面额|成本|amount|principal|balance|interest|(?:^|_)(?:amt|bal|fee)(?:_|$)",
    re.I,
)
SUM = re.compile(r"汇总|合计|累计|总额|总余额|总笔数|日均|合并|净额|\bsum\s*[(（]", re.I)
DETAIL = re.compile(
    r"流水|分录|还款计划|还款明细|付息明细|明细流水|(?:^|_)(?:txn|flow|journal|transaction)(?:_|$)", re.I
)
DIMENSION = re.compile(
    r"主数据|客户资料|客户主档|客户信息|客户档案|码表|字典表|机构信息|客户基本信息|机构主档|(?:^|_)(?:dim|cif|dictionary)(?:_|$)",
    re.I,
)
ARCHIVE = re.compile(
    r"历史|备份|临时|归档|过渡|废弃|停用|镜像|(?:^|_)(?:hist|history|temp|tmp|archive|bak|backup|old)(?:_|$)",
    re.I,
)
CONTEXTS = (
    "贷款",
    "信贷",
    "存款",
    "借据",
    "票据",
    "债券",
    "客户",
    "同业",
    "交易",
    "资金",
    "拆借",
    "机构",
    "理财",
    "持仓",
    "回购",
    "租赁",
    "授信",
    "担保",
    "账户",
    "结算",
    "小微",
    "网贷",
    "委托",
    "支付",
    "合同",
    "余额",
    "外汇",
    "衍生品",
    "信托",
)
UNIT = re.compile(
    r"[\[（(【]\s*(人民币)?(亿元|万元|千元|元|分|角|厘|百分比|%|‰|基点|bp)\s*[\]）)】]|(?:^|_)(fen|yuan|cents?|wan)(?:_|$)",
    re.I,
)
HARD_LIMIT = 12


def unit(field, name):
    hits = set()
    for _, zh, en in UNIT.findall(field) + UNIT.findall(name):
        hits.add(
            zh or {"fen": "分", "yuan": "元", "cent": "分", "cents": "分", "wan": "万元"}.get(en.lower(), en)
        )
    if len(hits) > 1:
        return "冲突"
    return next(iter(hits), "")


def tokens(field, name):
    pairs = set(rank.tokens(field, name))
    left = UNIT.sub("", field)
    right = UNIT.sub("", name)
    f, n = rank.aliases(left, right)
    if f and len(f) > 2:
        pairs.add((4, f))
    if n and len(n) >= 2:
        pairs.add((5, n))
    return pairs


def temporal(t):
    return bool(PERIOD.search(t["field"] + " " + t["name"]))


def family(t):
    typ = rank.dtype(t["type"])
    return typ.family if typ else ""


def money(t):
    return family(t) in ("int", "decimal") and bool(AMOUNT.search(t["field"] + " " + t["name"]))


COUNT_UNITS = {
    "借据": ("loan", "drawdown", "iou"),
    "合同": ("contract",),
    "交易": ("transaction", "txn"),
    "流水": ("flow",),
    "账户": ("account", "acct"),
    "票据": ("bill",),
    "凭证": ("voucher",),
}


def count_topic(t):
    """Require a known business object. Never count detail rows for an unspecified metric."""
    if family(t) not in ("int", "decimal") or t["key"].upper() in ("Y", "是", "1") or t["domain"]:
        return ""
    title = rank.label(t["name"])
    en = rank.label(t["field"])
    found = set()
    for obj, names in COUNT_UNITS.items():
        if re.fullmatch(r"(?:贷款)?" + obj + r"(?:总)?(?:笔数|数量|数)(?:\(笔\))?", title):
            found.add(obj)
        if any(en in (word + "_count", word + "_cnt") for word in names):
            if not title or obj in title:
                found.add(obj)
            elif title:
                return ""
    if len(found) != 1:
        return ""
    obj = found.pop()
    if title and not re.fullmatch(r"(?:贷款)?" + obj + r"(?:总)?(?:笔数|数量|数)(?:\(笔\))?", title):
        return ""
    return obj


def count_key(obj, field, name):
    if not obj:
        return False
    title = rank.label(name)
    ident = rank.label(field)
    if title:
        return bool(re.fullmatch(r"(?:贷款)?" + obj + r"(?:号|编号|号码|编码|标识|序号|id)", title))
    return any(ident == w + s for w in COUNT_UNITS[obj] for s in ("_no", "_number", "_id", "_num"))


def focus_terms(text):
    norm = rank.label(text)
    return {k for k in CONTEXTS if k in norm} | {
        v
        for v in re.findall("[a-z0-9]+", norm)
        if len(v) >= 3 and v not in ("rpt", "tab", "ods", "dwd", "int")
    }


def column(r):
    return dict(
        field=r["field"],
        name=r["name"],
        type=r["datatype"],
        nullable=r["nullable"],
        key=r["is_key"],
        domain=r["domain"],
        line=r["line"],
        change=r["level"],
        note=r["note"][:300],
        definition=spec.digest(r["note"]),
    )


def inputs(book, tid):
    fields = book.fields[tid]
    limit = volume_limits.table_fields()
    if not 1 <= len(fields) <= limit:
        raise ValueError(f"单张目标表支持 1 至 {limit} 个字段，请按实际接口粒度核实目标定义")
    if any(not k or book.invalid.get((1, (k,))) for k in fields):
        raise ValueError("目标字段ID须唯一且非空，请先检查标准接口表")
    return [
        dict(
            id=k,
            line=n,
            field=r[2],
            name=r[3],
            type=r[4],
            key=r[5],
            required=r[6],
            domain=r[7],
            usage=r[8],
            rule="",
            aux=False,
        )
        for k, (n, r) in fields.items()
    ]


def context(db, project, body):
    from . import interviews

    book, raw = interviews._load(db, project)
    if type(body.get("version")) is not int or book.version != body["version"]:
        raise ValueError("Mapping 已换版，请重新载入")
    tid = required(body.get("target"), 200, "请选择监管集市或报送接口表")
    if tid not in book.tables or book.invalid.get((0, (tid,))):
        raise ValueError("未在本项目定位到唯一目标表，请重新选择")
    specrow = book.tables[tid]
    if not specrow[1]:
        raise ValueError("请先补充目标物理表名")
    targets = inputs(book, tid)
    purpose = checked(body.get("purpose", ""), 400)
    assets = [
        source_design.source_info(customer.version(db, project, r["id"]))
        for r in source_design.assets(db, project)
    ]
    if not assets:
        raise ValueError("请先在本项目导入各上游系统的客户元数据")
    pins = dict(
        version=book.version,
        digest=book.digest,
        target=tid,
        table=specrow[1],
        label=specrow[2],
        purpose=purpose,
        assets=assets,
    )
    token = spec.digest(["discovery-v1", project, pins])
    return book, raw, targets, pins | dict(token=token)


def scene_profile(targets):
    keys = set()
    all_keys = set()
    amount = set()
    index = defaultdict(set)
    for i, t in enumerate(targets):
        for word in tokens(t["field"], t["name"]):
            index[word].add(i)
        if t["key"].upper() in ("Y", "是", "1"):
            all_keys.add(i)
            if (
                not temporal(t)
                and not SYSTEM.search(t["field"] + " " + t["name"])
                and not CCY.search(t["field"] + " " + t["name"])
            ):
                keys.add(i)
        if money(t):
            amount.add(i)
    counts = {i: obj for i, t in enumerate(targets) if (obj := count_topic(t))}
    return dict(keys=keys, declared=all_keys, amount=amount, index=index, counts=counts)


def find(index, r):
    found = set()
    for token in tokens(r["field"], r["name"]):
        found.update(index.get(token, ()))
    return found


def score_table(asset, name, label, rows, targets, profile, topic, ident):
    hit = Counter()
    strong = set()
    pks = []
    covered = set()
    matches = set()
    income = []
    count_evidence = set()
    size = 0
    for r in rows:
        size += 1
        if not label:
            label = r["table_label"]
        found = find(profile["index"], r)
        if r["is_key"] == "Y":
            pks.append(r["field"])
            covered.update(found)
            if not found:
                income.append(r["field"])
                count_evidence.update(
                    i for i, obj in profile["counts"].items() if count_key(obj, r["field"], r["name"])
                )
        if not found:
            continue
        hit.update(found)
        for j in found:
            t = targets[j]
            if rank.name_match(t, r)[0] >= 3:
                strong.add(j)
            if not rank.type_check(t["type"], r["datatype"]):
                matches.add(j)
    h = set(hit)
    keys = profile["keys"]
    key_hits = keys & h
    amount = profile["amount"] & h
    same = key_hits & covered
    extras = [v for v in income if not PERIOD.search(v)]
    text = name + " " + label
    terms = sorted(topic & focus_terms(text))
    risk = []
    if size > 4096:
        risk.append("表过宽")
    if any(ARCHIVE.search(v) for v in (name, label, asset["system"])):
        risk.append("历史或中间表")
    if not pks:
        risk.append("未声明主键")
    if len(key_hits) != len(keys):
        risk.append("目标主体键不全")
    ambiguous = sum(v > 1 for v in hit.values())
    if ambiguous:
        risk.append("同一目标命中多列")
    if not keys:
        risk.append("目标业务键待定")
    if extras:
        risk.append("存在额外主键")
    if key_hits and (amount or count_evidence) and (extras or DETAIL.search(name) or DETAIL.search(label)):
        role = "明细汇总"
    elif keys and keys <= h and h - key_hits and (same or amount or terms) and not extras:
        role = "出数候选"
    elif h and pks and (not key_hits or (DIMENSION.search(name) or DIMENSION.search(label))):
        role = "补充属性"
    elif key_hits and extras:
        role = "粒度待核"
    elif not keys and len(h) >= 2:
        role = "粒度待核"
    elif h:
        role = "待核实"
    else:
        role = "其他表"
    if role == "出数候选" and not same:
        risk.append("来源键待核")
    if (
        role == "出数候选"
        and not amount
        and (profile["amount"] or profile["counts"])
        and (DIMENSION.search(name) or DIMENSION.search(label))
    ):
        role = "补充属性"
    return dict(
        id=ident,
        asset=asset["id"],
        system=asset["system"],
        version=asset["version"],
        table=name,
        label=label,
        role=role,
        columns=size,
        keys=pks[:12],
        keyMatches=len(key_hits),
        declaredHits=len(profile["declared"] & h),
        declaredConfirmed=len(profile["declared"] & covered),
        keyConfirmed=len(same),
        extra=extras[:8],
        hits=len(h),
        semantic=len(strong),
        compatible=len(matches),
        amounts=len(amount),
        countTopics=len(count_evidence),
        ambiguous=ambiguous,
        topic=terms,
        risks=risk,
    )


def order(t):
    return (
        "历史或中间表" in t["risks"],
        t["columns"] > 4096,
        ("出数候选", "明细汇总", "补充属性", "粒度待核", "待核实", "其他表").index(t["role"]),
        -t["keyConfirmed"],
        -t["keyMatches"],
        -len(t["topic"]),
        -t["semantic"],
        -t["amounts"],
        -t["compatible"],
        -t["hits"],
        t["ambiguous"],
        t["system"],
        t["table"],
    )


def discover(db, targets, pins, q="", wanted=()):
    profile = scene_profile(targets)
    topic = focus_terms(pins["label"] + " " + pins["table"] + " " + pins["purpose"])
    index = {}
    tally = Counter()
    total = 0
    fields = 0
    for asset in pins["assets"]:
        source = db.execute(
            """SELECT table_name,table_label,field,name,datatype,is_key FROM customer_fields
            WHERE asset=? AND status!='移除' ORDER BY table_name,field""",
            (asset["id"],),
        )
        for name, rows in groupby(source, key=lambda x: x["table_name"]):
            id = spec.digest([asset["id"], name])[:24]
            t = score_table(asset, name, "", rows, targets, profile, topic, id)
            fields += t["columns"]
            total += 1
            tally[t["role"]] += 1
            if (
                t["hits"]
                or q
                and q in rank.label(t["system"] + " " + t["table"] + " " + t["label"])
                or id in wanted
            ):
                index[id] = t
    candidates = sorted(index.values(), key=order)
    main = []
    detail = any(
        t["role"] == "明细汇总"
        and t["keyMatches"] == len(profile["keys"])
        and not any(x in t["risks"] for x in ("历史或中间表", "表过宽"))
        for t in candidates
    )
    for t in candidates:
        if t["role"] != "出数候选" or any(x in t["risks"] for x in ("历史或中间表", "表过宽")):
            continue
        if not (t["keyConfirmed"] == len(profile["keys"]) and t["semantic"] >= 1):
            continue
        if (
            (profile["amount"] or profile["counts"])
            and not t["amounts"]
            and not (detail and t["declaredConfirmed"] == len(profile["declared"]) and not t["extra"])
        ):
            continue
        main.append(t["id"])
    filtered = [
        t for t in candidates if not q or q in rank.label(t["system"] + " " + t["table"] + " " + t["label"])
    ]
    return dict(
        tables=total,
        columns=fields,
        matched=sum(v for k, v in tally.items() if k != "其他表"),
        counts=dict(tally),
        keyNames=[targets[i]["field"] for i in sorted(profile["keys"])],
        allKeys=[targets[i]["field"] for i in sorted(profile["declared"])],
        choices=main[:HARD_LIMIT],
        candidateCount=len(main),
        count=len(filtered),
        candidates=filtered[:80],
    ), index


def scan(db, project, body):
    _, _, targets, pins = context(db, project, body)
    query = rank.label(checked(body.get("q", ""), 100))
    report, _ = discover(db, targets, pins, query)
    return pins | report | dict(targetCount=len(targets), blindToken=blind_token(project, pins, targets))


def blind_token(project, pins, targets):
    bare = [[row[k] for k in ("id", "field", "name", "type", "key", "required", "domain")] for row in targets]
    return spec.digest(
        [
            "metadata-only-v1",
            project,
            pins["version"],
            pins["target"],
            pins["table"],
            pins["label"],
            bare,
            pins["assets"],
        ]
    )

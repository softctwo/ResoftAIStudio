"""Metadata-only interview planning and constrained re-drafting.

Identifiers are scoped to one stamped dictionary. No workbook, project, prior,
answer key, free-form prompt or SQL engine is available to this module.
"""

from __future__ import annotations

from dataclasses import replace
import re
import unicodedata

from . import agent_first_pass as first, agent_priority

VERSION = "scope-interview-v1"
RULES = ("限定来源", "置空", "常量", "当期日期", "暂缓")
ROLES = ("补充属性", "明细汇总", "关联待核")
DISCRIMINATOR = re.compile(
    r"类型|类别|来源|标识|标志|性质|产品|渠道|状态|角色|方向|机构|币种|客群|业务种类|借贷|"
    r"(?:^|_)(?:type|kind|flag|status|product|channel|segment|role|direction|side|ccy)(?:_|$)",
    re.I,
)
KEY = re.compile(r"编号|号$|编码|标识|流水|(?:^|_)(?:id|no|code)$", re.I)


def normal(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s)).casefold()


def text(s, label, limit=400):
    if (
        not isinstance(s, str)
        or not s.strip()
        or len(s) > limit
        or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", s)
    ):
        raise ValueError(f"请填写{label}（最多 {limit} 字）")
    return s.strip()


def shape(obj, keys):
    if not isinstance(obj, dict) or obj.keys() != set(keys.split()):
        raise ValueError("访谈答复结构有误，不接收原表、列映射或额外答案")


def array(value, limit):
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError(f"答复清单不完整或超过 {limit} 项")
    return value


def short(seq, n=4):
    values = list(dict.fromkeys(x for x in seq if x))
    return "、".join(values[:n]) + ("等" if len(values) > n else "")


def display(col):
    return col["name"] or col["field"]


POPULATIONS = (
    (
        r"贷款|小微贷|借据|放款|loan|drawdown",
        "自营、联合贷和助贷是否分别出数？迁移前后各取哪个系统，本行份额怎样确定？",
    ),
    (
        r"存款|存单|deposit",
        "活期、定期和保证金是否共用账户？销户、续存和跨日冲正分别计入哪一期？",
    ),
    (
        r"分录|科目|分户|内部户|借方|贷方|ledger",
        "分户和科目汇总是否互补？借贷双方是分开出数还是同一笔记录，内部抵销如何处理？",
    ),
    (
        r"股东|控制人|关联|关系|担保人",
        "同一主体同时承担多个角色时，按哪条关系出数？历史失效关系和自关联如何排除？",
    ),
    (
        r"财报|财务报表|利润表",
        "合并、单体、不同报表类型和重报版本是否分路？以哪个期间和批准版本为准？",
    ),
    (
        r"客户|法人|自然人|customer|party",
        "个人、企业和同业的适用属性有何不同？合并编号和多证件记录按什么顺序取舍？",
    ),
    (
        r"交易|流水|明细账|transaction",
        "正常、冲正、撤销和退款是分别报送还是轧差？如何识别跨日更正和重复流水？",
    ),
)


def population(title, source):
    for value in (title, source):
        for words, prompt in POPULATIONS:
            if re.search(words, value, re.I):
                return prompt
    return "请说明纳入和排除条件，以及各路重叠时如何处理。"


def key_fields(cols):
    known = [display(c) for c in cols if c["key"] == "Y"]
    if known:
        return short(known, 6)
    likely = [display(c) for c in cols if KEY.search(display(c))]
    return ("待核 · " + short(likely)) if likely else "未声明业务键"


class Directory:
    def __init__(self, catalog):
        self.catalog = catalog
        self.tables = {
            f"S{i:04d}": key for i, key in enumerate(sorted(catalog.tables), 1)
        }
        self.ids = {k: i for i, k in self.tables.items()}

    def lookup(self, sid):
        if not isinstance(sid, str) or sid not in self.tables:
            raise ValueError("来源须从当前字典选择")
        return self.tables[sid]

    def item(self, key):
        cols = [self.catalog.cols[r] for r in self.catalog.tables[key]]
        return dict(
            id=self.ids[key],
            system=key[0],
            table=key[1],
            label=self.catalog.labels[key],
            keys=key_fields(cols),
            columns=len(cols),
            archive=key in self.catalog.archive,
        )


class Interview:
    def __init__(self, directory, target, prediction=None, analysis=None):
        self.directory = directory
        self.catalog = directory.catalog
        self.ids = directory.ids
        self.target = target
        self.a = analysis or first.Analysis(self.catalog, target)
        self.fields = self.a.cols
        self.before = prediction if prediction is not None else self.a.draft()
        self.branches = self.before["branches"]
        self.plans = self.a.plans()
        self.mains = {tuple(b["main"]) for b in self.branches}
        self.limit = min(12, 3200 // len(self.fields))

    def template(self, i):
        return self.ids[tuple(self.branches[i - 1]["main"])]

    def prompt(self):
        """Return questions before a scenario count, stored answer or expert reply is supplied."""
        cols = list(self.fields.values())
        title = self.target["label"] or self.target["table"]
        grain = key_fields(cols)
        questions, routes = [], []
        systems = sorted({key[0] for key in self.mains})
        seen = set()

        def ask(topic, owner, evidence, prompt, base=0, fids=()):
            questions.append(
                dict(
                    id=f"Q{len(questions) + 1:02d}",
                    topic=topic,
                    owner=owner,
                    evidence=evidence,
                    ask=prompt,
                    base=base,
                    fields=list(fids),
                )
            )

        ask(
            "报送粒度",
            "报送业务负责人",
            f"{title} · {len(cols)} 列 · {grain}",
            f"请用一笔{title}说明一行代表什么。哪些键在同一报送时点应当唯一？撤销、冲正和期末余额如何处理？",
        )
        if len(self.branches) > 1:
            ask(
                "并行还是替代",
                "业务与系统负责人",
                f"初稿 {len(self.branches)} 路 · {short(systems, 6)}",
                f"逐路核实覆盖的客群、产品与生效日。若{grain}重复，保留哪条？请指出已迁移、仅镜像或只补属性的来源。",
            )
        else:
            ask(
                "覆盖缺口",
                "业务与系统负责人",
                short(systems) or "无可靠主表",
                f"除{short(systems) or '现有字典'}，哪些客群在其他系统或手工台账？迁移日前后如何切分、防重？",
            )
        if not self.branches:
            ask(
                "补充主表",
                "上游系统负责人",
                title,
                "请在字典中指定实际出数表和唯一键。如字典缺失，请先补齐来源元数据。",
            )
        for i, branch in enumerate(self.branches, 1):
            main = tuple(branch["main"])
            side = tuple(branch["side"])
            seen.add(main)
            src = self.directory.item(main)
            names = [self.catalog.cols[r] for r in self.catalog.tables[main]]
            split = short(display(c) for c in names if DISCRIMINATOR.search(display(c)))
            target_split = short(
                display(c) for c in cols if DISCRIMINATOR.search(display(c))
            )
            axes = split or target_split or "客群、产品、账务方向或时点"
            who = f"{main[0]} · {src['label'] or main[1]}"
            if side:
                who += f" + {self.catalog.labels[side] or side[1]}"
            ask(
                "同源拆分",
                main[0],
                f"{who} · {branch['reason']} · 键 {src['keys']}",
                f"{population(title, who)} {main[1]} 中的{axes}能否区分这些范围？请举一笔边界样本。",
                i,
            )
            if branch.get("scope"):
                ask(
                    "镜像与迁移",
                    main[0],
                    branch["scope"],
                    "请核对主从关系、切换批次和历史补报的权威来源，提供一笔两边同时存在的样本。",
                    i,
                )

            helpers = {}
            flags = {}
            for fid, row in branch["rows"].items():
                for ref in row["refs"]:
                    key = tuple(ref[:2])
                    if key != main:
                        helpers.setdefault(key, []).append(fid)
                for check in row.get("checks", ()):
                    flags.setdefault((check["tag"], check["ask"]), []).append(fid)
                if not row["kind"] or "存在相近候选" in row["risks"]:
                    flags.setdefault(
                        (
                            "例外与缺口",
                            "逐项说明取自哪张表，哪些不适用、来自批次日期、固定码或需补录。请给出码值依据，未核实的项保留待访谈。",
                        ),
                        [],
                    ).append(fid)
                if row["kind"] == "当期日期":
                    flags.setdefault(
                        (
                            "报告时点",
                            "是否取批次参数？核实业务日与报送截止日是否相同。",
                        ),
                        [],
                    ).append(fid)
                if "核对码表版本" in row["risks"]:
                    flags.setdefault(
                        (
                            "码值转换",
                            "上游与报送是否共用一套码表？请核对版本、未知码和历史生效日。",
                        ),
                        [],
                    ).append(fid)
                if "单位不一致或缺失" in row["risks"] or row["kind"] == "分转元":
                    flags.setdefault(
                        (
                            "金额单位",
                            "请用一笔小数金额核实转换倍数、币种、舍入规则和负数处理。",
                        ),
                        [],
                    ).append(fid)
            if side:
                helpers.setdefault(side, [])
            aux = []
            for key, fids in helpers.items():
                seen.add(key)
                role = (
                    "明细汇总"
                    if key in self.a.detail_only
                    else self.a.grain(main, key) or "关联待核"
                )
                link = self.directory.item(key)
                aux.append(dict(source=link["id"], role=role, fields=fids))
                evidence = f"{key[0]} / {key[1]} · {link['keys']} · {role}"
                prompt = (
                    "按什么键、期间和币种先汇总？如何剔除冲正与重复流水？"
                    if role == "明细汇总"
                    else "是否只补属性？请核实关联键、一对多时的唯一记录、生效日和无匹配时取法。"
                )
                ask(
                    "跨表粒度",
                    key[0],
                    evidence,
                    (short(display(self.fields[f]) for f in fids) or "关联分支")
                    + " · "
                    + prompt,
                    i,
                    fids,
                )
            for (topic, prompt), fids in flags.items():
                ask(
                    topic,
                    "报送口径岗",
                    short(display(self.fields[f]) for f in fids),
                    prompt,
                    i,
                    fids,
                )
            routes.append(
                dict(
                    base=i,
                    source=src["id"],
                    title=who[:96],
                    reason=branch["reason"],
                    split=axes,
                    matched=branch["matched"],
                    helpers=aux,
                )
            )

        # Similar coverage can mean another population, a mirror, or a finer-grained table.
        alternatives = []
        for p in self.a.ranking:
            if p.key in seen or not (
                p.topic or len(p.strong) >= 2 or p.key in self.a.scope.unresolved
            ):
                continue
            names = short(display(c) for fid, c in self.fields.items() if fid in p.hits)
            alternatives.append(self.ids[p.key])
            ask(
                "备选来源",
                p.key[0],
                f"{p.key[1]} · {len(p.hits)} 列有线索 · {names}",
                f"{self.catalog.labels[p.key] or p.key[1]} 要独立出数、补属性还是排除？请以实际客群和业务键为准。",
            )
            if len(alternatives) >= 4:
                break
        labels = set()
        for route in routes:
            title_key = normal(route["title"])
            if title_key in labels:
                route["title"] = route["title"][:86] + f" · 分支{route['base']}"
            labels.add(normal(route["title"]))
        return dict(
            version=VERSION,
            title=title,
            grain=grain,
            limit=self.limit,
            routes=routes,
            alternatives=alternatives,
            questions=questions,
        )

    def validate(self, reply):
        """Normalize a bounded business scope. Do not accept source column answers."""
        shape(reply, "grain overlap routes omitted")
        grain = text(reply["grain"], "一行的业务粒度与唯一键")
        overlap = text(reply["overlap"], "重叠、迁移或防重口径")
        routes, omitted, accounted, titles, cuts = [], [], set(), set(), set()
        for entry in array(reply["routes"], self.limit):
            shape(entry, "base source title scope closed links rules")
            i, sid, closed = entry["base"], entry["source"], entry["closed"]
            main = self.directory.lookup(sid)
            if (
                type(i) is not int
                or not 0 <= i <= len(self.branches)
                or type(closed) is not bool
            ):
                raise ValueError("请核对分支编号与范围选择")
            if i and self.template(i) != sid:
                raise ValueError("主表与初稿分支不一致，请另增来源")
            if not i and main in self.mains:
                raise ValueError("已有来源请从对应初稿分支拆分")
            if main in self.catalog.archive:
                raise ValueError("归档或临时表不能直接作为本期出数主表")
            title = text(entry["title"], "场景名称", 96)
            scope = text(entry["scope"], f"「{title}」的客群与出数条件", 600)
            if normal(title) in titles or (sid, normal(scope)) in cuts:
                raise ValueError("场景名称不能重复，同一主表拆分时须明确不同的出数条件")
            titles.add(normal(title))
            cuts.add((sid, normal(scope)))
            if i:
                accounted.add(i)
            links, rules = [], []
            allowed = {sid}
            for link in array(entry["links"], 32):
                shape(link, "source role condition")
                helper = link["source"]
                key = self.directory.lookup(helper)
                if (
                    not closed
                    or helper in allowed
                    or link["role"] not in ROLES
                    or key in self.catalog.archive
                ):
                    raise ValueError("请在限定来源内选择有效且不重复的关联表和角色")
                allowed.add(helper)
                links.append(
                    dict(
                        source=helper,
                        role=link["role"],
                        condition=text(link["condition"], "关联依据、基数或汇总口径"),
                    )
                )
            answered = set()
            for rule in array(entry["rules"], len(self.fields)):
                shape(rule, "fid kind value")
                fid, kind, value = rule["fid"], rule["kind"], rule["value"]
                if (
                    not isinstance(fid, str)
                    or fid not in self.fields
                    or fid in answered
                    or kind not in RULES
                ):
                    raise ValueError("请选择本目标表未重复的字段与允许的业务口径")
                answered.add(fid)
                if kind == "限定来源":
                    self.directory.lookup(value)
                    if value not in allowed:
                        raise ValueError("字段限定表须为本路主表或已明确的关联表")
                elif kind in ("常量", "暂缓"):
                    value = text(value, "常量值" if kind == "常量" else "暂缓原因", 96)
                elif value != "":
                    raise ValueError("置空与当期日期不能再提供默认值或表达式")
                rules.append(dict(fid=fid, kind=kind, value=value))
            routes.append(
                dict(
                    base=i,
                    source=sid,
                    title=title,
                    scope=scope,
                    closed=closed,
                    links=links,
                    rules=rules,
                )
            )
        if not routes:
            raise ValueError("至少需要一路已明确的出数场景")
        for obj in array(reply["omitted"], len(self.branches)):
            shape(obj, "base reason")
            i = obj["base"]
            if type(i) is not int or not 1 <= i <= len(self.branches) or i in accounted:
                raise ValueError("排除项须对应未采用的初稿分支，不能重复")
            accounted.add(i)
            omitted.append(dict(base=i, reason=text(obj["reason"], "不单独出数的原因")))
        if len(accounted) != len(self.branches):
            raise ValueError("请逐路确认或写明排除、迁移和合并的原因")
        return dict(grain=grain, overlap=overlap, routes=routes, omitted=omitted)

    def generate(self, reply):
        """Re-derive the field suggestions within each confirmed business population.

        Free text describes the boundary for reviewers. Only typed decisions change
        data sources or rules. Never interpret a condition as executable code.
        """
        reply = self.validate(reply)
        selected = {self.directory.lookup(r["source"]) for r in reply["routes"]}
        removed = self.mains - selected
        # Recompute the metadata proposals; a stored/client-edited draft is not a predictor.
        initial = self.a.draft()["branches"]
        branches = []
        for route in reply["routes"]:
            i = route["base"]
            main = self.directory.lookup(route["source"])
            roles = {
                self.directory.lookup(link["source"]): link["role"]
                for link in route["links"]
            }
            keep = {main, *roles}
            rules = {r["fid"]: r for r in route["rules"]}
            template = self.plans[i - 1] if i else None
            if route["closed"]:
                # Re-rank on the allowed dictionary itself, not a filtered global top-k.
                subset = first.Catalog(
                    [
                        self.catalog.cols[r]
                        for k in sorted(keep)
                        for r in self.catalog.tables[k]
                    ]
                )
                analysis = first.Analysis(subset, self.target)
            else:
                analysis = self.a
            profile = analysis.by_table.get(main) or first.Profile(
                main, 0, 0, set(), set(), set()
            )
            plan = first.Plan(profile, "由访谈补充主表")
            if template:
                plan = replace(template, main=profile)
                if any(
                    k and (k not in keep if route["closed"] else k in removed)
                    for k in (plan.side, plan.owner)
                ):
                    plan = replace(plan, side=None, owner=None, role_field="")
            others = (
                set()
                if route["closed"]
                else (selected | removed) - {main, plan.side, plan.owner}
            )
            rows = {}
            for fid in self.fields:
                rule = rules.get(fid)
                kind = rule["kind"] if rule else ""
                value = rule["value"] if rule else ""
                if kind and kind != "限定来源":
                    pending = kind == "暂缓"
                    row = dict(
                        refs=[],
                        kind="" if pending else kind,
                        candidates=[],
                        value=value if kind == "常量" else "",
                        why=("暂缓 · " + value) if pending else "专家指定业务口径",
                        risks=["需要补充访谈"]
                        if pending
                        else ["核对口径有效期和授权依据"],
                    )
                elif kind:
                    chosen = self.directory.lookup(value)
                    opts, cut = analysis.catalog.search(analysis.terms[fid], chosen)
                    row = analysis.row(fid, profile, opts[:5], force_source=True)
                    if cut:
                        row["risks"].append("限定表内候选过多，检索已截断")
                    row["why"] = "限定来源内检索 · " + row["why"]
                else:
                    original = initial[i - 1]["rows"][fid] if i else None
                    if (
                        original
                        and not route["closed"]
                        and not removed
                        and selected == self.mains
                    ):
                        # Preserve role/ledger-specific diagnostics for scope-only splits.
                        row = {k: v for k, v in original.items() if k != "checks"}
                        row["risks"] = list(row["risks"])
                    else:
                        opts = analysis.options(fid, plan, others)
                        row = analysis.row(fid, profile, opts)
                if kind:
                    row["decision"] = kind
                if row["refs"]:
                    source = tuple(row["refs"][0][:2])
                    if (
                        route["closed"]
                        and source not in keep
                        or not route["closed"]
                        and source in removed
                    ):
                        raise ValueError("生成的建议来源超出访谈范围")
                    if roles.get(source) == "明细汇总":
                        row["kind"] = ""
                        row["why"] = "已确认需先汇总，待核聚合公式"
                        row["risks"].append("汇总口径、防重键及试算待复核")
                    elif source != main and (
                        not route["closed"] or roles.get(source) == "关联待核"
                    ):
                        row["risks"].append("仅为补充来源线索，尚未核实关联")
                rows[fid] = row
            branch = dict(
                base=i,
                main=list(main),
                side=list(plan.side or plan.owner or ()),
                title=route["title"],
                scope=route["scope"],
                reason=plan.reason,
                rows=rows,
                matched=len(profile.hits),
                strong=len(profile.strong),
            )
            agent_priority.annotate(self.target, branch, self.catalog.cols)
            branches.append(branch)
        return dict(branches=branches, truncated=len(self.a.truncated))


def starter(plan):
    """No suggested scope or evidence is a pre-confirmed answer."""
    return dict(
        grain="",
        overlap="",
        omitted=[],
        routes=[
            dict(
                base=r["base"],
                source=r["source"],
                title=r["title"],
                scope="",
                closed=False,
                links=[],
                rules=[],
            )
            for r in plan["routes"]
        ],
    )

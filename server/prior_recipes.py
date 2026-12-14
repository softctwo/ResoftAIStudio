"""Match whole accepted compositions without transferring source labels, conditions or examples."""

from __future__ import annotations
import json
from . import agent_discover as discovery
from collections import Counter, defaultdict
from . import (
    agent_blend,
    agent_fields as fields,
    prior_composition as form,
    prior_contract as contract,
    prior_store as store,
)
from . import standard_spec as spec


class Incompatible(Exception):
    """Only aggregate reason counts leave the donor project."""


def require(ok, reason):
    if not ok:
        raise Incompatible(reason)


def focus(db, project, pins, main, helpers, index, body, chosen):
    """Retrieve hidden candidates only for identified products. Rebind verifies every dependency before use."""
    tags = contract.tags(db, body)
    systems = form.products(db, project, main["asset"], tags, body.get("systems", []))
    assets = {r["asset"]: r for r in systems.values()}
    if assets.keys() - {s["id"] for s in pins["assets"]}:
        raise ValueError("请使用本项目最新的上游字典")
    expected = defaultdict(set)
    history = db.execute(
        """SELECT json_extract(payload,'$.public.lanes') AS lanes FROM mapping_precedents
              WHERE project!=? AND state=? AND product=? AND edition=? AND topic=?
              AND json_extract(payload,'$.public.kind')=? ORDER BY id LIMIT 401""",
        (project, store.ACTIVE, tags["product"], tags["edition"], tags["topic"], form.MODEL),
    )
    for i, r in enumerate(history):
        if i >= 400:
            raise ValueError("同一场景的参考过多，请细分业务场景代号")
        for t in json.loads(r["lanes"])[1:]:
            expected[t["catalog"]].add(t["role"])
    selected = {v["id"]: v for v in helpers}
    for sid, s in index.items():
        pin = assets.get(s["asset"])
        if not pin or sid in chosen or s["columns"] > 4096 or "历史或中间表" in s["risks"]:
            continue
        roles = expected.get(spec.digest([pin["product"], pin["edition"], s["table"]]))
        if not roles or len(roles) != 1 or not s["keys"]:
            continue
        role = "明细汇总" if "明细" in roles else "补充属性"
        if role != s["role"] and s["role"] not in ("粒度待核", "待核实"):
            continue
        selected[sid] = dict(s, role=role, _evidence=True)
    if len(selected) > 36:
        raise ValueError("验收参考与本地候选合计超过 36 张辅助表，请缩小字典范围后再分析")
    return sorted(selected.values(), key=discovery.order)


def local(db, project, pins, branch, body, targets):
    main = branch["main"]
    tags = contract.tags(db, body)
    systems = form.products(db, project, main["asset"], tags, body.get("systems", []))
    assets = {r["asset"]: r for r in systems.values()}
    if assets.keys() - {s["id"] for s in pins["assets"]}:
        raise ValueError("请使用本项目最新的上游字典")
    if body.get("source") != main["id"]:
        raise ValueError("验收参考主表不符")
    if len({t["field"].casefold() for t in targets}) != len(targets):
        raise ValueError("目标字段需唯一")
    by_grain = defaultdict(list)
    roles = {lane["id"]: lane for lane in (branch.get("blend") or {}).get("lanes", [])}
    marks = [
        dict(product=spec.digest(x["product"]), edition=spec.digest([x["product"], x["edition"]]))
        for x in assets.values()
    ]
    metadata = {}
    for i, r in enumerate([main, *branch["related"]]):
        if r["asset"] not in assets:
            continue
        cols = fields.metadata(db, r)
        if not i:
            shape = contract.capture(main["table"], cols, targets, pins["table"])
        if i and r["id"] not in roles:
            continue
        try:
            index = form.index(cols)
        except ValueError:
            continue
        mark = form.mark(assets[r["asset"]], r["table"], cols)
        marks.append(mark)
        data = dict(source=r, lane=roles.get(r["id"]), cols=index, hashed={form.token(c): c for c in cols})
        by_grain[mark["grain"]].append(data)
        metadata[r["id"]] = data
    context = dict(
        marks=marks,
        shape=shape,
        grains=by_grain,
        targets={contract.digest(t, True): t for t in targets},
        branch=branch,
    )
    return context, tags, form.dependencies(systems, main["asset"]), metadata


def rebind(sig, ctx):
    require(sig["shape"] == ctx["shape"], "shape")
    paths = []
    order = []
    branch = ctx["branch"]
    base = branch["main"]
    for i, expected in enumerate(sig["lanes"]):
        for label in ("product", "edition", "catalog"):
            require(any(expected[label] == m.get(label) for m in ctx["marks"]), label)
        items = ctx["grains"].get(expected["grain"], [])
        require(len(items) == 1, "ambiguous" if items else "grain")
        data = items[0]
        local = data["source"]
        lane = data["lane"]
        require((local["id"] == base["id"]) == (i == 0), "grain")
        require(expected["role"] == (lane["role"] if i else "主表"), "relation")
        order.append(data)
        if i:
            require(not lane["blocked"], "grain")
            actual = sorted([form.token(o["left"]), form.token(o["right"])] for o in local["keyEvidence"])
            require(
                actual == expected["join"]
                and expected["identity"] == [form.token(c) for c in lane["identity"]],
                "relation",
            )
        day = expected["day"]
        where = ""
        if day:
            c = data["hashed"].get(day["column"])
            require(c is not None and day["period"] in ("day8", "date"), "date")
            where = c["field"] + " = :" + day["period"]
        paths.append(
            dict(
                id=local["id"],
                system=local["system"],
                table=local["table"],
                role=expected["role"],
                where=where,
                identity=[c["field"] for c in lane["identity"]] if i else [],
                join=local["join"] if i else [],
                missing=expected["missing"],
                extra=expected["extra"],
            )
        )
    direct = []
    for item in sig["items"]:
        t = ctx["targets"].get(item["goal"])
        data = order[item["lane"]]
        c = data["hashed"].get(item["origin"])
        require(t and c and contract.compatible(t, c, item["rule"]), "definition")
        s = data["source"]
        direct.append(
            dict(
                field=t["id"],
                label=t["name"],
                column=t["field"],
                origin=c["field"],
                source=s["id"],
                rule=item["rule"],
            )
        )
    require(branch.get("blend"), "relation")
    topics = {t["id"]: t for t in branch["blend"]["topics"]}
    combinations = []
    for item in sig["plans"]:
        t = ctx["targets"].get(item["goal"])
        require(t, "definition")
        topic = topics.get(t["id"])
        if (
            not topic
            and t["key"] != "Y"
            and not t["domain"]
            and discovery.money(t)
            and not discovery.count_topic(t)
        ):
            topic = agent_blend.topic_for(t, False, {}, branch["blend"]["keys"])
        require(topic and not topic["blocked"], "relation")
        options = {r["id"]: r for r in topic["routes"]}
        picks = {}
        for term in item["terms"]:
            data = order[term["lane"]]
            sid = data["source"]["id"]
            if term["op"] == "求和":
                require(term["origin"] in data["hashed"], "definition")
            require(
                (sid in options or term["op"] == "求和")
                and topic["op"] == term["op"]
                and term["dest"] == topic["unit"],
                "relation",
            )
            choice = None
            restored = False
            if term["op"] == "求和":
                candidates = options.get(sid, {}).get("choices", [])
                choice = next(
                    (
                        v
                        for v in candidates
                        if v["valid"]
                        and form.token(v["column"]) == term["origin"]
                        and v["unit"] == term["unit"]
                    ),
                    None,
                )
                if not choice:
                    # The authenticated signature can recover an otherwise opaque amount column.
                    col = data["hashed"][term["origin"]]
                    s = data["source"]
                    choice = agent_blend.amount_option(fields.candidate(t, s, col, "汇总", s["join"]))
                    require(
                        data["lane"]
                        and data["lane"]["role"] == "明细"
                        and choice["valid"]
                        and choice["unit"] == term["unit"]
                        and len(candidates) < 16,
                        "definition",
                    )
                    restored = True
            picks[sid] = dict(
                restored=restored,
                direction=term["direction"],
                unit=term["unit"],
                column=choice["column"]["field"] if choice else "",
                option=choice["id"] if choice else "",
            )
        # A new local route is not implicitly excluded. The expert must decide its treatment.
        combinations.append(
            dict(
                field=t["id"],
                label=t["name"],
                column=t["field"],
                op=topic["op"],
                unit=topic["unit"],
                picks=picks,
                pending=[r for r in options if r not in picks],
            )
        )
    return dict(
        lanes=sorted(paths, key=lambda x: (x["role"] != "主表", x["id"])),
        duplicates=sig["duplicates"],
        direct=sorted(direct, key=lambda x: x["field"]),
        fields=sorted(combinations, key=lambda x: x["field"]),
    )


def search(db, project, pins, targets, branch, body):
    ctx, tags, systems, metadata = local(db, project, pins, branch, body, targets)
    counts = Counter()
    recipes = {}
    owners = defaultdict(set)
    refs = defaultdict(list)
    duplicate = {}
    history = db.execute(
        """SELECT * FROM mapping_precedents WHERE project!=? AND state=? AND product=? AND topic=?
          AND json_extract(payload,'$.public.kind')=? ORDER BY id LIMIT 401""",
        (project, store.ACTIVE, tags["product"], tags["topic"], form.MODEL),
    )
    for n, r in enumerate(history):
        if n >= 400:
            raise ValueError("同一场景的参考过多，请细分业务场景代号")
        if r["edition"] != tags["edition"]:
            counts["edition"] += 1
            continue
        sig = store.payload(r)["public"]
        signature = spec.digest(sig)
        if signature in duplicate:
            key = duplicate[signature]
        else:
            try:
                result = rebind(sig, ctx)
            except Incompatible as e:
                counts[str(e)] += 1
                continue
            key = spec.digest(result)
            if len(recipes) >= 12 and key not in recipes:
                raise ValueError("存在超过 12 套不同组合取法，请缩小适用范围")
            recipes[key] = result
            duplicate[signature] = key
        refs[key].append(dict(key=r["id"], stamp=spec.digest([r["id"], r["token"]])))
        owners[key].add(r["project"])
    variants = defaultdict(set)
    for k, recipe in recipes.items():
        for field in [*recipe["direct"], *recipe["fields"]]:
            # A changed join or missing-record policy makes the whole calculation different.
            deps = {field["source"]} if "source" in field else set(field["picks"])
            contents = [v for v in recipe["lanes"] if v["role"] == "主表" or v["id"] in deps]
            variants[field["field"]].add(
                spec.digest([field, contents, recipe["duplicates"] if "picks" in field else ""])
            )
    conflicts = sorted(k for k, v in variants.items() if len(v) > 1)
    choices = [recipes[k] | dict(id=k, count=len(owners[k])) for k in sorted(recipes)]
    payload = dict(
        source=branch["main"]["id"],
        **tags,
        kind=form.MODEL,
        systems=systems,
        matched=len(variants),
        conflicts=len(conflicts),
        disputed=conflicts,
        skipped=dict(counts),
        recipes=choices,
    )
    if len(spec.dump(payload).encode()) > 1500000:
        raise ValueError("参考内容过大，请缩小场景范围")
    payload["token"] = spec.digest([project, pins["token"], payload, refs])
    return payload, refs, metadata


def preview(db, project, pins, targets, body):
    from . import mapping_agent

    sid = body.get("source")
    if not isinstance(sid, str) or len(sid) != 24:
        raise ValueError("请选择本项目主表")
    _, mains, helpers, index = mapping_agent.discovery_scope(db, targets, pins, [sid])
    main = mains[0]
    if main["asset"] != body.get("asset") or main["table"] != body.get("table"):
        raise ValueError("请选择对应主表和字典")
    helpers = focus(db, project, pins, main, helpers[:36], index, body, [sid])
    branch = fields.branch(db, targets, discovery.scene_profile(targets), main, helpers, {})
    return search(db, project, pins, targets, branch, body)[0]


def bind(db, project, pins, targets, branch, body):
    matched, refs, meta = search(db, project, pins, targets, branch, body)
    choice = next((x for x in matched["recipes"] if x["id"] == body.get("selected")), None)
    if not choice or matched["token"] != body.get("token") or body.get("confirmed") is not True:
        raise ValueError("请重新核对组合参考、验收覆盖和产品版本并选择一套取法")
    disputed = matched["disputed"]
    if matched["conflicts"] and body.get("compared") is not True:
        raise ValueError("存在不同的已验收取法，请逐项比较后再引入")
    branch["prior"] = {k: v for k, v in matched.items() if k != "recipes"} | dict(
        matched=len(choice["direct"]) + len(choice["fields"]), refs=refs[choice["id"]], recipe=choice
    )
    summary = f"{matched['product']} {matched['edition']} / {matched['topic']} · {choice['count']} 个项目验收同一套组合"
    direct = {x["field"]: x for x in choice["direct"]}
    aggregate = {x["field"]: x for x in choice["fields"]}
    for t, r in zip(targets, branch["rows"], strict=True):
        fid = r["id"]
        if fid in direct:
            d = direct[fid]
            source = meta[d["source"]]
            main = source["source"]["id"] == branch["main"]["id"]
            c = source["cols"][d["origin"].casefold()]
            option = fields.candidate(
                t, source["source"], c, "主表" if main else "关联", [] if main else source["source"]["join"]
            )
            option.update(support=choice["count"], rule=d["rule"], why=summary)
            option["risks"].append("请另核本项目定义及对应关系")
            same = [v for v in r["options"] if v["id"] == option["id"]]
            r["options"] = [option] + [v for v in r["options"] if v["id"] != option["id"]]
            r["total"] += not same
            r["proposed"] = option["id"] if fid not in disputed and r["total"] == 1 else ""
        elif fid in aggregate:
            r["proposed"] = ""
            topic = next((a for a in branch["blend"]["topics"] if a["id"] == fid), None)
            if topic is None:
                topic = agent_blend.topic_for(t, False, {}, branch["blend"]["keys"])
                branch["blend"]["topics"].append(topic)
            for key, rule in aggregate[fid]["picks"].items():
                if not rule["restored"]:
                    continue
                route = next((v for v in topic["routes"] if v["id"] == key), None)
                if not route:
                    route = dict(id=key, choices=[])
                    topic["routes"].append(route)
                source = meta[key]
                entry = source["source"]
                c = source["cols"][rule["column"].casefold()]
                option = fields.candidate(t, entry, c, "汇总", entry["join"])
                option.update(why=summary + " · 按验收定义补入", support=choice["count"])
                option["risks"].append("名称未命中，请独立查验科目及业务含义")
                amount = agent_blend.amount_option(option)
                if not amount["valid"] or amount["id"] != rule["option"]:
                    raise ValueError("还原的字段不满足组合要求")
                route["choices"].insert(0, amount)
                if not any(item["id"] == option["id"] for item in r["options"]):
                    r["options"].insert(0, option)
                    r["total"] += 1
            r["blend"] = len(topic["routes"])
        else:
            continue
        r["status"] = "验收分歧" if fid in disputed else "组合参考" if fid in aggregate else "验收参考"
        r["ask"] = (
            ("验收口径存在分歧，需记录本项目选择原因。" if fid in disputed else "")
            + summary
            + "。请按本项目凭据核对粒度、时点和例外范围。"
        )
    branch["stats"] = dict(Counter(r["status"] for r in branch["rows"]))


def reconcile(branch, scope):
    """Compare expert decisions with a selected contract. Equivalent values never imply sign-off."""
    prior = branch.get("prior") or {}
    recipe = prior.get("recipe")
    if not recipe or not scope or scope["decision"] != "纳入":
        return {}
    settings = scope.get("layout") or {}
    actual = {v["source"]: v for v in settings.get("lanes", [])}
    original = {v["id"]: v for v in recipe["lanes"]}

    def condition(s):
        import re

        m = re.fullmatch(r"\s*([\w$#]+)\s*=\s*:(date|day8)\s*", s, re.IGNORECASE)
        return (m[1].casefold(), m[2].lower()) if m else s.strip()

    common = [] if condition(scope["where"]) == condition(recipe["lanes"][0]["where"]) else ["主表范围"]

    def deviations(key):
        lane = original[key]
        item = actual.get(key)
        if lane["role"] == "主表":
            return []
        if not item:
            return ["来源策略"]
        diff = []
        if condition(lane["where"]) != condition(item["where"]):
            diff.append("来源时点")
        if lane["missing"] != item["missing"]:
            diff.append("未命中")
        if lane["extra"] != item["extra"]:
            diff.append("选外行")
        if lane["identity"] != item["identity"]:
            diff.append("流水键")
        return diff

    by_id = {v["id"]: v for v in branch["rows"]}
    results = []
    for p in [*recipe["direct"], *recipe["fields"]]:
        fid = p["field"]
        accepted = scope["fields"].get(fid)
        why = common.copy()
        if not accepted:
            state = "未评审"
        elif accepted["decision"] != "采纳":
            state = accepted["decision"]
        else:
            if "source" in p:
                choice = next((c for c in by_id[fid]["options"] if c["id"] == accepted["option"]), None)
                if (
                    not choice
                    or choice["source"] != p["source"]
                    or choice["column"]["field"] != p["origin"]
                    or choice["rule"] != p["rule"]
                ):
                    why.append("单列取法")
                else:
                    why.extend(deviations(p["source"]))
            elif not accepted.get("assembly"):
                why.append("改为单列")
            else:
                if recipe["duplicates"] != settings.get("duplicates"):
                    why.append("排重方式")
                confirmed = {t["source"]: t for t in accepted["assembly"]["terms"]}
                if confirmed.keys() != p["picks"].keys():
                    why.append("纳入渠道")
                if p["pending"]:
                    why.append("本地新增渠道")
                for sid, pick in p["picks"].items():
                    c = confirmed.get(sid)
                    if not c:
                        continue
                    if c["direction"] != pick["direction"]:
                        why.append("加减方向")
                    if c["unit"] != pick["unit"] or c["targetUnit"] != p["unit"]:
                        why.append("单位")
                    if c["column"] != pick["column"] or c["op"] != p["op"]:
                        why.append("取值列或计算方式")
                    why.extend(deviations(sid))
            state = "本地调整" if why else "与参考一致"
        results.append(
            dict(
                field=fid,
                column=p["column"],
                state=state,
                changes=list(dict.fromkeys(why)),
                disputed=fid in prior["disputed"],
            )
        )
    counts = Counter(r["state"] for r in results)
    return dict(
        recipe=recipe["id"],
        fields=results,
        matched=counts["与参考一致"],
        changed=counts["本地调整"],
        pending=len(results) - counts["与参考一致"] - counts["本地调整"],
        uncovered=len(branch["rows"]) - len(results),
    )

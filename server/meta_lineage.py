"""Exact joins from source-system dictionaries to workbook references and reviewable source updates."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import tempfile
import time
import zipfile
import zlib
from collections import Counter, defaultdict

from . import blueprint, customer, etl_design, etl_runtime, mapping_engine, mapping_rules, mapping_store
from .etl_runtime import dump
from .handover import Download
from .meta_snapshot import address
from .reconciliation import required
from .workbench import checked


def load(db, project, version=None):
    if version is None:
        version = db.execute(
            "SELECT coalesce(max(version),0) FROM mapping_books WHERE project=?", (project,)
        ).fetchone()[0]
    if type(version) is not int or version < 0:
        raise ValueError("请选择有效工作簿")
    if not version:
        return 0, dict(name="项目取数映射.xlsx", sheets=blueprint.sheets(blueprint.empty()))
    row = db.execute(
        "SELECT data FROM mapping_books WHERE project=? AND version=?", (project, version)
    ).fetchone()
    if not row:
        raise ValueError("当前项目中没有这个工作簿版本")
    return version, json.loads(zlib.decompress(row[0]))


def references(book, system):
    """Only infer the system of a filter when its main table has one declared source system."""
    system = system.casefold()
    catalogue = defaultdict(dict)
    for (origin, table, _), source in book.sources.items():
        if origin:
            catalogue[table][origin] = source[0]

    def key_fields(value):
        try:
            return mapping_engine.join_columns(value) if value else []
        except ValueError:
            return [value]  # report a malformed cell as one unresolved reference

    for scene, (n, s) in book.scenes.items():
        info = book.tables.get(s[1], ["", "", ""])
        mappings = book.links.get(scene, [])
        inputs = [
            dict(sourceTable=r[3], sourceField=r[4], rule=r[5], targetTable=info[1]) for _, r in mappings
        ]
        normalized = mapping_rules.normalize(inputs)
        systems = set()
        owners = defaultdict(dict)
        for (_, link), raw in zip(mappings, normalized, strict=True):
            table = raw["sourceTable"].casefold()
            if table and link[2]:
                owners[table][link[2].casefold()] = link[2]

        def ref(line, table, col, system_name, role, target, rule, ambiguous):
            return dict(
                scene=scene,
                sceneName=s[2],
                sheet="取数场景" if role == "过滤条件" else "字段映射",
                rowNo=line,
                table=table,
                field=col,
                address=address(table, col),
                system=system_name,
                role=role,
                target=info[1] or info[2],
                targetField=target[2],
                label=target[3],
                targetType=target[4],
                rule=rule,
                uncertain=ambiguous or not system_name,
            )

        for (line, r), raw in zip(mappings, normalized, strict=True):
            table = raw["sourceTable"]
            if table:
                systems.add((r[2].casefold(), table.casefold()))
            t = book.fields.get(s[1], {}).get(r[1], (0, [""] * 5))[1]
            ambiguous = bool(raw.get("_aliasIssue") or raw.get("_aliasInferred"))
            child = r[8].casefold()
            options = owners.get(child) or catalogue.get(child) or {}
            related_system = next(iter(options.values())) if len(options) == 1 else ("" if options else r[2])
            for role, tbl, cols, origin in (
                ("取值", table, [raw["sourceField"]], r[2]),
                ("关联取值", r[8], [r[9]], related_system),
                ("主表关联键", table, key_fields(r[10]), r[2]),
                ("关联表键", r[8], key_fields(r[11]), related_system),
            ):
                if tbl and (not origin or origin.casefold() == system):
                    for col in cols:
                        if col:
                            yield ref(line, tbl, col, origin, role, t, r[5], ambiguous)
        if scene in book.combinations:
            # Resolve physical systems from the explicit lanes even for an unfinished draft.
            spec = book.combinations[scene]
            lanes = spec["取数来源"]
            bases = [a for _, a in lanes if a[4] == "主表"]
            terms = defaultdict(list)
            counts = Counter(a[1].casefold() for _, a in lanes)
            for line, t in spec["字段组成"]:
                terms[t[2].casefold()].append((line, t))
            for line, a in lanes:
                _, alias, origin, table, role, left, right, identity, clause = a[:9]
                if origin.casefold() == system and table:
                    uncertain = counts[alias.casefold()] != 1
                    for kind, names in (("来源关联键", right), ("流水唯一键", identity)):
                        for col in key_fields(names):
                            yield ref(line, table, col, origin, kind, [""] * 5, role, uncertain) | dict(
                                sheet="取数来源"
                            )
                    if role == "主表":
                        clause = s[3]
                    if clause:
                        try:
                            _, cols = etl_runtime.predicate(clause, table, book.date)
                        except ValueError:
                            cols = []
                        for col in cols:
                            yield ref(
                                n if role == "主表" else line,
                                table,
                                col,
                                origin,
                                "过滤条件",
                                [""] * 5,
                                role,
                                uncertain,
                            ) | dict(sheet="取数场景" if role == "主表" else "取数来源")
                    for term_no, term in terms[alias.casefold()]:
                        target = book.fields.get(s[1], {}).get(term[1], (0, [""] * 5))[1]
                        if term[3]:
                            yield ref(
                                term_no, table, term[3], origin, "组合取值", target, term[4], uncertain
                            ) | dict(sheet="字段组成")
                        elif term[4] == "计数":
                            for col in key_fields(identity):
                                yield ref(
                                    term_no, table, col, origin, "组合计数", target, term[4], uncertain
                                ) | dict(sheet="字段组成")
                if left and len(bases) == 1 and bases[0][2].casefold() == system:
                    for col in key_fields(left):
                        yield ref(
                            line, bases[0][3], col, bases[0][2], "主表关联键", [""] * 5, role, False
                        ) | dict(sheet="取数来源")
            continue
        if s[3]:
            design = book.scene(scene)
            if design.plan and design.plan.base and design.where:
                base = design.plan.base
                origins = {a for a, b in systems if b == base.casefold()}
                exact = origins == {system}
                if exact or "" in origins:
                    _, cols = etl_runtime.predicate(s[3], base, book.date)
                    for col in cols:
                        yield ref(
                            n,
                            design.plan.names[base],
                            col,
                            system if exact else "",
                            "过滤条件",
                            [""] * 5,
                            "主表筛选",
                            not exact,
                        )


def analyze(db, asset, book):
    system = asset["system_key"]
    refs = list(references(book, system))
    # Use the existing (asset,address) key. A workbook often references a few
    # dozen columns from a system with hundreds of thousands of definitions.
    found = sorted({r["address"] for r in refs})
    customers = {}
    for i in range(0, len(found), 480):
        page = found[i : i + 480]
        marks = ",".join("?" for _ in page)
        for row in db.execute(
            f"SELECT address,status,level,datatype,nullable,reason FROM customer_fields WHERE asset=? AND address IN ({marks})",
            (asset["id"], *page),
        ):
            customers[row["address"]] = row
    result = []
    for r in refs:
        item = customers.get(r["address"])
        if r["uncertain"] and not item:
            continue
        declared = book.sources.get((system, r["table"].casefold(), r["field"].casefold()))
        current = declared[4] if declared else ""
        if r["uncertain"]:
            state, tip = "待认领", "源系统未指定或别名有歧义，需核实后才能引用"
        elif not item or item["status"] == "移除":
            state, tip = "未匹配", "未命中本版物理字段，请核实系统、库名前缀、更名或移除"
        elif item["status"] == "变更":
            state, tip = "定义变化", item["reason"]
        elif not current or not item["datatype"]:
            state, tip = "待补定义", "工作簿或客户数据字典缺少类型"
        elif current.replace(" ", "").upper() != item["datatype"].replace(" ", "").upper():
            state, tip = "类型不一致", "请核实类型兼容性和字段转换"
        else:
            state, tip = "一致", "已定位到同系统、同表名和同字段的类型定义"
        result.append(
            r
            | dict(
                status=state,
                hint=tip,
                sourceType=current,
                customerType=item["datatype"] if item and item["status"] != "移除" else "",
                high=state in ("未匹配", "类型不一致") or bool(item and item["level"] == "高"),
            )
        )
    return sorted(result, key=lambda r: (not r["high"], r["status"] == "一致", r["scene"], r["rowNo"]))


def impact(db, asset, body, book):
    items = analyze(db, asset, book)
    counts = Counter(r["status"] for r in items)
    term = checked(body.get("q", ""), 128).casefold()
    key = checked(body.get("address", ""), 400).casefold()
    state = checked(body.get("status", ""), 20)
    page, size = customer.page_args(body)
    result = [
        r
        for r in items
        if (not key or key == r["address"])
        and (
            not term
            or term
            in " ".join(
                r[k] for k in ("address", "scene", "sceneName", "target", "targetField", "label")
            ).casefold()
        )
        and (not state or state == r["status"])
    ]
    return dict(
        counts=counts,
        book=book.version,
        items=result[(page - 1) * size : page * size],
        total=len(result),
        page=page,
        size=size,
        scenes=len({r["scene"] for r in items}),
        targets=len({r["target"] for r in items}),
        high=sum(r["high"] for r in items),
        unresolved=sum(bool(s[3]) and not book.scene(key).where for key, (_, s) in book.scenes.items()),
    )


def proposal(db, asset, body, data, book):
    if not customer.current(db, asset["project"], asset):
        raise ValueError("仅可同步本系统最新字典，旧版可按字段回查")
    mode = checked(body.get("mode", "linked"), 16)
    overwrite = body.get("overwrite") is True
    table = checked(body.get("table", ""), 192)
    if mode not in ("linked", "table", "all") or mode == "table" and not table:
        raise ValueError("请指定引用范围")
    system = asset["system"]
    source = data["sheets"][4]["rows"]
    before = {}
    for rownum, row in enumerate(source[1:], 1):
        if len(row) < 3 or row[0].strip().casefold() != system.casefold():
            continue
        key = address(row[1].strip(), row[2].strip())
        if key in before:
            raise ValueError("工作簿源字段目录存在重复定义，请先核实")
        before[key] = rownum
    required_keys = set(before)
    if mode == "linked":
        required_keys.update(r["address"] for r in references(book, system) if not r["uncertain"])
    changes = []
    matched = kept = pending = 0
    added = updated = 0
    for row in db.execute(
        "SELECT * FROM customer_fields WHERE asset=? AND status!='移除' ORDER BY line", (asset["id"],)
    ):
        key = row["address"]
        if (
            mode == "linked"
            and key not in required_keys
            or mode == "table"
            and table.casefold() != row["table_name"].casefold()
        ):
            continue
        matched += 1
        index = before.get(key)
        old = list(source[index]) if index else [system, row["table_name"], row["field"]]
        old = old + [""] * max(0, 9 - len(old))
        new = old.copy()
        for pos, value in (
            (3, row["name"]),
            (4, row["datatype"]),
            (5, row["table_label"]),
            (8, {"Y": "是", "N": "否"}.get(row["nullable"], "")),
        ):
            if value and (overwrite or not old[pos].strip()):
                new[pos] = value
            elif value and value != old[pos]:
                kept += 1
        if not mapping_engine._parse_type(new[4]):
            pending += 1
        if index is None:
            added += 1
            source.append(new)
        elif old != new:
            updated += 1
            source[index] = new
        else:
            continue
        if len(changes) < 40:
            changes.append(
                dict(
                    address=key,
                    status="补充" if index is None else "更新",
                    old=old[3:6] + [old[8]],
                    after=new[3:6] + [new[8]],
                )
            )
        if len(source) > 25000:
            raise ValueError("源字段目录将超过 24999 个字段，请缩小到单表或工作簿引用范围")
    if not added + updated:
        changes = []
    token = hashlib.sha256(
        dump([asset["id"], book.version, mode, table, overwrite, source]).encode()
    ).hexdigest()
    return dict(
        token=token,
        changes=changes,
        base=book.version,
        summary=dict(
            matched=matched,
            added=added,
            updated=updated,
            kept=kept,
            pending=pending,
            mode=mode,
            table=table,
            overwrite=overwrite,
        ),
    )


def adopt(db, asset, body, data, preview):
    if body.get("confirmed") is not True or preview["token"] != body.get("token"):
        raise ValueError("同步参数或工作簿基线已更新，请重新预览并确认")
    if not preview["changes"]:
        raise ValueError("没有需要写入的来源定义")
    actor = required(body.get("actor"), 40, "请填写经办人")
    note = f"引用客户元数据 · {asset['system']} V{asset['version']} · {actor}"
    saved = mapping_store.save_in(db, asset["project"], data, preview["base"], note, author=actor)
    rev = saved["versions"][0]["version"]
    db.execute(
        "INSERT INTO customer_adoptions VALUES(?,?,?,?,?,?)",
        (asset["id"], asset["project"], rev, int(time.time()), actor, dump(preview["summary"])),
    )
    return dict(id=asset["id"], book=rev, summary=preview["summary"])


def export(db, asset, book):
    out = tempfile.SpooledTemporaryFile(max_size=8 * 1024**2)
    files = {}
    try:
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as z:

            def write(name, rows):
                digest = hashlib.sha256()
                with z.open(name, "w") as stream:

                    def add(raw):
                        digest.update(raw)
                        stream.write(raw)

                    add(b"\xef\xbb\xbf")
                    buffer = io.StringIO(newline="")
                    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL)
                    for row in rows:
                        writer.writerow([etl_runtime.safe_cell(v) for v in row])
                        add(buffer.getvalue().encode())
                        buffer.seek(0)
                        buffer.truncate(0)
                files[name] = digest.hexdigest()

            def fields():
                yield [
                    "源系统",
                    "物理表名",
                    "表中文名",
                    "物理字段",
                    "字段中文名",
                    "数据类型",
                    "允许空值",
                    "主键",
                    "值域",
                    "业务定义",
                    "源文件行号",
                ]
                for r in db.execute(
                    "SELECT * FROM customer_fields WHERE asset=? AND status!='移除' ORDER BY address",
                    (asset["id"],),
                ):
                    yield [
                        asset["system"],
                        r["table_name"],
                        r["table_label"],
                        r["field"],
                        r["name"],
                        r["datatype"],
                        r["nullable"],
                        r["is_key"],
                        r["domain"],
                        r["note"],
                        r["line"],
                    ]

            def changes():
                yield [
                    "源表",
                    "字段",
                    "变化",
                    "级别",
                    "依据",
                    "原类型",
                    "本版类型",
                    "旧版可空",
                    "本版可空",
                    "旧版主键",
                    "本版主键",
                    "旧版行号",
                    "本版行号",
                ]
                for r in db.execute(
                    """SELECT f.*,p.datatype prev_type,p.nullable prev_null,p.is_key prev_key,p.line prev_line
                     FROM customer_fields f LEFT JOIN customer_fields p ON p.address=f.address AND p.asset=? AND p.status!='移除'
                     WHERE f.asset=? AND f.status!='未变' ORDER BY f.address""",
                    (asset["parent"], asset["id"]),
                ):

                    def val(key):
                        return "" if r["status"] == "移除" else r[key]

                    yield [
                        r["table_name"],
                        r["field"],
                        r["status"],
                        r["level"],
                        r["reason"],
                        r["prev_type"],
                        val("datatype"),
                        r["prev_null"],
                        val("nullable"),
                        r["prev_key"],
                        val("is_key"),
                        r["prev_line"],
                        val("line"),
                    ]

            def impacts():
                yield [
                    "场景",
                    "场景名称",
                    "来源角色",
                    "源表",
                    "源字段",
                    "字典类型",
                    "映射源类型",
                    "目标表",
                    "目标字段",
                    "目标中文名",
                    "目标类型",
                    "转换",
                    "检查结果",
                    "提示",
                    "工作表",
                    "原行",
                ]
                for r in analyze(db, asset, book):
                    yield [
                        r[k]
                        for k in (
                            "scene",
                            "sceneName",
                            "role",
                            "table",
                            "field",
                            "customerType",
                            "sourceType",
                            "target",
                            "targetField",
                            "label",
                            "targetType",
                            "rule",
                            "status",
                            "hint",
                            "sheet",
                            "rowNo",
                        )
                    ]

            write("dictionary.csv", fields())
            write("changes.csv", changes())
            write("lineage.csv", impacts())
            metadata = dict(
                system=asset["system"],
                version=asset["version"],
                parent=asset["parent"],
                definitionDigest=asset["digest"],
                sourceDigest=json.loads(asset["config"])["sha"],
                book=book.version,
                bookDigest=book.digest if book.version else "",
                sha256=files,
            )
            z.writestr("manifest.json", json.dumps(metadata, ensure_ascii=False, indent=2).encode())
            z.writestr(
                "README.txt",
                (
                    "仅限项目内部。包含客户元数据和取数关系，严禁直接发布到交付经验库。\n"
                    "dictionary.csv 为该系统归档定义，changes.csv 与上一版全量快照比较，lineage.csv 仅含所选工作簿的可解析依赖。"
                    "请另行检查动态逻辑、自然语言条件和系统归属。表格含前导零和长数字，请按文本导入。"
                    "为降低公式误执行风险，疑似公式前补单引号。\n"
                ).encode(),
            )
        n = out.tell()
        out.seek(0)
        return Download(out, n, f"metadata-v{asset['version']}-book{book.version}.zip")
    except Exception:
        out.close()
        raise


def handle(db, asset, body, op):
    if op == "export" and body.get("confirmed") is not True:
        raise ValueError("请确认已获准导出该项目元数据")
    version, data = load(db, asset["project"], None if op in ("adopt", "proposal") else body.get("book"))
    book = etl_design.Workbook(data, version, "2000-01-01")
    if op == "impact":
        return impact(db, asset, body, book)
    if op == "export":
        return export(db, asset, book)
    preview = proposal(db, asset, body, data, book)
    if op == "adopt":
        return adopt(db, asset, body, data, preview)
    return preview


def editions(db, project, book):
    systems = {v[2].casefold() for entries in book.links.values() for _, v in entries if v[2]}
    systems.update(
        a[2].casefold() for spec in book.combinations.values() for _, a in spec["取数来源"] if a[2]
    )
    if not systems:
        return []
    return [
        dict(r)
        for r in db.execute(
            """SELECT a.id,a.system,a.version,a.digest FROM customer_versions a
          WHERE a.project=? AND a.version=(SELECT max(v.version) FROM customer_versions v
            WHERE v.project=a.project AND v.system_key=a.system_key)
          ORDER BY a.system_key""",
            (project,),
        )
        if r["system"].casefold() in systems
    ]


def attach(db, project, book):
    """Attach advisory checks only. A changed dictionary never edits a compiled mapping automatically."""
    book.metadata = editions(db, project, book)
    if not book.metadata:
        return
    book.meta_tag = hashlib.sha256(dump(book.metadata).encode()).hexdigest()
    for ref in book.metadata:
        asset = customer.version(db, project, ref["id"])
        for item in analyze(db, asset, book):
            if item["uncertain"] or item["status"] == "一致":
                continue
            msg = "客户字典" + item["status"]
            note = (
                f"{asset['system']} V{asset['version']} · {item['table']}.{item['field']} · "
                f"{item['hint']}。请在项目资产检查影响。"
            )
            book.advisories[item["scene"]].append(
                dict(
                    sheet=item["sheet"],
                    rowNo=item["rowNo"],
                    field="drift",
                    message=msg,
                    severity="warning",
                    suggestion=note,
                )
            )

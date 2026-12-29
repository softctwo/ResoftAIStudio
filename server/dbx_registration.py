"""Excel request for a reporting connection. The administrator supplies all DBX endpoints separately."""

from __future__ import annotations
from base64 import b64encode
import re
from . import dbx_connector as cx, mapping_excel, mart_agent, mart_fixture, sql_dialect
from .meeting_export import sheet

SHEETS = {
    "接入说明": "步骤 填表要点",
    "项目范围": "项目编号 数据源代码 数据源名称 报送厂商 授权机构清单 单视图笔数上限",
    "业务视图": "视图代码 用途 名称 连接代号 模式名 物理表或视图 日期格式 金额单位",
    "授权字段": "视图代码 物理列名 业务含义 字段角色",
}
ROLES = {
    "day": "报告日",
    "org": "机构",
    "batch": "批次",
    "key": "业务键",
    "second": "附加键",
    "currency": "币种",
    "value": "金额",
    "state": "风险分类",
    "product": "产品",
}
GUIDE = [
    [
        "01  范围",
        "这是一份待审核的接入申请，贷款样例全部为合成结构。先核对项目编号，再替换示例机构、视图和字段。",
    ],
    [
        "02  边界",
        "只列本项目获准读取的列。不要填写业务明细、主机、连接串、文件路径、账号或口令。表中不接受公式和隐藏行列。",
    ],
    [
        "03  项目",
        "一份表申请一个数据源。多个机构以 | 分开，保留前导零。列与机构按文本录入。每张视图笔数上限可配置，默认 20000。",
    ],
    [
        "04  视图",
        "每行一个视图，用途可填 源系统、集市明细、报表指标、报送明细。不需要的视图请同时删除相应授权字段。",
    ],
    [
        "05  连接",
        "连接代号供管理员绑定独立只读连接，不填真实账号。可跨源。PostgreSQL 需填模式名，SQLite 留空或填 main。",
    ],
    [
        "06  粒度",
        "每张视图至少标出报告日、机构、批次三个独立字段。日期格式填 YYYY-MM-DD 或 YYYYMMDD。金额单位填分、元、千元、万元或亿元。",
    ],
    [
        "07  字段",
        "每行只填一列。同一视图内每个角色只能指定一次。其余业务字段角色留空，可在联测中选为附加字段并参与逐笔核对。",
    ],
    [
        "08  口径",
        "联测至少需要业务键、币种、金额。业务键填借据号或指标代码，金额填余额或指标值。明细还可标注附加键、风险分类、产品。",
    ],
    [
        "09  交接",
        "提交给数据管理员核实授权范围。在服务端运行 python3 -m server.dbx_connector --help 查看生成及校验命令。",
    ],
]


def workbook(project):
    views = []
    columns = []
    for view in mart_fixture.profile(project)["views"]:
        name = view["id"]
        views.append(
            [
                name,
                cx.LAYERS[view["layer"]],
                view["label"],
                "reporting",
                "public",
                view["table"],
                view["dateFormat"],
                view["unit"],
            ]
        )
        roles = view["scope"] | mart_agent.hints(view)["fields"]
        names = {col: ROLES[k] for k, col in roles.items()}
        columns.extend(
            [name, c, view["titles"].get(c, ""), names.get(c, "")]
            for c in view["columns"]
        )
    items = [
        (GUIDE, [22, 108]),
        (
            [
                [
                    project,
                    "reporting",
                    "监管报送联测",
                    "中软融鑫（请按实际项目适配）",
                    "001|002",
                    "20000",
                ]
            ],
            [38, 20, 24, 36, 28, 24],
        ),
        (views, [18, 18, 24, 22, 20, 34, 20, 15]),
        (columns, [22, 35, 36, 18]),
    ]
    return mapping_excel.write_workbook(
        [
            sheet(name, head.split(), rows, widths)
            for (name, head), (rows, widths) in zip(SHEETS.items(), items, strict=True)
        ]
    )


def _rows(data):
    if len(data) > 4 * 1024 * 1024:
        raise ValueError("接入表限 4 MiB")
    doc = mapping_excel.read_workbook(
        "views.xlsx", b64encode(data).decode(), visible_only=True, text_only=True
    )
    parts = {s["name"]: s for s in doc["sheets"]}
    if (
        doc["warnings"]
        or parts.keys() != SHEETS.keys()
        or len(parts) != len(doc["sheets"])
    ):
        raise ValueError("请使用原模板，仅保留四个指定工作表")
    for name, header in SHEETS.items():
        tab = parts[name]
        rows = tab["rows"]
        if tab["hidden"] or tab["merges"] or not rows or rows[0] != header.split():
            raise ValueError(f"{name} 的表头、可见性或合并单元格与模板不一致")
        parts[name] = [
            [s.strip() for s in row] for row in rows[1:] if any(s.strip() for s in row)
        ]
    return parts


def application(data, project):
    tables = _rows(data)
    if len(tables["项目范围"]) != 1:
        raise ValueError("请填写一个项目和一条数据源授权")
    key, source, name, vendor, agencies, limit = tables["项目范围"][0]
    if not key or key != project:
        raise ValueError("申请中的项目编号与管理员指定的项目不一致")
    if not re.fullmatch("[1-9][0-9]{0,8}", limit) or int(limit) > sql_dialect.row_cap():
        raise ValueError("请核实每个视图的笔数上限")
    layers = {v: k for k, v in cx.LAYERS.items()}
    roles = {v: k for k, v in ROLES.items()}
    views = {}
    for n, (code, layer, label, link, schema, table, fmt, unit) in enumerate(
        tables["业务视图"], 2
    ):
        if code in views or layer not in layers or not label or not code or not table:
            raise ValueError(f"业务视图第 {n} 行代码重复或用途、名称、表名不完整")
        views[code] = dict(
            id=cx.token(code),
            layer=layers[layer],
            label=label,
            link=cx.token(link),
            schema=schema,
            table=table,
            dateFormat=fmt,
            unit=unit,
            columns=[],
            titles={},
            fields={},
            scope={},
        )
    for n, (code, column, title, role) in enumerate(tables["授权字段"], 2):
        v = views.get(code)
        if not v or not column or column in v["columns"] or role and role not in roles:
            raise ValueError(f"授权字段第 {n} 行视图、列名或角色无效")
        v["columns"].append(cx._name(column))
        if title:
            v["titles"][column] = title
        if role:
            k = roles[role]
            target = v["scope"] if k in ("day", "org", "batch") else v["fields"]
            if k in target:
                raise ValueError(f"授权字段第 {n} 行角色重复")
            target[k] = column
    return dict(
        project=project,
        id=source,
        label=name,
        vendor=vendor,
        orgs=[t.strip() for t in agencies.split("|")],
        limit=int(limit),
        views=list(views.values()),
    )


def _paths(values, allowed, option):
    result = {}
    for pair in values:
        key, sep, path = pair.partition("=")
        if not sep or key not in allowed or key in result or not path.strip():
            raise ValueError(
                f"请核对 {option} 的连接代号和绝对路径，独立密钥只适用于已指定独立目录的连接"
            )
        result[key] = path
    return result


def assemble(data, project, aliases, local, *, states=(), keys=()):
    """No endpoint, file path, command or credential is taken from the spreadsheet."""
    profile = application(data, project)
    requested = {v["link"] for v in profile["views"]}
    approved = {}
    for pair in aliases:
        key, sep, name = pair.partition("=")
        if not sep or key in approved or key not in requested or not name.strip():
            raise ValueError("请按 代号=连接名 逐一绑定清单中的连接，不可重复")
        approved[key] = name.strip()
    if not requested or requested != approved.keys():
        raise ValueError("请为清单中每个连接代号提供独立的 --link 绑定")
    # An override is a separate trust domain. Never inherit or try another
    # directory's key, even when the visible connection names are identical.
    local = cx._native(local["binary"], local["state"], local.get("keyFile"))
    directories = _paths(states, requested, "--link-state")
    secrets = _paths(keys, directories, "--link-key-file")
    contexts = {
        key: cx._native(local["binary"], path, secrets.get(key))
        for key, path in directories.items()
    }
    owners = {}
    for key in approved:
        ctx = contexts.get(key, local)
        if owners.setdefault(ctx["state"], ctx.get("keyFile")) != ctx.get("keyFile"):
            raise ValueError("同一 DBX 数据目录不能指定不同的密钥文件")
    catalogs = {}
    links = {}
    for key, name in approved.items():
        ctx = contexts.get(key, local)
        if ctx["state"] not in catalogs:
            catalogs[ctx["state"]] = cx.endpoints(ctx)
        known = catalogs[ctx["state"]]
        matches = [m for m in known if m["name"].casefold() == name.casefold()]
        if (
            len(matches) != 1
            or matches[0]["name"] != name
            or matches[0]["dialect"] not in cx.TYPES
        ):
            raise ValueError(f"请检查 {key} 对应的 DBX 连接是否存在、同名或类型不支持")
        if not matches[0].get("pin"):
            raise ValueError(f"{key} · " + matches[0].get("reason","DBX 连接信息不完整"))
        links[key] = dict(engine="dbx", **ctx, **matches[0])
    config = dict(version=1, profiles=[profile], links=links)
    cx.validate(config, project)
    return config

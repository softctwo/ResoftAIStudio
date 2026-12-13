"""Read an explicitly selected report matrix directly from the retained XLSX snapshot."""

from __future__ import annotations

import base64
import re
from . import mapping_excel as excel, materials
from .reconciliation import numeric, required
from .workbench import checked

MAX_CELLS = 100_000
MAX_PINS = 1000
ROW_TITLES = {
    "行号",
    "行次",
    "行次号",
    "行次编号",
    "行编码",
    "行码",
    "行代码",
    "指标编码",
    "指标代码",
    "项目编码",
    "项目编号",
    "编号",
    "序号",
}
NAMES = {"项目", "项 目", "指标", "报表项目", "名称", "指标名称", "项目名称", "科目", "行名", "科目名称"}
FLAGS = {
    "date": r"(?:数据日期|报送日期|报表日期|统计日期|报告日期|报表日|报告日|报送日|数据日)[：:\s]+([0-9]{4}[-./年]?[0-9]{1,2}[-./月]?[0-9]{1,2})",
    "unit": r"(?:计量单位|金额单位|货币单位|(?<!报送)(?<!填报)(?<!编制)单位)[：:\s]+(?:人民币\s*)?(亿元|万元|千元|元|分)(?![\u4e00-\u9fa5])",
    "org": r"(?:机构号|机构编码|机构代码|报送机构代码)[：:\s]+([A-Za-z0-9_-]+)",
    "report": r"(?:报表编号|表号|报表代码|报表编码)[：:\s]+([A-Za-z0-9._-]+)",
    "currency": r"(?:币种代码|币种)[：:\s]+([a-zA-Z]{3}|人民币|美元|港币|欧元)(?![A-Za-z])",
}


def ref(r, c):
    return excel._label(c) + str(r)


def load(service, project, doc, spec):
    if doc["format"] != "xlsx":
        raise ValueError("请选择以值保存的 XLSX 报表")
    sheet = materials.select(doc, spec)["sheet"]
    path = materials.verify(service, project, doc)
    try:
        book = excel.read_workbook(
            "report.xlsx", base64.b64encode(path.read_bytes()).decode(), visible_only=True, track_percent=True
        )
    except ValueError as exc:
        if "隐藏行或列" in str(exc):
            raise ValueError("报表含隐藏行或列，请在副本中取消隐藏后核对报表范围") from None
        raise
    if excel._WARNING_FORMULAS in book["warnings"]:
        raise ValueError("报表含公式，请重算后另存为值")
    data = next((s for s in book["sheets"] if s["name"] == sheet and not s["hidden"]), None)
    if not data or not data["rows"] or not data["rows"][0]:
        raise ValueError("工作表为空，请重新选择")
    return data


def _flag(key, v):
    if key == "date":
        digits = re.split(r"[-./年月]", v)
        if len(digits) == 3:
            return "-".join([digits[0], digits[1].zfill(2), digits[2].zfill(2)])
        return v[:4] + "-" + v[4:6] + "-" + v[6:]
    if key == "currency":
        return {"人民币": "CNY", "美元": "USD", "港币": "HKD", "欧元": "EUR"}.get(v, v.upper())
    return v


def markers(data, top):
    result = {}
    for r, row in enumerate(data["rows"][: min(60, top - 1)], 1):
        for c, cell in enumerate(row, 1):
            s = cell.strip()[:256]
            if not s:
                continue
            if re.fullmatch(r"[\u4e00-\u9fff]{2,8}[：:]?", s) and c < len(row):
                s += " " + row[c].strip()[:40]
            for key, pattern in FLAGS.items():
                match = re.search(pattern, s)
                if match and match.start() < len(cell.strip()):
                    value = _flag(key, match[1])
                    result.setdefault(key, {}).setdefault(value, ref(r, c))
    return {
        k: dict(value=next(iter(v)), cell=next(iter(v.values())), multiple=len(v) > 1)
        for k, v in result.items()
    }


def _code(v, label):
    v = required(v, 64, f"{label} 缺少编码，请缩小取值区或改用逐格定位")
    if v.startswith(("#", "=")) or re.search(r"[\x00-\x1f]", v):
        raise ValueError(f"{label} 编码含错误值或控制字符")
    return v


def _col(value):
    return (
        excel._position(checked(value, 3) + "1")[1] if re.fullmatch("[A-Za-z]{1,3}", checked(value, 3)) else 0
    )


def _row(v):
    if type(v) is int and 1 <= v <= 25000:
        return v
    if isinstance(v, str) and re.fullmatch("[1-9][0-9]{0,4}", v):
        return int(v)
    return 0


def _range(area, h, w):
    value = checked(area, 32).replace("：", ":").upper().replace("$", "")
    if value.count(":") != 1:
        raise ValueError("请输入矩形取值区，例如 C5:E27")
    (r, c), (b, d) = (excel._position(t.strip()) for t in value.split(":"))
    if b > h or d > w or r > b or c > d:
        raise ValueError(f"取值区超出当前表样 A1:{ref(h, w)} 或起止顺序错误")
    if (b - r + 1) * (d - c + 1) > MAX_CELLS:
        raise ValueError("取值区超过 10 万格，请按区块拆分核对")
    return r, c, b, d


def _caption(s):
    return checked(re.sub(r"\s+", " ", s), 180)


def _pins(raw, rows, merges):
    value = checked(raw, 180000)
    parsed = {}
    points = set()
    saved = []
    top = len(rows) + 1
    if not value or len(value.splitlines()) > MAX_PINS:
        raise ValueError("请逐行录入 1 至 1000 个取值点")
    for i, line in enumerate(value.splitlines(), 1):
        if not line.strip():
            continue
        parts = re.split(r"[\t ,，]+", line.strip(), maxsplit=3)
        if len(parts) < 3:
            raise ValueError(f"第 {i} 行请按 行码 列码 单元格 指标名称 填写")
        k = (_code(parts[0], "行码"), _code(parts[1], "列码"))
        r, c = excel._position(parts[2])
        addr = ref(r, c)
        if r > len(rows) or c > len(rows[0]):
            raise ValueError(f"{addr} 超出表样范围")
        if k in parsed or (r, c) in points:
            raise ValueError(f"第 {i} 行重复使用指标编码或单元格 {addr}")
        points.add((r, c))
        label = _caption(parts[3]) if len(parts) == 4 else ""
        parsed[k] = (r, c, label, "")
        saved.append("\t".join([*k, addr, label]).strip())
        top = min(r, top)
    for a, b, f, g in merges:
        if any(a <= r <= f and b <= c <= g for r, c in points):
            raise ValueError(f"合并区域 {ref(a, b)}:{ref(f, g)} 与金额单元格重叠，请先拆分")
    return dict(kind="pins", pins="\n".join(saved)), parsed, top


def extract(data, raw):
    if not isinstance(raw, dict):
        raise ValueError("请配置报表取值范围")
    rows = data["rows"]
    merges = list(excel._merge_ranges(data["merges"]))
    if raw.get("kind") == "pins":
        return _pins(raw.get("pins", ""), rows, merges)
    if raw.get("kind", "area") != "area":
        raise ValueError("请选择取值方式")
    r, c, b, d = _range(raw.get("area", ""), len(rows), len(rows[0]))
    x = _col(raw.get("rowCode", ""))
    y = _row(raw.get("colCode"))
    label_col = _col(raw.get("rowName", ""))
    t = _row(raw.get("colName"))
    if not (0 < x < c and 0 < y < r):
        raise ValueError("行码列应位于取值区左侧，列码行应位于取值区上方")
    if (
        (raw.get("rowName") and not label_col)
        or (raw.get("colName") and not t)
        or label_col >= c
        or t >= r
        or label_col == x
        or t == y
    ):
        raise ValueError("行名和列名需在取值区外，与编码位置区分，也可以留空")
    labels = {}
    for a, z, f, g in merges:
        if a <= b and f >= r and z <= d and g >= c:
            raise ValueError(f"金额区包含合并单元格 {ref(a, z)}:{ref(f, g)}，请先拆分或改用逐格定位")
        if (a <= b and f >= r and z <= x <= g) or (z <= d and g >= c and a <= y <= f):
            raise ValueError(f"编码位置包含合并区域 {ref(a, z)}:{ref(f, g)}，无法唯一定位指标")
        if z <= label_col <= g:
            for i in range(max(a, r), min(f, b) + 1):
                labels[i, label_col] = rows[a - 1][z - 1]
        if a <= t <= f:
            for j in range(max(z, c), min(g, d) + 1):
                labels[t, j] = rows[a - 1][z - 1]

    def axis(horizontal, begin, end, pos, name):
        out = {}
        for i in range(begin, end + 1):
            p, q = (i, pos) if horizontal else (pos, i)
            key = _code(rows[p - 1][q - 1], ref(p, q))
            if key in out:
                raise ValueError(f"{ref(p, q)} 的编码 {key} 重复，请补全唯一编码或改用逐格定位")
            u, v = (i, name) if horizontal else (name, i)
            label = _caption(labels.get((u, v), rows[u - 1][v - 1])) if name else ""
            out[key] = (i, label)
        return out

    left = axis(True, r, b, x, label_col)
    across = axis(False, c, d, y, t)
    spec = dict(
        kind="area",
        area=ref(r, c) + ":" + ref(b, d),
        rowCode=excel._label(x),
        rowName=excel._label(label_col),
        colCode=y,
        colName=t or "",
    )
    return spec, {(a, h): (i, j, ln, cn) for a, (i, ln) in left.items() for h, (j, cn) in across.items()}, r


def suggest(data):
    rows = data["rows"]
    h, w = len(rows), len(rows[0])
    options = {}

    def norm(s):
        return re.sub(r"[\s：:（）()]+", "", s[:50])

    def code(s):
        return bool(re.fullmatch(r"[\w().-]{1,32}", s.strip())) and not re.search(r"[\u4e00-\u9fff]", s)

    for line, row in enumerate(rows[:40], 1):
        for x, anchor in enumerate(row[:12], 1):
            if norm(anchor) not in ROW_TITLES:
                continue
            for y in range(max(1, line - 1), min(h, line + 4) + 1):
                if y >= h:
                    break
                # Never reinterpret data rows below a coded row as column codes.
                if y > line and any(code(rows[z][x - 1]) for z in range(line, y)):
                    break
                cols = rows[y - 1]
                start = next((j for j in range(x + 1, w + 1) if code(cols[j - 1])), 0)
                if not start:
                    continue
                end = start
                while end < w and code(cols[end]):
                    end += 1
                top = next(
                    (k for k in range(max(y, line) + 1, min(h, y + 4) + 1) if code(rows[k - 1][x - 1])), 0
                )
                if not top:
                    continue
                bottom = top
                while bottom < h and code(rows[bottom][x - 1]):
                    bottom += 1
                if (bottom - top + 1) * (end - start + 1) > MAX_CELLS:
                    continue
                name = next(
                    (
                        j
                        for j in range(1, start)
                        if j != x and any(norm(z[j - 1]) in NAMES for z in rows[: top - 1])
                    ),
                    0,
                )
                title = next(
                    (
                        q
                        for q in (y - 1, y + 1)
                        if 0 < q < top
                        and any(s.strip() and not code(s) for s in rows[q - 1][start - 1 : end])
                    ),
                    0,
                )
                region = ref(top, start) + ":" + ref(bottom, end)
                axis = [s.strip() for s in cols[start - 1 : end]]
                if len(set(axis)) != len(axis):
                    continue
                probes = [
                    v.strip()
                    for values in rows[top - 1 : min(top + 9, bottom)]
                    for v in values[start - 1 : end]
                ]
                rate = sum(numeric(v) is not None for v in probes) / max(1, len(probes))
                if not rate:
                    continue
                score = (
                    rate * 10
                    + (5 if y <= line else 0)
                    + (1 if title else 0)
                    + min(6, len(axis))
                    + min(4, bottom - top)
                )
                spec = dict(
                    kind="area",
                    area=region,
                    rowCode=excel._label(x),
                    rowName=excel._label(name),
                    colCode=y,
                    colName=title or "",
                )
                options[(region, x, y)] = (score, spec, ref(line, x))
            if len(options) > 24:
                break
        if len(options) > 24:
            break
    return [dict(layout=s, anchor=a) for _, s, a in sorted(options.values(), key=lambda o: -o[0])[:4]]


def adjacent(data, spec):
    """Look one line beyond the selected amount area for potentially omitted codes."""
    if spec["kind"] != "area":
        return []
    rows = data["rows"]
    h, w = len(rows), len(rows[0])
    r, c, b, d = _range(spec["area"], h, w)
    x, y = _col(spec["rowCode"]), _row(spec["colCode"])
    outside = []
    for i in (r - 1, b + 1):
        if i in (y, _row(spec["colName"])) or not 1 <= i <= h or not rows[i - 1][x - 1].strip():
            continue
        if any(numeric(v.strip()) is not None for v in rows[i - 1][c - 1 : d]):
            outside.append(ref(i, x))
    for j in (c - 1, d + 1):
        if j in (x, _col(spec["rowName"])) or not 1 <= j <= w or not rows[y - 1][j - 1].strip():
            continue
        if any(numeric(row[j - 1].strip()) is not None for row in rows[r - 1 : b]):
            outside.append(ref(y, j))
    return outside


def excerpt(data, spec, item):
    i, j, ln, cn = item
    rows = data["rows"]
    ys = {i - 1, i, i + 1}
    xs = {j - 1, j, j + 1}
    if spec["kind"] == "area":
        ys.update((_row(spec["colName"]), _row(spec["colCode"])))
        xs.update((_col(spec["rowName"]), _col(spec["rowCode"])))
    else:
        ys.add(i - 2)
        xs.add(j - 2)
    y = sorted(p for p in ys if 1 <= p <= len(rows))
    x = sorted(q for q in xs if 1 <= q <= len(rows[0]))

    def cell(p, q):
        v = rows[p - 1][q - 1]
        return v if len(v) <= 512 else v[:511] + "…"

    return dict(
        sheet=data["name"],
        addr=ref(i, j),
        label=" / ".join(s for s in (ln, cn) if s),
        cols=[excel._label(q) for q in x],
        rows=[dict(n=p, values=[cell(p, q) for q in x]) for p in y],
    )

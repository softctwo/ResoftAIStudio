"""Distinguish identical source definitions from proof of parallel coverage."""

from collections import defaultdict
import re
import unicodedata


def standard(value):
    return unicodedata.normalize("NFKC", value).strip().casefold()


def same_definitions(catalog):
    # Compare schemas only within the same physical table name. A normalized
    # key can span many systems, so keep each peer list just once.
    names = defaultdict(list)
    for key in catalog.tables:
        if key not in catalog.archive:
            names[standard(key[1])].append(key)
    result = []
    for keys in names.values():
        if len(keys) < 2:
            continue
        layouts = defaultdict(list)
        for key in keys:
            layout = tuple(
                sorted(
                    tuple(
                        standard(catalog.cols[rid][name])
                        for name in ("field", "label", "name", "type", "key", "required", "domain")
                    )
                    for rid in catalog.tables[key]
                )
            )
            layouts[layout].append(key)
        result.extend(tuple(group) for group in layouts.values() if len({k[0] for k in group}) > 1)
    return result


def mentioned(key, business, physical):
    """Recognize an explicit system label, not an incidental substring of an identifier."""
    name = re.sub(r"(?:业务系统|系统|平台)$", "", standard(key[0]))
    if re.fullmatch(r"[\u4e00-\u9fff]{2,24}", name):
        return bool(re.search(r"(?<![非除])" + re.escape(name), business))
    if re.fullmatch(r"[a-z][a-z0-9]{2,29}", name):
        code = r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])"
        return bool(re.search(code, physical) or re.search(code, business))
    return False


class Scope:
    def __init__(self, groups, target):
        self.unresolved = {}
        self.explicit = set()
        self.excluded = set()
        goal, name = standard(target["label"]), standard(target["table"])
        for group in groups:
            named = [key for key in group if mentioned(key, goal, name)]
            if len(named) == 1:
                self.explicit.add(named[0])
                self.excluded.update(k for k in group if k != named[0])
            else:
                for key in group:
                    self.unresolved[key] = group

    def notice(self, key):
        peers = self.unresolved.get(key)
        if not peers:
            return ""
        names = "、".join(k[0][:32] for k in peers[:4]) + ("等" if len(peers) > 4 else "")
        return f"同构来源涉及 {len(peers)} 个系统（{names}）。排列顺序不代表优先级，需区分镜像与独立客群，核实重叠和去重键。"

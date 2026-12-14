"""Isolated metadata-only entry point. Run with python -I -B, reading JSON on stdin.

The prediction packet contains no reference data, customer DB, project state,
prompt history, filename or partition. Only explicit local-model modes get a port.
"""

import hashlib
import json
from pathlib import Path
import os
import sqlite3
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def validate(doc):
    def obj(item, keys, lists=()):
        if not isinstance(item, dict) or set(item) != set(keys.split()) | set(lists):
            raise ValueError("只允许独立的源表、目标表定义")
        if not all(isinstance(item[k], str) for k in keys.split()) or not all(
            isinstance(item[k], list) for k in lists
        ):
            raise ValueError("元数据结构无效")

    obj(doc, "", ("sources", "targets"))
    base = "field name type key required domain"
    seen = set()
    for col in doc["sources"]:
        obj(col, "system table label " + base)
        key = tuple(col[k].casefold() for k in ("system", "table", "field"))
        if not all(key) or key in seen:
            raise ValueError("源系统、表、字段须明确且唯一")
        seen.add(key)
    ids = set()
    for target in doc["targets"]:
        obj(target, "id table label", ("fields",))
        if not target["id"] or target["id"] in ids or not 1 <= len(target["fields"]) <= 512:
            raise ValueError("目标表 ID 重复或字段数超限")
        ids.add(target["id"])
        fields = set()
        for col in target["fields"]:
            obj(col, "id " + base)
            if not col["id"] or col["id"] in fields:
                raise ValueError("目标字段 ID 缺失或重复")
            fields.add(col["id"])


def sha(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def legacy(doc, *, modules):
    """Run the existing discovery + field Agent without prior assets or manual table hints.

    Relaxation for sparse, keyless catalogs: also measure its first candidate when it
    does not auto-pick a main table. Mark relaxation explicitly and keep missing rules empty.
    """
    agent_discover, agent_fields, customer, mapping_agent = modules
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        db.executescript(customer.SCHEMA)
        assets = {}
        for n, col in enumerate(doc["sources"], 1):
            s = col["system"]
            a = assets.setdefault(s, dict(system=s, id=sha(s)[:24], version=1))
            db.execute(
                "INSERT INTO customer_fields VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    a["id"],
                    sha([col["table"], col["field"]]),
                    col["table"],
                    col["field"],
                    col["type"],
                    col["name"],
                    col["label"],
                    {"Y": "N", "N": "Y"}.get(col["required"], ""),
                    col["key"],
                    col["domain"],
                    "",
                    n,
                    "",
                    "",
                    "",
                ),
            )
        result = {}
        for t in doc["targets"]:
            pins = dict(table=t["table"], label=t["label"], purpose="", assets=list(assets.values()))
            cols = [dict(c, usage="", rule="", aux=False, line=i) for i, c in enumerate(t["fields"], 1)]
            rep, _ = agent_discover.discover(db, cols, pins)
            auto = rep["choices"][: 3200 // len(cols)]
            fallback = [
                v["id"]
                for v in rep["candidates"]
                if v["hits"] and v["columns"] <= 4096 and "历史或中间表" not in v["risks"]
            ][:1]
            _, mains, helpers, _ = mapping_agent.discovery_scope(db, cols, pins, auto or fallback)
            branches = []
            cache = {}
            for main in mains:
                b = agent_fields.branch(
                    db, cols, agent_discover.scene_profile(cols), main, helpers[:36], cache
                )
                rows = {}
                for r in b["rows"]:
                    opts = sorted(r["options"], key=lambda x: x["id"] != r["proposed"])
                    refs = [[o["system"], o["table"], o["column"]["field"]] for o in opts]
                    best = opts[0] if opts else {}
                    rows[r["id"]] = dict(
                        refs=refs[:1],
                        kind=best.get("rule", "") if best.get("route") != "汇总" else "汇总",
                        value="",
                        candidates=refs[:3],
                        why=r["status"],
                        selected=bool(r["proposed"]),
                    )
                branches.append(dict(main=[main["system"], main["table"]], rows=rows))
            result[t["id"]] = dict(branches=branches, auto=len(auto), relaxed=bool(not auto and branches))
    db.close()
    return result


def restrict(event, args, port=None):
    # Defense in depth for the in-process predictors after imports, not an OS sandbox.
    if port:
        if event == "socket.__new__" or event == "socket.getaddrinfo" and args[0] == "127.0.0.1":
            return
        if event == "socket.connect" and args[1] == ("127.0.0.1", port):
            return
    if event == "open" or event.startswith(("socket.", "subprocess.", "os.", "ctypes.")):
        raise PermissionError("预测期间禁止文件、进程和网络访问")


def main():
    mode = sys.argv[1]
    port = None
    if mode in ("peer", "full_model"):
        if mode == "peer":
            from server.agent_peer import predict
        else:
            from scripts.mapping_lab.full_model import predict

        "127.0.0.1".encode("idna")
        port = int(os.environ["RESOFT_OLLAMA_PORT"])
        call = predict
    elif mode == "baseline":
        from server import agent_discover, agent_fields, customer, mapping_agent
        from functools import partial

        call = partial(legacy, modules=(agent_discover, agent_fields, customer, mapping_agent))
    elif mode == "agent":
        from server.agent_first_pass import predict

        call = predict
    else:
        raise ValueError("未知预测器")
    doc = json.loads(sys.stdin.buffer.read())
    validate(doc)
    sys.addaudithook(lambda e, a: restrict(e, a, port))
    result = call(doc)
    sys.stdout.buffer.write(
        json.dumps(
            dict(mode=mode, input=sha(doc), results=result), ensure_ascii=False, sort_keys=True
        ).encode()
    )


if __name__ == "__main__":
    main()

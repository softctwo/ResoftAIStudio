"""One read-only projection cache per worker and authorized, repeated source contract.

No cache crosses a project, group, source-system/table binding, or invocation.
Standalone ETL and replay continue to use their original isolated loaders.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from . import batches, etl_runtime, materials

# Keep headroom below SQLite's usual ten attached databases. Extra sources use normal staging.
LIMIT = 8


class Shared:
    def __init__(self, service, project, folder, plan, bindings):
        self.service = service
        self.project = project
        self.folder = Path(folder)
        self.bindings = {b["key"]: b for b in bindings}
        self.plans = {s["key"]: s for s in plan["sources"] if len(s["refs"]) > 1}
        self.owners = {s["id"]: s["sources"] for s in plan["scenes"]}
        self.cache = {}

    def create(self, source, reader, progress):
        k = source["key"]
        b = self.bindings[k]
        path = self.folder / (uuid4().hex + ".sqlite3")
        # Scratch column names are generated; no material header is parsed as SQL.
        aliases = {f.casefold(): "c" + str(i) for i, f in enumerate(source["fields"])}
        draft = dict(table="staged", fields=list(aliases.values()))
        step = "装载共享源表 " + source["table"]
        progress(step, 0)
        with closing(sqlite3.connect(path)) as db:
            etl_runtime._configure(db)
            count = etl_runtime._stage(
                db,
                reader,
                b | dict(columns={f: b["columns"][f] for f in source["fields"]}),
                draft,
                "origin",
                lambda _, n: progress(step, n),
            )
            indices = {
                tuple(aliases[f.casefold()] for f in r["join"][1].split(","))
                for r in source["refs"]
                if r["join"]
            }
            db.set_progress_handler(lambda: progress("建立共用关联索引", count) or 0, 250000)
            for i, fields in enumerate(sorted(indices)):
                db.execute("CREATE INDEX j" + str(i) + " ON staged(" + ",".join(fields) + ")")
            db.commit()
        self.cache[k] = (path, aliases, count, batches.digest(path))

    def stage(self, scene):
        owners = self.owners[scene]

        def prepare(conn, reader, binding, entry, line_field, progress, i):
            k = owners[i]
            source = self.plans.get(k)
            if not source:
                return None
            if hasattr(conn, "getlimit"):
                cap = min(LIMIT, conn.getlimit(sqlite3.SQLITE_LIMIT_ATTACHED))
            else:
                cap = LIMIT
            if sum(1 for r in conn.execute("PRAGMA database_list") if r[1] not in ("main", "temp")) >= cap:
                return None
            b = self.bindings[k]
            cols = {name.casefold(): value for name, value in b["columns"].items()}
            if (
                b["sha"] != binding["sha"]
                or b["source"] != binding["source"]
                or source["table"].casefold() != entry.get("physical", entry["table"]).casefold()
                or any(cols.get(n.casefold()) != v for n, v in binding["columns"].items())
            ):
                raise ValueError("共享源表契约与场景绑定不一致，请重新预检")
            reused = k in self.cache
            if not reused:
                self.create(source, reader, progress)
            path, aliases, count, sha = self.cache[k]
            if reused:
                progress("复核共享原件 " + entry["table"], 0)
                with self.service.db() as main:
                    doc = materials.get(main, self.project, b["source"]["id"])
                if doc["sha"] != b["sha"]:
                    raise ValueError("共享原件登记已变化，请重新联调")
                materials.verify(self.service, self.project, doc)
                if batches.digest(path) != sha:
                    raise ValueError("共享临时库摘要发生变化，请重新联调")
            schema = "__rp_read_" + str(i)
            conn.execute(
                "ATTACH DATABASE ? AS " + schema, (path.resolve().as_uri() + "?mode=ro&immutable=1",)
            )
            names = ",".join('"' + s.replace('"', '""') + '"' for s in [line_field, *entry["fields"]])
            fields = ",".join(["origin", *(aliases[f.casefold()] for f in entry["fields"])])
            # Indexes serve joins only. The primary scan must preserve physical input order.
            order = " NOT INDEXED" if not i else ""
            conn.execute(
                f'CREATE TEMP VIEW "{entry["table"]}" ({names}) AS SELECT {fields} FROM {schema}.staged{order}'
            )
            return count, "reuse" if reused else "first"

        return prepare

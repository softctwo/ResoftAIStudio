"""Reproducible two-version metadata benchmark with synthetic source definitions."""

import sys
import io
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import customer, materials, workbench, worklist  # noqa: E402


def main():
    with tempfile.TemporaryDirectory() as td:
        s = workbench.Workbench(td)
        project = s.new_project("规模测试")["id"]

        def call(op, **kw):
            return customer.handle(
                s, dict(project=project, op=op, actor="测试", confirmed=True, acceptRemoved=True) | kw
            )

        def stamp(label, t):
            print(label, round(time.monotonic() - t, 3), flush=True)
            return time.monotonic()

        for version in range(2):
            data = (
                "table,field,type,name,nullable,pk\n"
                + "".join(
                    f"T{i // 100:04},F{i % 100:04},{'NUMBER(18)' if version and i % 79 == 0 else 'VARCHAR(16)'},字段{i},N,N\n"
                    for i in range(100000)
                )
            ).encode()
            start = time.monotonic()
            doc = materials.store(s, project, "合成.csv", len(data), io.BytesIO(data))
            start = stamp("store", start)
            opts = dict(
                system="核心",
                source=dict(id=doc["id"]),
                columns=dict(
                    table="table", field="field", type="type", name="name", nullable="nullable", key="pk"
                ),
            )
            info = call("preview", **opts)
            start = stamp("preview", start)
            saved = call("save", **opts, token=info["token"], parent=info["parent"])
            start = stamp("save", start)
            rs = call("fields", id=saved["id"], q="T0999.F0099")
            assert rs["total"] == 1
            start = stamp("find field", start)
            first = call("fields", id=saved["id"])
            assert first["total"] == 100000
            start = stamp("page 1", start)
            r = worklist.handle(s, dict(project=project, op="search", q="T0999.F0099"))
            assert len(r["items"]) == 1
            start = stamp("search", start)
            print({k: info["summary"][k] for k in ["fields", "tables", "modified", "unchanged", "high"]})
        print("Size MB", [(p.name, int(p.stat().st_size / 1024**2)) for p in Path(td).glob("*.sqlite3")])
        s.workers.shutdown()


if __name__ == "__main__":
    main()

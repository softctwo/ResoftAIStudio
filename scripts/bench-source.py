"""1,000 tables, 100,000 fields. Only the last table has matching business names."""

import io
import sys
import tempfile
from pathlib import Path
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import blueprint, customer, interviews, mapping_store, materials, workbench  # noqa: E402


def main():
    with tempfile.TemporaryDirectory(prefix="regpilot-metadata-") as root:
        s = workbench.Workbench(root)
        try:
            p = s.new_project("合成项目")["id"]
            src = (
                "table,field,type,name,nullable,pk\n"
                + "".join(
                    f"T{i // 100:04},F{i % 100:04},VARCHAR(16),项目字段{i},N,{'Y' if i % 100 == 0 else 'N'}\n"
                    for i in range(100000)
                )
            ).encode()
            doc = materials.store(s, p, "合成.csv", len(src), io.BytesIO(src))
            args = dict(
                project=p,
                system="核心",
                actor="实施组",
                confirmed=True,
                acceptRemoved=True,
                source=dict(id=doc["id"]),
                columns=dict(
                    table="table", field="field", type="type", name="name", nullable="nullable", key="pk"
                ),
            )
            preview = customer.handle(s, args | dict(op="preview"))
            asset = customer.handle(
                s, args | dict(op="save", parent=preview["parent"], token=preview["token"])
            )["id"]
            data = blueprint.empty()
            data["目标表目录"].append(["T1", "RPT_UNIT", "合成示例"])
            data["取数场景"].append(["S1", "T1", "全量"])
            for i in range(100):
                data["目标字段"].append(
                    [
                        "T1",
                        "D" + str(i),
                        f"F{i:04}",
                        "项目字段" + str(99900 + i),
                        "VARCHAR(16)",
                        "Y" if i == 0 else "N",
                        "Y",
                    ]
                )
                data["字段映射"].append(["S1", "D" + str(i)])
            mapping_store.save(s, p, dict(name="规模验证.xlsx", sheets=blueprint.sheets(data)), 0, "基线")

            def call(op, **kw):
                start = monotonic()
                result = interviews.handle(
                    s, dict(project=p, op=op, scene="S1", version=1, actor="实施组", confirmed=True) | kw
                )
                print(op, round(monotonic() - start, 3), "s", flush=True)
                return result

            tables = call("sourceTables")
            first = tables["tables"][0]
            assert first["table"] == "T0999" and first["exact"] == 100 and tables["total"] == 1000
            spec = dict(asset=asset, table=first["table"])
            match = call("sourceFields", **spec)
            assert match["safe"] == 100
            wrong = call("sourceFields", asset=asset, table="T0998")
            assert not wrong["safe"]
            selected = spec | dict(
                token=match["token"],
                choices=[dict(id=t["id"], field=t["recommended"], direct=True) for t in match["rows"]],
            )
            result = call("sourceImpact", **selected)
            assert result["impact"]["afterInfo"]["ready"]
            saved = call("sourceApply", **selected, stamp=result["stamp"], note="合成验证")
            assert saved["version"] == 2
            print(
                "Verified selection, semantic mismatch exclusion, impact and adoption for 100,000 synthetic definitions."
            )
        finally:
            s.workers.shutdown()


if __name__ == "__main__":
    main()

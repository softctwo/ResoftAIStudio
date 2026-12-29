"""合成宽表容量核对：800 列材料与 600 字段映射。作者：张彦龙。"""

from __future__ import annotations

import io
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import mapping_engine, mapping_store, materials, standard_spec, workbench
from server.test_wide_table import mapping_rows, standard_rows


def main():
    headers = [f"c{n}" for n in range(800)]
    body = ",".join(headers) + "\n" + ",".join("1" for _ in headers) + "\n"
    raw = body.encode()
    started = time.perf_counter()
    with tempfile.TemporaryDirectory() as folder:
        service = workbench.Workbench(folder)
        try:
            project = service.new_project("合成宽表基准")["id"]
            doc = materials.store(service, project, "wide.csv", len(raw), io.BytesIO(raw))
            with materials.table(service, project, doc, {"id": doc["id"]}) as (found, rows):
                assert found == headers
                assert next(rows)[1] == ["1"] * 800
        finally:
            service.workers.shutdown()
    material_s = time.perf_counter() - started
    started = time.perf_counter()
    compiled = mapping_engine.inspect_rows(mapping_store.prepare(mapping_rows(600)))
    assert compiled["summary"]["errorCount"] == 0
    mapping_s = time.perf_counter() - started
    started = time.perf_counter()
    tables = standard_spec.contract(None, standard_rows(600))
    assert len(tables[0]["fields"]) == 600
    standard_s = time.perf_counter() - started
    print(
        f"wide-table material={material_s:.3f}s mapping={mapping_s:.3f}s standard={standard_s:.3f}s"
    )


if __name__ == "__main__":
    main()

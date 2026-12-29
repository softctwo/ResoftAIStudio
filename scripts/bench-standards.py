"""Generate target-only data in a throwaway project and check the full adoption path."""

import argparse
import base64
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import standards, standard_spec as spec, workbench, mapping_store, volume_limits  # noqa: E402


def run(tables, columns):
    values = [
        dict(
            table=f"RPT_{n:03}",
            label=f"明细报表{n}",
            domain="报送",
            fields=[
                [f"field_{i}", f"字段{i}", "VARCHAR(40)" if i else "INTEGER", "N" if i else "Y", "Y"]
                for i in range(columns)
            ],
        )
        for n in range(tables)
    ]
    with TemporaryDirectory(prefix="rp-interface-") as path:
        service = workbench.Workbench(path)
        try:
            source = service.new_project("模拟产品部门")["id"]
            target = service.new_project("模拟实施团队")["id"]

            def op(p, action, data):
                return standards.handle(service, dict(project=p, op=action, actor="测试员") | data)

            start = perf_counter()
            excel = spec.workbook(values)
            req = dict(
                source=dict(mode="file", name="example.xlsx", encoded=base64.b64encode(excel).decode()),
                title="基础报送接口",
                scope="shared",
                code="BASE-TEST",
            )
            token = op(source, "prepare", req)["token"]
            edition = op(source, "propose", req | dict(token=token, authorized=True, confirmed=True))
            shared = perf_counter()
            scope = dict(id=edition["id"], base=0, tables=[v["table"] for v in values])
            combined = op(target, "preview", scope)
            viewed = perf_counter()
            result = op(
                target, "apply", scope | dict(token=combined["token"], note="模拟分发", confirmed=True)
            )
            wrote = perf_counter()
            book = mapping_store.load(service, target)["book"]
            assert result["version"] == 1
            assert len(book["sheets"][3]["rows"]) == columns * tables + 1
            assert not op(target, "preview", scope | dict(base=1))["plan"]["modified"]
            print(
                f"{tables} tables, {columns * tables} columns, generate + approve {shared - start:.2f}s, preview {viewed - shared:.2f}s, verify + write {wrote - viewed:.2f}s, repeat unchanged {perf_counter() - wrote:.2f}s"
            )
        finally:
            service.workers.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tables", type=int, default=200)
    parser.add_argument("--columns", type=int, default=50)
    args = parser.parse_args()
    limit = volume_limits.table_fields()
    if not 1 <= args.tables <= 500 or not 1 <= args.columns <= limit or args.tables * args.columns > 10000:
        parser.error(f"最多 500 张表，每表最多 {limit} 字段，共计不超过 10000 个字段")
    run(args.tables, args.columns)

"""Reproduce 995k source rows + 5k ledger rows and verify every value."""

from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import workbench, materials, ledgers  # noqa: E402

try:
    import resource
except ImportError:
    resource = None


def main():
    with TemporaryDirectory() as tmp:
        s = workbench.Workbench(tmp)
        project = s.new_project("合成台账")["id"]
        path = Path(tmp) / "a.csv"
        with path.open("w", encoding="utf8", newline="") as g:
            print("业务编号,数据日期,余额", file=g)
            for n in range(995000):
                g.write(f"{n:08},2026-11-30,{n}.67\n")
        with path.open("rb") as g:
            doc = materials.store(s, project, "input.csv", path.stat().st_size, g)

        def call(op, **kw):
            return ledgers.handle(s, dict(op=op, project=project, actor="压测") | kw)

        f = call("plan", source=dict(id=doc["id"]))["form"]
        f.update(
            owner="合成岗位",
            date="2026-11-30",
            code="L_01",
            name="测试",
            scope="模拟",
            purpose="测试",
            exit="无",
            expires="2099-01-01",
        )
        f["columns"][0]["key"] = True
        rows = [
            dict(id=uuid.uuid4().hex, values=[f"{n:08}", "2026-11-30", "12345.67"], receipt="来源登记")
            for n in range(995000, 1000000)
        ]

        def check(label):
            nonlocal a
            print(
                label,
                "seconds",
                round(time.perf_counter() - a, 2),
                "peakMiB",
                round(
                    resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                    / (1024**2 if sys.platform == "darwin" else 1024),
                    1,
                )
                if resource
                else "n/a",
                flush=True,
            )
            a = time.perf_counter()

        a = time.perf_counter()
        x = call("preview", form=f, rows=rows)
        assert x["proof"]["output"] == 1000000 and x["proof"]["add"] == 5000
        check("preview")
        y = call("submit", form=f, rows=rows, confirmed=True, note="核对", token=x["proof"]["token"])
        check("submit")
        z = call(
            "approve",
            id=y["id"],
            version=y["current"],
            digest=y["digest"],
            confirmed=True,
            note="通过",
            receipt="复核",
        )
        check("approve")
        with s.db() as db:
            output = materials.get(db, project, z["material"])
            with materials.table(s, project, output, {}) as (fields, table):
                assert fields == ["业务编号", "数据日期", "余额"]
                count = 0
                for n, v in table:
                    assert v == [f"{count:08}", "2026-11-30", f"{count}.67" if count < 995000 else "12345.67"]
                    count += 1
                assert count == 1000000
        check("validate 1000000")
        s.workers.shutdown()


if __name__ == "__main__":
    main()

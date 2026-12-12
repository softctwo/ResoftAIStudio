"""Two full batches of synthetic tracker rows, incremental merge, filtered lookup and streaming export."""

from contextlib import closing
import io
from pathlib import Path
import sys
import tempfile
import time
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import diagnosis, issues, materials, operations, workbench  # noqa: E402


def run():
    with tempfile.TemporaryDirectory() as tmp:
        service = workbench.Workbench(tmp)
        project = service.new_project("测试用项目")["id"]

        def request(op, **kw):
            return issues.handle(service, dict(project=project, op=op, actor="合成回归", confirmed=True) | kw)

        def measure(title, callback):
            start = time.monotonic()
            result = callback()
            print(title, round(time.monotonic() - start, 3), "s", flush=True)
            return result

        try:
            for version in range(2):
                raw = (
                    "ID,标题,分类,负责人,优先级,状态,处理说明,描述,所属模块\n"
                    + "".join(
                        f"T{i:05d},汇总对账异常 {i},数据问题,处理人{i % 21},中,{'待复测' if i % 5 == 0 and version else '待处理'},核实样本,批次{i},合计\n"
                        for i in range(5000)
                    )
                ).encode()
                doc = materials.store(service, project, "合成.csv", len(raw), io.BytesIO(raw))
                source = dict(id=doc["id"])
                cfg = dict(
                    source=source,
                    tracker="合成缺陷",
                    bind={
                        f["key"]: f["header"]
                        for f in request("match", source=source)["fields"]
                        if f["header"]
                    },
                )
                plan = measure("preview", lambda: request("preview", **cfg))
                saved = measure("commit", lambda: request("submit", **cfg, digest=plan["digest"]))
                assert saved["added"] == (0 if version else 5000)
                assert saved["updated"] == (1000 if version else 0)
                print(plan["stats"])
            assert (
                measure("search", lambda: operations.case_list(service, dict(project=project, q="T04999")))[
                    "total"
                ]
                == 1
            )
            assert (
                measure("project overview", lambda: operations.overview(service, project))["caseStats"][
                    "total"
                ]
                == 5000
            )
            board = measure(
                "group signals", lambda: diagnosis.handle(service, dict(project=project, op="index"))
            )
            assert board["groups"][0]["all"] == 5000
            with closing(measure("export", lambda: request("export", format="zip")).stream) as file:
                with zipfile.ZipFile(file) as archive:
                    assert archive.testzip() is None
                    assert len(archive.read("03_处理历史.csv").splitlines()) == 6001
                    assert len(archive.read("04_来源快照.csv").splitlines()) == 6001
        finally:
            service.workers.shutdown()


if __name__ == "__main__":
    run()

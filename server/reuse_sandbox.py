"""Disposable local worksheet runs. All inputs originate in fixed synthetic examples."""

from __future__ import annotations
from contextlib import contextmanager
from hashlib import sha256
import io
from pathlib import Path
from tempfile import TemporaryDirectory

from . import batches, delta_facts, delta_review, materials, standard_spec
from .workbench import Workbench

DAY = "2026-11-30"
WHO = "合成回归"


def pair(column):
    return dict(left=column, right=column)


class Session:
    def __init__(self, service):
        self.s = service
        self.project = service.new_project("用例临时项目")["id"]
        self.artifacts = {}
        self.inputs = []
        self.steps = []
        self.active = ""

    def begin(self, key, topic):
        self.active = key
        self.title = topic
        self.inputs = []

    def file(self, label, value):
        content = value.encode("utf-8-sig") if isinstance(value, str) else value
        name = f"{self.active}/{label}"
        if name in self.artifacts and self.artifacts[name] != content:
            raise ValueError("同名用例材料不一致")
        self.artifacts[name] = content
        if name not in self.inputs:
            self.inputs.append(name)
        return content

    def material(self, label, value):
        content = self.file(label, value)
        doc = materials.store(self.s, self.project, label, len(content), io.BytesIO(content))
        return dict(id=doc["id"])

    def compare(self, label, left, right, header="合同,金额", keys=("合同",), **patch):
        cfg = (
            dict(
                name=label,
                date=DAY,
                mode="detail",
                scheme="历史报送",
                units=pair("元"),
                keys=[pair(k) for k in keys],
                value=pair("金额"),
                left=self.material(label + "-本次.csv", header + "\n" + left),
                right=self.material(label + "-基准.csv", header + "\n" + right),
            )
            | patch
        )
        result = batches.submit(
            self.s, self.project, dict(config=cfg, actor=WHO), demo=4, inline=lambda *_: None
        )
        task = batches.detail(self.s, self.project, result["id"])
        if task["state"] != "ready":
            raise ValueError("用例批次未完成 · " + task["step"])
        rows = batches.handle(self.s, dict(op="records", id=task["id"], project=self.project, filter="diff"))[
            "items"
        ]
        if not rows:
            return [], None
        with self.s.db() as db:
            facts = delta_facts.prepare(
                self.s,
                db,
                self.project,
                dict(run=task["id"], view="results", keys=[v["k"] for v in rows]),
                verify=True,
            )
        return facts["items"], facts

    def inspect(self, facts, form):
        with self.s.db() as db:
            return delta_review.inspect(self.s, db, self.project, facts, form)

    def check(self, title, stage, method, note, expected, actual):
        if not expected or expected.keys() != actual.keys():
            raise ValueError("回归用例指标范围有变化")
        metrics = [
            dict(field=k, expected=str(value), actual=str(actual[k]), ok=value == actual[k])
            for k, value in expected.items()
        ]
        self.steps.append(
            dict(
                code=self.active,
                topic=self.title,
                title=title,
                stage=stage,
                method=method,
                note=note,
                inputs=list(self.inputs),
                metrics=metrics,
                ok=all(v["ok"] for v in metrics),
            )
        )

    def result(self, scenario):
        files = [
            dict(name=name, sha=sha256(content).hexdigest(), bytes=len(content))
            for name, content in self.artifacts.items()
        ]
        summary = dict(
            steps=self.steps,
            files=files,
            scenario=scenario,
            checks=sum(len(s["metrics"]) for s in self.steps),
            passed=sum(sum(v["ok"] for v in s["metrics"]) for s in self.steps),
        )
        return summary | dict(token=standard_spec.digest(summary))


@contextmanager
def isolated():
    with TemporaryDirectory(prefix="regpilot-trial-") as root:
        service = Workbench(Path(root), seed_examples=False)
        try:
            yield Session(service)
        finally:
            service.workers.shutdown(wait=True)

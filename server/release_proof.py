"""Validate immutable project evidence at plan creation, approval and dispatch."""

from __future__ import annotations

import hashlib
import json
from . import batches, quality_evidence, trace_proof
from .workbench import checked


def _ref(db, project, kind, key):
    if kind not in ("task", "batch"):
        raise ValueError("请选择测试成果或已签收的交付批次")
    proof = trace_proof.Proof(db, project).one(kind, key)
    if proof["category"] not in ("test", "compliance", "compare", "cross", "detail", "batch"):
        raise ValueError("请选择数据验证成果")
    if proof.get("sample"):
        raise ValueError("合成演练不可作为远程发布依据")
    if proof["issues"]:
        raise ValueError("发布依据未通过复核 · " + "、".join(proof["issues"]))
    return proof


def snapshot(db, project, ref, service=None):
    if not ref:
        return None
    if not isinstance(ref, dict):
        raise ValueError("请重新选择发布依据")
    key = checked(ref.get("id"), 40)
    kind = checked(ref.get("kind"), 10)
    proof = _ref(db, project, kind, key)
    if kind == "batch":
        run = db.execute("SELECT * FROM batch_runs WHERE project=? AND id=?", (project, key)).fetchone()
        if db.execute(
            """SELECT 1 FROM batch_hits h JOIN cases c ON c.id=h.ticket WHERE h.run=?
          AND c.project=? AND json_extract(c.content,'$.status')!='已关闭'""",
            (key, project),
        ).fetchone():
            raise ValueError("关联批次仍有未关闭的问题")
        if service:
            batches.verify_result(service, project, run)
        digest = run["sha"]
    else:
        run = db.execute("SELECT * FROM quality_runs WHERE project=? AND id=?", (project, key)).fetchone()
        if run:
            if service:
                quality_evidence.path_for(service, run)
            digest = run["sha"]
        else:
            src = db.execute(
                "SELECT payload,result FROM tasks WHERE project=? AND id=?", (project, key)
            ).fetchone()
            digest = hashlib.sha256(json.dumps(list(src), ensure_ascii=False).encode()).hexdigest()
    return {name: proof[name] for name in ("id", "kind", "title", "detail", "time")} | dict(sha=digest)


def verify(db, row, service=None):
    item = json.loads(row["plan"]).get("proof")
    if not item:
        return False
    if snapshot(db, row["project"], item, service) != item:
        raise ValueError("验证成果已变化，请重新核对依据并预检")
    return True


def choices(db, project, term):
    result = []
    for r in db.execute(
        """SELECT * FROM (
        SELECT id,'task' kind,title,created stamp FROM tasks WHERE project=? AND kind IN ('test','compliance','compare','detail','cross')
          AND status='done' AND filename!='' AND issues=0
        UNION ALL SELECT id,'batch',json_extract(config,'$.name'),completed FROM batch_runs
          WHERE project=? AND state='ready' AND review!='{}' AND demo=0)
        WHERE instr(lower(title||' '||id),lower(?))>0 ORDER BY stamp DESC LIMIT 101""",
        (project, project, checked(term, 90)),
    ):
        try:
            result.append(snapshot(db, project, dict(r)))
        except ValueError:
            continue
    return result[:100]

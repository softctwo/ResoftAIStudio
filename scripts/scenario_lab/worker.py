"""Isolated second stage. No input files, no project context, no network."""

import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.mapping_lab.worker import restrict, sha, validate
from server import agent_first_pass as first, scenario_agent as agent


def run(data, mode):
    if mode not in ("questions", "interview"):
        raise ValueError("无效的试验阶段")
    agent.shape(
        data, "sources targets" if mode == "questions" else "sources targets replies"
    )
    validate({k: data[k] for k in ("sources", "targets")})
    responses = data.get("replies", {})
    if not isinstance(responses, dict) or not responses.keys() <= {
        t["id"] for t in data["targets"]
    }:
        raise ValueError("答复与元数据不匹配")
    directory = agent.Directory(first.Catalog(data["sources"]))
    result = {}
    for target in data["targets"]:
        key = target["id"]
        interview = agent.Interview(directory, target)
        if mode == "questions":
            result[key] = interview.prompt()
        elif key in responses:
            result[key] = interview.generate(responses[key])
        else:
            # Never drop a silent table, or count it as confirmed.
            result[key] = interview.before
    return dict(mode=mode, input=sha(data), results=result)


if __name__ == "__main__":
    data = json.loads(sys.stdin.buffer.read())
    sys.addaudithook(restrict)
    result = run(data, sys.argv[1])
    sys.stdout.buffer.write(
        json.dumps(result, sort_keys=True, ensure_ascii=False).encode()
    )

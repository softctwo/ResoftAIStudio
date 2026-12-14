"""Build an offline review page. Every customer-supplied string remains data."""

import base64
import hashlib
import json
from pathlib import Path

from server import agent_followup, agent_priority
from . import benchmark, expansion, workbook


def source(refs):
    return "\n".join(" / ".join(r) for r in refs)


def packet(out, results, metrics):
    gold = benchmark.load(out, "gold")
    seal = benchmark.load(out, "sealed")
    questions = {}

    def index(text):
        return questions.setdefault(text, len(questions))

    tables = []
    for code, item in results["agent"].items():
        answer = gold[code]
        methods = {k: data[code] for k, data in results.items()}
        fields = []
        for i, x in enumerate(item["audit"]):
            if not x["ref"]["present"]:
                continue
            ref = x["ref"]
            row = dict(
                **answer["fields"][x["fid"]],
                scenario=x["group"],
                comparable=x["score"],
                kind=ref["kind"],
                alias=ref["implicitAlias"],
                truth=source(ref["refs"]) or " / ".join(filter(None, ref["rawSource"])),
                rule=ref["rule"],
                value=ref["value"],
                sheet=ref["sheet"],
                line=ref["line"],
                predictions={},
            )
            for k, y in methods.items():
                check = y["audit"][i]
                pred = check["pred"]
                who, ask = agent_followup.next_step(check)
                row["predictions"][k] = dict(
                    branch=check["branch"],
                    hit=check["hit"],
                    exact=check["exact"],
                    error=check["error"],
                    rule=pred.get("kind", ""),
                    source=source(pred.get("refs", [])),
                    why=pred.get("why", ""),
                    ambiguous=bool(pred.get("ambiguous")),
                    priority=agent_priority.questions(pred),
                    action=index(who + " · " + ask),
                )
                if k in expansion.LEVELS:
                    row["predictions"][k].update(change=check["change"], synthetic=check["synthetic"])
            fields.append(row)
        tables.append(
            dict(
                key=code,
                title=answer["title"],
                physical=answer["table"],
                split=item["split"],
                group=item["group"],
                counts={k: y["stats"] for k, y in methods.items()},
                gaps={k: agent_followup.coverage(answer, y["audit"]) for k, y in methods.items()},
                fields=fields,
            )
        )
    return dict(
        profile=benchmark.load(out, "profile"),
        stamp=seal["input"][:12],
        model=seal["model"],
        labels={k: workbook.NAMES[k] for k in results},
        expansions={k: v for k, v in expansion.LEVELS.items() if k in results},
        metrics=metrics,
        questions=list(questions),
        tables=tables,
    )


def render(out, results, metrics):
    # A JSON data block cannot end early even when a spreadsheet contains
    # malicious markup. The template renders all values using textContent.
    data = json.dumps(packet(out, results, metrics), ensure_ascii=False, separators=(",", ":"))
    data = data.replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
    template = Path(__file__).with_name("review.html").read_text(encoding="utf-8")
    for tag in ("style", "script"):
        body = template.split("<" + tag + ">", 1)[1].split("</" + tag + ">", 1)[0]
        digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode("ascii")
        template = template.replace("@" + tag + "-hash@", digest)
    return template.replace("@data@", data).encode("utf-8")

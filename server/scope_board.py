"""Compose live per-report readiness without modifying earlier attestations."""

from __future__ import annotations
from collections import Counter
from . import (
    dossier_sources as sources,
    requirements,
    scope_plan as plan,
    scope_store as store,
    scope_evidence as proof,
)
from .workbench import checked


def public_links(links):
    return {stage: {k: v for k, v in link.items() if k != "member"} for stage, link in links.items()}


def assessed_links(row, links, items):
    def group(stage):
        return [items[ref["key"]] for ref in links.get(stage, {}).get("refs", []) if ref["key"] in items]

    issues = {}
    mappings = {x["scene"] for x in group("mapping")}
    extracts = {x["scene"] for x in group("extract")}
    if mappings and extracts and mappings != extracts:
        issues["extract"] = "取数设计与联调场景未逐一对应"
    editions = {x["id"] for x in group("rulebook")}
    applied = {x["edition"] for stage in ("test", "compliance") for x in group(stage) if x.get("edition")}
    if editions and applied and not applied.issubset(editions):
        issues["rulebook"] = "测试引用的规则版本与本行登记不一致"
    if editions and any(s in row["stages"] for s in ("test", "compliance")):
        if not editions.issubset(applied):
            issues["rulebook"] = "仍有登记的规则版本未被本行测试结果引用"
    return issues


def warnings(row, item):
    notes = [*item["warnings"]]
    if item.get("org") and plan.keytext(item["org"]) != plan.keytext(row["unit"]):
        notes.append("材料机构号与清单口径文字不一致，请确认对应关系")
    if item["stage"] != "dictionary" and proof.rank(row, item)[0] < 8:
        notes.append("编号或名称未直接命中，请说明该成果如何覆盖本表")
    return notes


class Board:
    def __init__(self, db, project, current):
        self.db = db
        self.project = project
        self.current = current
        self.period = current["date"]
        self.today = requirements.today()
        self.rows = {r["id"]: r for r in current["rows"]}
        self.events = store.last(db, project, self.period)
        self.items = proof.catalog(db, project, self.period) if self.rows else {}
        self.data = {k: self._row(r) for k, r in self.rows.items()}

    def previous(self, row):
        return self.events.get((row["id"], plan.basis(row)), store.initial())

    def _row(self, row):
        prior = self.previous(row)
        links = prior["links"]
        cells = {}
        issues = assessed_links(row, links, self.items)
        for stage in row["stages"]:
            link = links.get(stage, {})
            refs = link.get("refs", [])
            cell = proof.cell(self.period, refs, self.items)
            if stage in issues and cell["state"] not in ("缺证据", "待重核", "受阻"):
                cell.update(state="受阻", problem=issues[stage])
            if cell["state"] in ("已关联", "需说明"):
                reasons = list(
                    dict.fromkeys(m for ref in refs for m in warnings(row, self.items[ref["key"]]))
                )
                if reasons:
                    cell.update(
                        state="已说明" if len(link.get("note", "")) >= 8 else "需说明", problem=reasons[0]
                    )
            cells[stage] = cell
        counts = Counter(c["state"] for c in cells.values())
        ok = counts["已关联"] + counts["已说明"]
        all_ok = ok == len(cells)
        effective = prior["state"]
        if counts["待重核"] or (not all_ok and effective in ("待复核", "已核验")):
            effective = "待重核"
        elif effective not in ("待复核", "已核验", "已退回"):
            effective = "待提交" if all_ok else "受阻" if counts["受阻"] else "待补齐"
        return row | dict(
            cells=cells,
            state=effective,
            recorded=prior["state"],
            revision=prior["revision"],
            ready=all_ok,
            done=ok,
            late=row["due"] < self.today and effective != "已核验",
            actor=prior["actor"],
            updated=prior["created"],
            seal=prior["digest"],
        )

    def require(self, key):
        key = checked(key, 40)
        if key not in self.rows:
            raise ValueError("当前清单中没有该报表，请刷新范围")
        return self.rows[key]

    def totals(self):
        by_stage = {k: Counter() for k in plan.STAGES}
        summary = Counter()
        summary["total"] = len(self.data)
        for row in self.data.values():
            summary[row["state"]] += 1
            summary["late"] += int(row["late"])
            summary["tasks"] += len(row["cells"])
            summary["done"] += row["done"]
            for k, c in row["cells"].items():
                by_stage[k][c["state"]] += 1
                by_stage[k]["total"] += 1
                by_stage[k]["done"] += int(c["state"] in ("已关联", "已说明"))
        return dict(summary=dict(summary), stages={k: dict(v) for k, v in by_stage.items()})

    def digest(self):
        return sources.signature(
            [self.current["digest"], [[r["seal"], r["state"], r["cells"]] for r in self.data.values()]]
        )

    def detail(self, row):
        event = self.previous(row)
        history = store.timeline(self.db, self.project, self.period, row["id"])
        for h in history:
            h["current"] = h["basis"] == plan.basis(row)
            h["links"] = public_links(h["links"])
        return dict(row=self.data[row["id"]], links=public_links(event["links"]), history=history)

    def verify(self, service, keys):
        chosen = {}
        for key in keys:
            if not self.data[key]["ready"]:
                raise ValueError(f"{self.rows[key]['code']} 有证据缺口、未处理风险或版本变更，请先重核")
            for link in self.previous(self.rows[key])["links"].values():
                for ref in link["refs"]:
                    chosen[ref["key"]] = self.items[ref["key"]]
        return sources.check_files(service, self.db, self.project, chosen.values())

    def view(self):
        return dict(
            date=self.period,
            today=self.today,
            version=self.current["version"],
            digest=self.digest(),
            labels=plan.STAGES,
            periods=store.plans(self.db, self.project),
            rows=list(self.data.values()),
            versions=store.history(self.db, self.project, self.period),
            **self.totals(),
        )


def inventory(db, project, selected=None):
    for period in store.plans(db, project):
        day = period["period"]
        if selected and "scope:" + day not in selected:
            continue
        current = store.head(db, project, day)
        board = Board(db, project, current)
        s = board.totals()["summary"]
        ready = s.get("已核验", 0)
        updated = max(current["created"], max((r["updated"] for r in board.data.values()), default=0))
        yield sources._entry(
            "scope",
            day,
            day,
            day + " · 报表范围核验",
            f"V{current['version']}",
            f"{ready}/{s['total']} 张已核验 · {s['done']}/{s['tasks']} 个环节齐备",
            updated,
            raw=board.digest(),
            blocks=[] if ready == s["total"] else ["有报表未核验或证据变化，请打开范围清单"],
            sample=project == "huadong",
        )


def verify_item(service, db, project, item):
    board = Board(db, project, store.head(db, project, item["id"]))
    if not board.rows or sources.signature(board.digest()) != item["digest"]:
        raise ValueError("交付范围或报表证据发生变化，请核实清单版本")
    # Partial internal handovers disclose missing coverage. Client handovers reject it in _prepare.
    board.verify(service, [k for k, d in board.data.items() if d["state"] == "已核验"])

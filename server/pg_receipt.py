"""Strict external PG result format. File equality and operator attestations are separate facts."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re

from . import etl_design, etl_runtime
from .workbench import checked

PAYLOAD = set(
    "format state findings pgVersion sourceMode date version workbook projectKey scene program metaTag completed sources projected excluded postgresIssues referenceIssues verified hashes".split()
)
FINDINGS = {"checkItems", "engineDifferences", "relatedKeys", "sourcePositions"}
SHA = re.compile("[0-9a-f]{64}")
LIMIT = 1_000_000


def identity(project):
    return hashlib.sha256(("pg-project/" + project).encode()).hexdigest()


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("回执含重复项")
    return obj


def digest(receipt):
    encoded = json.dumps(receipt, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def exact(value, names):
    if not isinstance(value, dict) or set(value) != names:
        raise ValueError("回执结构与工程版本不符，请使用原始 receipt.json")


def number(value, minimum=0, maximum=LIMIT):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("回执统计数量不合法")


def sha(value):
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise ValueError("回执中的 SHA-256 无效")


def parse(project, text):
    raw = checked(text, 65536)
    try:
        receipt = json.loads(raw.removeprefix("\ufeff"), object_pairs_hook=unique)
    except (json.JSONDecodeError, RecursionError, OverflowError):
        raise ValueError("请打开原工程输出的 receipt.json") from None
    composed = isinstance(receipt, dict) and receipt.get("format") == "regpilot.pg.receipt.v2"
    exact(receipt, PAYLOAD | {"coverage"} if composed else PAYLOAD)
    if (not composed and receipt["format"] != "regpilot.pg.receipt.v1") or receipt["projectKey"] != identity(
        project
    ):
        raise ValueError("回执格式或项目标识不符")
    if receipt["state"] not in ("matched", "blocked") or receipt["sourceMode"] not in ("files", "views"):
        raise ValueError("回执状态或取数方式无效")
    if not re.fullmatch("[0-9]{6}", checked(receipt["pgVersion"], 6)) or int(receipt["pgVersion"]) < 160000:
        raise ValueError("数据库版本不符")
    if etl_design.date_text(receipt["date"]) != receipt["date"]:
        raise ValueError("报告日格式不规范")
    if not checked(receipt["scene"], 200) or receipt["scene"].strip() != receipt["scene"]:
        raise ValueError("请核实取数场景")
    try:
        if not dt.datetime.fromisoformat(checked(receipt["completed"], 48)).tzinfo:
            raise ValueError
    except ValueError:
        raise ValueError("回执完成时间须包含时区") from None
    for name in ("workbook", "program"):
        sha(receipt[name])
    if receipt["metaTag"] != "":
        sha(receipt["metaTag"])
    number(receipt["version"], 1, 2**31 - 1)
    sources = receipt["sources"]
    if not isinstance(sources, list) or not 1 <= len(sources) <= 33:
        raise ValueError("来源清单无效")
    for item in sources:
        exact(item, {"file", "sha", "rows"})
        sha(item["sha"])
        number(item["rows"], 1)
        checked(item["file"], 96)
    for name in ("verified", "projected", "excluded", "postgresIssues", "referenceIssues"):
        number(receipt[name])
    f = receipt["findings"]
    exact(f, FINDINGS)
    for n in f.values():
        number(n, maximum=2 * LIMIT)
    if any(v > f["checkItems"] for v in f.values()):
        raise ValueError("回执核查数量不一致")
    passed = receipt["state"] == "matched"
    hashes = receipt["hashes"]
    files = {"output.csv"} if passed else {"triage.csv", "issues.csv"}
    if composed:
        coverage = receipt["coverage"]
        if not isinstance(coverage, list) or len(coverage) != (len(sources) if passed else 0):
            raise ValueError("组合场景来源覆盖数量不符")
        if passed:
            files.add("contributions.zip")
            for i, c in enumerate(coverage):
                exact(c, {"selected", "groups", "outside", "matched"})
                for value in c.values():
                    number(value)
                n = c["selected"]
                if not (
                    0 <= c["groups"] <= n <= sources[i]["rows"]
                    and c["outside"] <= n
                    and c["matched"] <= receipt["projected"]
                ):
                    raise ValueError("筛入、选外、汇总或命中主表行数不符")
                if not i and (
                    n != receipt["projected"] or c["groups"] != n or c["matched"] != n or c["outside"]
                ):
                    raise ValueError("主表覆盖核对失败")
                if bool(n) != bool(c["groups"]) or bool(n - c["outside"]) != bool(c["matched"]):
                    raise ValueError("来源覆盖与主表匹配关系不符")
    exact(hashes, files)
    for value in hashes.values():
        sha(value)
    total = receipt["postgresIssues"] + receipt["referenceIssues"]
    if passed:
        if (
            total
            or sum(f.values())
            or receipt["projected"] <= 0
            or receipt["verified"] != receipt["projected"]
        ):
            raise ValueError("通过回执与异常、投影或复算数不符")
    elif not total or receipt["verified"] or not 1 <= f["checkItems"] <= total:
        raise ValueError("拦截回执与异常记录不符")
    read = receipt["projected"] + receipt["excluded"]
    if read != sources[0]["rows"] and (passed or read):
        raise ValueError("主表来源行数、投影数及排除数不一致")
    return receipt


def verify_coverage(receipt, design):
    if bool(design.composition) != ("coverage" in receipt):
        raise ValueError("请使用对应场景的原始工程回执")
    for v, s in zip(receipt.get("coverage", []), design.sources):
        n, g, x, m = (v[k] for k in ("selected", "groups", "outside", "matched"))
        if x and s["extra"] == "拒绝" or m != receipt["projected"] and s["missing"] == "拒绝":
            raise ValueError("来源覆盖与缺行或选外策略不符")
        if s["role"] == "明细":
            if not 0 <= g - m <= x <= n - m or bool(x) != bool(g - m):
                raise ValueError("明细汇总与命中组数不符")
        elif g != n or n - x > m:
            raise ValueError("属性表关联与选外记录数不符")


def checks_digest(records):
    key = hashlib.sha256()
    for item in records:
        key.update(etl_runtime.dump(list(item)).encode() + b"\n")
    return key.hexdigest()

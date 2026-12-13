"""Synthetic acceptance bench with roles and identifiers disjoint from the short diagnostic file."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from argparse import ArgumentParser
from random import Random
from time import perf_counter
from server import meetings, meeting_notes, meeting_review, runtime


def scenario(n=320, seed=69024):
    rng = Random(seed)
    rng2 = Random(seed + 1)
    questions = [
        "实施方：{f} 如何填写？",
        "调研组：{f} 来源？",
        "Q{i}：{f} 怎么加工？",
        "{f} 的取值是什么？",
        "问：{f}从哪里取？",
    ]
    roles = ["数据负责人：", "业务人员：", "A{i}：", "回答：", "IT："]
    rules = [
        ("去空格", "去除两端空格"),
        ("直取", "保持原值"),
        ("转大写", "转成大写"),
        ("转小写", "统一小写"),
        ("分转元", "除以 100"),
    ]
    flags = [
        "，暂时如此",
        "，特定情况例外",
        "，如遇手工调整需逐笔核对",
        "，或其他系统取值",
        "，部分网点不报",
        "，能否这样还待确认",
        "，只在上半年使用",
        "，否则沿用原值",
        "。另按币种办理。",
        "，尚未确定",
        "，考核时要做人工调整",
        "，需排除结清记录",
    ]
    originals = []
    fields = []
    columns = []
    expected = []
    inputs = []
    for j in range(n):
        value = f"值{j:04}"
        k = f"R_{j:04}"
        src = f"C_{j:04}"
        form, phrase = rng.choice(rules)
        kind = "DECIMAL(15,2)" if form == "分转元" else "VARCHAR(32)"
        col = dict(field=src, name=value, type=kind, nullable="N", key="N", domain="")
        columns.append(col)
        f = dict(
            field=k,
            name=value,
            type=kind,
            key="N",
            domain="",
            required="Y",
            prior=[""] * 11,
            rule="",
            aux=False,
            id=k,
        )
        fields.append(f)
        idx = rng.randrange(len(roles))
        shape = rng2.randrange(4)
        answer = f"{roles[idx]}{'L_STAGE.' if rng2.randrange(2) else ''}{src}，{phrase}".format(i=j)
        if shape == 2:
            answer += rng.choice(flags)
        if shape == 3:
            answer += f"，也会用 C_{(j + 1) % n:04}"
        prompt = questions[idx].format(i=j, f=rng.choice([value, k]))
        inputs.append((prompt, answer, j))
        expected.append((src, form) if shape < 2 else None)
    rng.shuffle(inputs)
    original = [None] * n
    for q, a, i in inputs:
        original[i] = [len(originals) + 1, len(originals) + 2]
        originals.extend([q, a])
    start = perf_counter()
    predictions, unused = meeting_notes.read_fields(originals, fields, columns, "L_STAGE")
    analysis = dict(
        predicate="",
        topics={},
        target=dict(predicate=""),
        columns=columns,
        fields=[f | dict(suggestion=s) for s, f in zip(predictions, fields, strict=True)],
    )
    plan = meetings.opening(analysis)
    elapsed = perf_counter() - start
    successes = 0
    errors = []
    for i, (pick, e) in enumerate(zip(plan["picks"], expected, strict=True)):
        actual = (pick["field"], pick["rule"]) if pick["action"] == "采用" else None
        if actual != e or actual and pick["refs"] != original[i]:
            errors.append((i, actual, originals[original[i][1] - 1]))
        elif actual:
            successes += 1
    held = sum(e is None for e in expected)
    print(
        f"{n} 字段 · {len(originals)} 段 · 待核草稿 {successes}/{n - held} · 应追问 {held} · 错误采用 {sum(bool(x[1]) for x in errors)} · 未匹配 {len(unused)} · {elapsed:.3f}s"
    )
    if errors:
        print("偏离", len(errors), errors[:5])
    return errors


def local():
    proc = runtime.start()
    try:
        options = [
            ["人工补录", "来源"],
            ["人工调整", "需确认"],
            ["口径冲突", "单位待核"],
            ["字典提示", "多列同名"],
        ]
        entries = [
            dict(id=str(i), topics=x, group="待追问", flags=[], pairs=[], refs=[1, 2])
            for i, x in enumerate(options)
        ]
        result = meeting_review.rank(dict(entries=entries), dict(fields=[e["id"] for e in entries]))
        print(result["model"], [v["topic"] for v in result["picks"].values()])
        assert len(result["picks"]) == len(entries)
        for i, row in result["picks"].items():
            assert row["topic"] in options[int(i)]
    finally:
        if proc:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--model", action="store_true")
    args = parser.parse_args()
    if args.model:
        local()
    errors = [r for n in (48, 240, 512) for r in scenario(n, 51418 + n)]
    raise SystemExit(int(bool(errors)))

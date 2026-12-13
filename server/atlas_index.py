"""Small vector-free inverted index per original. Index units are page numbers, never substitutes for citations."""

from __future__ import annotations

from collections import Counter, defaultdict
from math import log1p
import re
import struct
import unicodedata

LETTER = re.compile(r"[a-z][a-z0-9_.$#-]*|[0-9]+(?:[.-][a-z0-9]+)*|[\u3400-\u9fff]+")
IGNORED = set(
    "哪个 什么 怎么 如何 是否 为何 哪些 需要 应该 可以 具体 的是 相关 多少 以及 哪里 根据 请问 请帮 查询 说明 我想 还是 如何 这个 分别 的值 数据 表的".split()
)
POST = struct.Struct("<HB")


def norm(v):
    return unicodedata.normalize("NFKC", v).casefold()


def terms(text):
    for token in LETTER.findall(norm(text)):
        if token[0] >= "\u3400":
            for i in range(len(token) - 1):
                pair = token[i : i + 2]
                if pair not in IGNORED:
                    yield pair
            continue
        if len(token) <= 96:
            yield token
        for part in re.split(r"[_.$#-]", token):
            if len(part) >= 2 and len(part) <= 48 and part != token:
                yield part


def build(db, key, pages):
    postings = defaultdict(bytearray)
    for row in pages:
        counts = Counter(terms(row["text"]))
        for t in set(terms(row["title"])):
            counts[t] += 4
        if len(counts) > 35000:
            raise ValueError("单页词项过多，请将长文本按章节分段")
        for token, v in counts.items():
            postings[token].extend(POST.pack(row["n"], min(v, 255)))
        if len(postings) > 350000:
            raise ValueError("单份索引超过 35 万词项，请按系统或分册上传")
    db.executemany(
        "INSERT INTO atlas_postings VALUES(?,?,?)", ((key, t, refs) for t, refs in postings.items())
    )


def find(db, docs, keywords, bonus=None):
    scores = defaultdict(float)
    frequencies = Counter()
    data = []
    total = sum(d["summary"]["units"] for d in docs)
    if not keywords:
        return {}
    for doc in docs:
        key = doc["id"]
        rows = db.execute(
            "SELECT term,pages FROM atlas_postings WHERE doc=? AND term IN ("
            + ",".join("?" for _ in keywords)
            + ")",
            [key, *keywords],
        )
        for token, block in rows:
            data.append((key, token, block))
            frequencies[token] += len(block) // POST.size
    for key, token, block in data:
        weight = log1p((total + 1) / (frequencies[token] + 1)) * (
            1.7 if token.isascii() and len(token) >= 4 else 1
        )
        boost = bonus.get(key, 1.0) if bonus else 1.0
        for n, nf in POST.iter_unpack(block):
            scores[key, n] += weight * (nf * 2.2 / (nf + 1.2)) * boost
    return scores

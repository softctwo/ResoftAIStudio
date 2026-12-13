"""Candidate mapping rows for a changed clause. Never automatically a proof link."""

import re
from collections import defaultdict
from .intake import digest, encode

WORD = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]*")
UNIT = re.compile(r"[(（](?:人民币)?(?:百?万?元|角|分|%|％|万|笔|人|天|日|张|户)[）)]$")
IGNORE = {
    "字段",
    "名称",
    "编号",
    "数据",
    "包括",
    "时间",
    "日期",
    "类型",
    "单位",
    "是否",
    "代码",
    "内容",
    "说明",
}


class Index:
    def __init__(self, proof):
        self.phrases = {}
        self.refs = defaultdict(list)
        self.proof = proof
        for key, row in proof.mappings.items():
            for name, rank, label in (
                ("field", 6, "目标字段名"),
                ("label", 5, "目标中文名"),
                ("column", 4, "源字段名"),
                ("sourceName", 3, "源字段含义"),
            ):
                text = UNIT.sub("", row[name].strip().casefold())
                if not 2 <= len(text) <= 80 or text in IGNORE:
                    continue
                if text.isascii() and not WORD.fullmatch(text):
                    continue
                if not text.isascii():
                    node = self.phrases
                    for char in text:
                        node = node.setdefault(char, {})
                    node[""] = text
                elif len(text) < 3:
                    continue
                self.refs[text].append((key, rank, label))

    def words(self, text):
        terms = {m.group() for m in WORD.finditer(text)}
        for pos, c in enumerate(text):
            if c not in self.phrases:
                continue
            node = self.phrases[c]
            for char in text[pos + 1 : pos + 80]:
                node = node.get(char)
                if not node:
                    break
                if "" in node:
                    terms.add(node[""])
        return terms

    def hints(self, clauses):
        taken = {(f["scene"], f["target"]) for r in clauses for f in r["fields"]}
        counts = defaultdict(set)
        for index, clause in enumerate(clauses):
            for word in self.words(clause["text"].casefold()):
                for key, rank, label in self.refs.get(word, ()):
                    counts[key].add((rank, word, label, index))
        result = []
        for key, matches in counts.items():
            field = self.proof.mappings[key]
            if (field["scene"], field["target"]) in taken:
                continue
            rank, term, why, _ = max(matches)
            row = {n: field[n] for n in ("scene", "row", "target", "source", "label", "rule", "version")}
            row.update(why=why, term=term)
            result.append((-(rank + min(len(matches), 5)), field["row"], row))
        result.sort(key=lambda x: x[:2])
        # Digest only relevant definitions, so unrelated version numbers do not age reviews.
        fingerprint = digest(
            encode(
                sorted((r["scene"], r["target"], r["source"], r["label"], r["rule"]) for _, _, r in result)
            )
        )
        return len(result), [row for _, _, row in result[:8]], fingerprint

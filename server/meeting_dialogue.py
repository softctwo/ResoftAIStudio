"""Bind a single, explicit interview question to its answer without rewriting either quotation.

An adjacent response is evidence of a field only if the question identifies a unique target.
All spans are one-based paragraph indices of the archived text. No model can confirm a span.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

ASK = re.compile(
    r"^(?:(问(?:题)?|提问|Q|访谈人?|调研(?:人|组)?|实施(?:方|组|顾问)?|需求(?:方|组)?|业务分析师)\s*(\d{0,4})\s*[:：]\s*)?(.+)$",
    re.I,
)
ANSWER = re.compile(
    r"^(答(?:案|复)?|回答|A|业务(?:确认|人员|方|组|岗|部|负责人)?|科技(?:方|组|岗|部)?|报送(?:组|岗|部门)?|数据(?:组|岗|部|负责人)?|IT)\s*(\d{0,4})\s*[:：]\s*(.+)$",
    re.I,
)
ASKS = re.compile(
    r"如何|什么|怎么|怎样|取哪|哪里|哪儿|哪个|哪张|哪一|何处|哪列|对应|来源|取数|取值|口径|加工|填报|字段|单位|填法|处理方式"
)
CAVEAT = re.compile(
    r"例外|(?:不|才)报|不纳入|剔除|不足|超出|舍去|舍入|取整|保留\d+位|只[有取报在限]|仅[当报在限适]|改正|负值|绝对值|特殊|另(?:行|算|处理)|若|如果|否则|除非|视情况|或(?:者|是|用|取|\s|另|[A-Z_])|满足条件|视为|下月|下期|先按|待回|没确定|不清楚|暂时|先照旧|未定稿|未经核实|未核实|未经确认|未签认|暂沿用|暂用|再确认|另确认|后续.*(?:核实|再定|再议)|优先使用|改用|先用|(?:新增|变更|不含|仅限|跳过|不传)"
)
VERIFY = re.compile(r"业务确认|最终确认|确认无误|最终核实|已核实|定稿|签认|^补访答复")
TOKENS = re.compile(r"[a-z_#$][a-z0-9_#$]*(?:\.[a-z_#$][a-z0-9_#$]*)*", re.I)
UNIT_TAIL = re.compile(r"(?:/|÷|除以)\s*100(?:[.,，．]\s*\d|\s*[%％‰xX×*/÷+^]|\d|[eE][-+]?\d|[a-z_A-Z])")
CONTINUATION = re.compile(
    r"^(?:补充|另外|但(?:是)?|注意|不过|若|如果|否则|仅|不含|特殊|外币|本币|跨期|遇到|如遇|对(?:于)?其|该(?:项|字段|笔)|空值|零值|负数|正数)"
)


def risky(text):
    return bool(CAVEAT.search(text) or UNIT_TAIL.search(text) or re.search(r"或(?!有负债|有资产)", text))


def token(s):
    return unicodedata.normalize("NFKC", s).casefold()


def resolver(fields, recognize):
    """A physical target code may disambiguate repeated, identical business labels."""
    names = [token(f["name"]) for f in fields]
    codes = {token(f["field"]): n for n, f in enumerate(fields) if f["field"]}

    def match(text):
        found = recognize(text)
        if len(found) <= 1:
            return found
        explicit = {codes[word] for word in TOKENS.findall(token(text)) if word in codes}
        if len(explicit) == 1 and len({names[i] for i in found}) == 1 and explicit <= found:
            return explicit
        return found

    return match


@dataclass(frozen=True)
class Link:
    target: int
    prompt: int
    reply: int
    answer: str
    confirmed: bool
    hold: bool


def bind(lines, match, cols, detail):
    """Link only same-paragraph Q&A or consecutive paragraphs with a role-labelled answer."""
    result = {}
    sources = {token(c["field"]) for c in cols}
    sources.update(token(c.get("physical", "")) for c in cols)
    pos = 0
    while pos < len(lines):
        n = pos
        pos += 1
        line = lines[n]
        if not line or line.startswith("〔答复记录〕"):
            continue
        text, separator, rest = (
            re.split(r"([？?])", line, maxsplit=1) if re.search("[？?]", line) else (line, "", "")
        )
        question = ASK.fullmatch(text.strip())
        if not question:
            continue
        role, sequence, body = question.groups()
        if not role and not separator:
            continue
        body = body.strip()
        if not ASKS.search(body) or re.search("[;；。]", body.rstrip("。")):
            continue
        targets = match(body)
        if len(targets) != 1:
            continue
        chosen = next(iter(targets))
        inline = bool(rest.strip())
        if not inline and pos >= len(lines):
            continue
        end = n if inline else pos
        answer = ANSWER.fullmatch((rest if inline else lines[end]).strip())
        if not answer or (sequence or "") != answer[2]:
            continue
        actual = answer[3].strip().rstrip("。")
        if (
            not actual
            or end + 1 < len(lines)
            and ANSWER.fullmatch(lines[end + 1])
            and not match(lines[end + 1])
        ):
            continue
        clean = TOKENS.sub(lambda m: " " if token(m[0]) in sources else m[0], actual)
        named = match(clean)
        if named and named != {chosen}:
            continue
        # A question's tentative source or negative condition must never become an answer.
        hold = bool(
            detail(body) or risky(body) or re.search(r"要不要|能否|可否|补录|调整|对吗|可不可以|是否", body)
        )
        hold |= any(token(x) in sources for x in TOKENS.findall(body) if not match(x))
        hold |= bool(re.search(r"[。；;]", actual) or risky(actual))
        # Unsupported conditions and expressions must not turn a single recognized column into a direct mapping.
        hold |= bool(
            re.search(
                r"\b(?:CASE|THEN|IF|COALESCE|NVL|SUM|AVG|ROUND)\b|[+*|]|\s-\s|[<>]|不取|减|乘|拼接|/\s*0|按.*分别|分情况",
                actual,
                re.I,
            )
        )
        if (
            not separator
            and role not in ("问", "问题", "提问", "Q", "q")
            and not re.search("如何|什么|怎么|怎样|哪", body)
        ):
            hold = True
        if end + 1 < len(lines) and CONTINUATION.match(lines[end + 1]) and not match(lines[end + 1]):
            hold = True
        result[n + 1] = Link(
            chosen, n + 1, end + 1, actual, bool(VERIFY.search(answer[1] + ":" + actual)), hold
        )
        if not inline:
            pos += 1
    return result


def require_quote(s, refs):
    """Selecting only the answer must not orphan the question or lose what was being asked."""
    included = set(refs)
    paired = [q for q in s["quotes"] if q.get("prompt")]
    for q in paired:
        nums = {q["line"], q["prompt"]}
        if nums & included and not nums <= included:
            raise ValueError("问答取数须同时引用问题和答复原话，请核对引用段号")
    if paired and not any(q["line"] in included for q in s["quotes"]):
        raise ValueError("请引用该字段的取数答复")

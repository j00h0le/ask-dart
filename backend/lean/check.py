"""The lean agent's number check (task L.4), in code, after the model writes its answer: every [id] in it
was returned by a tool this turn, and every number with a unit is in a source its sentence cites, or in
a calculation result (any `calc` source). Display rounding is allowed: an amount matches a source value
as `backend.agent.verify.matches` reads it (rounded or truncated to its last shown digit, within 0.5 %
for amounts and 0.05 %p for percentages). The agent gives a failing answer one repair turn
(`repair_note`, which names the results that show each uncited number); sentences still failing are cut
and the answer says so (`cut`).

What counts as a number: an amount with a unit (원 and its scales, %, %p, 원/주, 주, 명, English won
amounts), read by 6a's `verify` readers. A number the question itself states may be repeated in a
sentence where another number is in a source it cites, so a wrong premise can be corrected (task L.17;
not in reports).

Known limits: how such a sentence uses the question's number isn't checked; a sentence with no id and no
such number passes, so an uncited fact in prose is not caught (a report requires ids itself,
`backend.lean.report`); a number without a unit (a year, a count of items) is not checked; a table number
under a "(단위 : 백만원)" line matches at that unit or as is, and a bare source number may match any kind
of amount, so the check is lenient there; it reads magnitudes, so a sign or the word 증가/감소 is not
checked; sentences are split at . ! ? before a space or line end.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import islice

from backend.agent.verify import Amount, _claim_amounts, matches
from backend.lean.tools import Registry

_BRACKET = re.compile(r"\[([^\[\]\n]{1,200})\](?!\()")  # not a markdown link's text
_SPLIT_IDS = re.compile(r"\s*[,;]\s*")
_SENTENCE_END = re.compile(r"(?<=[.!?。])\s+")
_ONLY_IDS = re.compile(r"^(?:\[[^\[\]\n]+\]\s*)+[.。]?$")
_ID = r"[^\[\]\s,;]*[#:][^\[\]\s,;]*"  # as the tools write them: a # or :, no spaces ("[참고]" is a word)
_LEADING_IDS = re.compile(rf"(?:\[{_ID}(?:\s*[,;]\s*{_ID})*\](?!\()\s*)+")
_HANGUL = re.compile(r"[가-힣]")
CUT_NOTE = {
    "en": "({n} sentence(s) removed: a number or id in them could not be traced to a tool result.)",
    "ko": "(출처에서 확인되지 않는 숫자나 id가 있는 문장 {n}개를 뺐습니다.)",
}
_CUT_NOTE = re.compile(
    r"\s*(?:" + "|".join(re.escape(t).replace(r"\{n\}", r"\d+") for t in CUT_NOTE.values()) + r")\s*\Z"
)
_BARE = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\d,])")
_UNIT_LINE = re.compile(r"단위\s*[:：]?\s*(조원|십억원|억원|백만원|천원|원)")
_UNIT_SCALE = {"조원": 10**12, "십억원": 10**9, "억원": 10**8, "백만원": 10**6, "천원": 10**3, "원": 1}
_KIN = {
    "money": "won",
    "per_share": "won",
    "percent": "pct",
    "pp": "pct",
    "shares": "shares",
    "people": "people",
}

SHOWN_IN = 3  # results named for one number in the repair note

# a source value: its magnitude, and its kind ("won", "pct", ...) or None for a bare number
Value = tuple[Decimal, str | None]


@dataclass(frozen=True)
class Problem:
    """One sentence that failed: the ids no tool returned, the numbers no cited source shows, and for
    each of those numbers the results that do show it (a hint for the repair turn, never a pass)."""

    sentence: str
    unknown_ids: tuple[str, ...] = ()
    unsupported: tuple[str, ...] = ()
    shown_in: tuple[tuple[str, ...], ...] = ()  # beside `unsupported`, at most SHOWN_IN ids each


def sentences(line: str) -> list[str]:
    """One line's sentences; a run of [ids] after a sentence's end belongs to that sentence, also when
    another sentence follows it ("…입니다. [id] 다음 문장…")."""
    out: list[str] = []
    for part in _SENTENCE_END.split(line.strip()):
        if out and _ONLY_IDS.match(part):
            out[-1] = f"{out[-1]} {part}"
            continue
        if out and (lead := _LEADING_IDS.match(part)):
            out[-1] = f"{out[-1]} {lead.group().rstrip()}"
            part = part[lead.end() :]
        if part:
            out.append(part)
    return out


def cited_ids(text: str, registry: Registry) -> list[str]:
    """The ids `text` cites, in order, once each: bracketed tokens the registry holds or that look like
    ids (no spaces, a # or :); "[참고]" is a word, not an id."""
    out: list[str] = []
    for m in _BRACKET.finditer(text):
        for token in _SPLIT_IDS.split(m.group(1).strip()):
            looks = token and not re.search(r"\s", token) and ("#" in token or ":" in token)
            if (registry.get(token) or looks) and token not in out:
                out.append(token)
    return out


def _values(text: str) -> list[Value]:
    """Every value a source's text shows: its amounts with units, and its bare numbers as is and at
    each unit its "(단위 : …)" lines name."""
    out: list[Value] = [(a.value, _KIN[a.dim]) for a in _claim_amounts(text, True, people=True)]
    scales = {1, *(_UNIT_SCALE[u] for u in _UNIT_LINE.findall(text))}
    for m in _BARE.finditer(text):
        number = Decimal(m.group().replace(",", ""))  # the pattern takes digits only
        out += [(number * s, None) for s in scales]
    return out


def _supported(amount: Amount, values: list[Value]) -> bool:
    kin = _KIN[amount.dim]
    return any((k is None or k == kin) and matches(amount, v) for v, k in values)


def check(
    answer: str, registry: Registry, *, english: bool | None = None, question: str = ""
) -> list[Problem]:
    """The answer's failing sentences, in order; [] when every id and number traces to a source.
    `english`: the answer's language where the caller knows it (an English answer may quote a Korean
    term); by default any Hangul makes it Korean. `question`: its own numbers may be repeated (a correction:
    "5,589억원, not the 2조원 you asked about") in a sentence that cites a source for another number."""
    if english is None:
        english = not _HANGUL.search(answer)
    claims = [
        (sentence, cited_ids(sentence, registry))
        for line in answer.splitlines()
        for sentence in sentences(line)
    ]
    return [p for p in check_claims(claims, registry, english=english, question=question) if p]


def check_claims(
    claims: Sequence[tuple[str, Sequence[str]]], registry: Registry, *, english: bool, question: str = ""
) -> list[Problem | None]:
    """Each (sentence, the ids it cites) checked on its own: its problem, or None when it passes."""
    calcs = [
        v for sid in registry.ids() if (s := registry.get(sid)) and s.kind == "calc" for v in _values(s.text)
    ]
    cache: dict[str, list[Value]] = {}

    def values_of(i: str) -> list[Value]:
        if i not in cache:
            cache[i] = _values(s.text) if (s := registry.get(i)) else []
        return cache[i]

    cited = [i for _, ids in claims for i in ids if registry.get(i)]
    by_use = list(dict.fromkeys([*cited, *registry.ids()]))  # the answer's own sources first
    asked = {(a.value, a.dim) for a in _claim_amounts(question, True, people=True)}
    problems: list[Problem | None] = []
    for sentence, ids in claims:
        unknown = tuple(i for i in ids if registry.get(i) is None)
        values = [v for i in ids for v in values_of(i)]
        prose = _BRACKET.sub(" ", sentence)  # the ids' own digits are not amounts
        amounts = _claim_amounts(prose, english, people=True)
        missing = [a for a in amounts if not _supported(a, [*calcs, *values])]
        if any(_supported(a, values) for a in amounts):  # a cited figure holds: the question's may stand by
            missing = [a for a in missing if (a.value, a.dim) not in asked]
        if not unknown and not missing:
            problems.append(None)
            continue
        shown_in = tuple(
            tuple(islice((i for i in by_use if _supported(a, values_of(i))), SHOWN_IN)) for a in missing
        )
        problems.append(Problem(sentence, unknown, tuple(a.text for a in missing), shown_in))
    return problems


def repair_note(problems: list[Problem]) -> str:
    """The repair turn's message: what failed in which sentence, and what to do."""
    lines = [
        "The number check failed on these sentences of your answer:",
        *(problem_line(p) for p in problems),
        "Write the whole answer again, changing only these sentences: copy every other sentence as it is, "
        "its [id] included. Each number needs the id of the tool result line that shows it, in its own "
        "sentence before the period, the opening sentence too: an [id] in the next sentence or at the end "
        "of the paragraph does not count (numbers from two lines: cite both ids). Where results are named "
        "above, cite the one your number came from. Use only ids the tools returned, and take every "
        "computed number from calculate_metric. "
        "The tool results above are still citable: call a tool only for a number none of them shows. "
        "A sentence that still fails will be cut from the answer.",
    ]
    return "\n".join(lines)


def problem_line(p: Problem) -> str:
    """What failed in one sentence, for a repair note."""
    parts = []
    if p.unknown_ids:
        parts.append(f"ids no tool returned: {', '.join(p.unknown_ids)}")
    if p.unsupported:
        numbers = (
            f"{n} ({'shown in ' + ' '.join(f'[{i}]' for i in ids) if ids else 'in no tool result'})"
            for n, ids in zip(p.unsupported, p.shown_in, strict=True)
        )
        parts.append(f"numbers not in a source this sentence cites or a calculation: {', '.join(numbers)}")
    return f'- "{p.sentence}": {"; ".join(parts)}'


def cut(answer: str, problems: list[Problem], *, english: bool | None = None) -> str:
    """The answer without its failing sentences, and a closing line saying how many were cut, in the
    answer's language (`english` as in `check`)."""
    if not problems:
        return answer
    if english is None:
        english = not _HANGUL.search(answer)
    bad = {p.sentence for p in problems}
    kept_lines: list[str] = []
    for line in answer.splitlines():
        parts = sentences(line)
        kept = [s for s in parts if s not in bad]
        if parts and not kept:
            continue
        kept_lines.append(" ".join(kept) if len(kept) < len(parts) else line)
    n = len(problems)
    note = CUT_NOTE["en" if english else "ko"].format(n=n)
    body = "\n".join(kept_lines).strip()
    return f"{body}\n\n{note}" if body else note


def without_cut_note(answer: str) -> str:
    """The answer without `cut`'s closing line: only what the model wrote."""
    return _CUT_NOTE.sub("", answer)

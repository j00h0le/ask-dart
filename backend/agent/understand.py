"""Understand node (task 6a.3, SPEC §10.3 step 1): one model call fills the query form, code decides.

    from backend.agent.understand import Turn, understand
    u = understand(question, turns, coverage=Coverage.from_snapshot(...), providers=..., budgets=[...])
    u.decision            # "proceed" | "ask_back" | "refuse", with u.reason (a code) and u.detail (text)
    u.companies           # covered corpus companies (corp codes), u.not_covered: names outside the corpus
    u.periods             # PeriodResolution: labels, missing labels, an event date range, notes
    u.basis, u.queries    # 연결 / 별도 / None; 1-3 report-term search queries
    u.options             # for an ask-back: the companies to choose between

The model writes; code decides (ADR 0035). The form holds names and period words as written; the
resolvers turn them into corp codes and period labels, so a nickname or 작년 resolves the same way
every run. The model never sees the as-of date and never picks a company of a group.

What the resolvers read: a question with no history is resolved from its own words, so the model's
rewrite can't move a period or drop a company; a follow-up is resolved from the model's standalone
rewrite (its words are spread over the turns), plus any company the follow-up itself names. Company
names the model lists are resolved too, which is how a name outside the corpus (TSMC, 진에어) is found:
the alias scan only knows corpus names. Every name must be written by the visitor (the question, or
for a follow-up the history): a name the model lists or a rewrite brings in otherwise is dropped. Questions
are cut to 2,000 characters before the resolvers read them.

Decision, first rule that applies:
0. a follow-up whose rewrite came back empty → ask back (never guess from the bare follow-up)
1. intent out of scope (forecasts, advice) → refuse
2. a group name (LG, SK, 현대) → ask back with the group's corpus companies
3. no covered company: a name outside the corpus → refuse; no name at all → ask back
4. period words no rule reads → ask back
5. no covered period and no event date range → refuse
6. otherwise proceed; uncovered companies and missing periods are carried in `detail` for the answer
   to state (a partial answer later)

Untrusted text: the question and the history go into the changing part of the prompt as tagged data
(`as_data`); the reply is schema-checked by `call`, and every field is used only as resolver input,
search text or a message, never as an instruction or a filter value we didn't produce.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from backend.agent.resolve import (
    Company,
    CompanyMatch,
    Coverage,
    PeriodResolution,
    english_name,
    find_companies,
    missing_as_asked,
    resolve_company,
    resolve_periods,
)
from backend.ingest.corpus import COMPANIES
from backend.llm.call import Budget, CallResult, Provider, StrictOutput, call
from backend.llm.prompts import as_data, load_prompt
from backend.llm.settings import ROLES
from backend.search.rerank import text_language

PROMPT = Path(__file__).parent / "prompts" / "understand.md"
MAX_QUERIES = 3
MAX_QUERY_CHARS = 200
MAX_NAME_CHARS = 100  # a company name longer than this is not a name; dropped before resolving
MAX_QUESTION_CHARS = 2000  # the model and the resolvers read at most this much of a question or turn
MAX_TURNS = 6  # earlier turns sent to the model and read for written names: the latest ones
MAX_REASON_CHARS = 300  # the model's out-of-scope reason, shown to the visitor

Decision = Literal["proceed", "ask_back", "refuse"]


class QueryForm(StrictOutput):
    """What the understand model fills (field meanings: `prompts/understand.md`)."""

    standalone_question: str
    companies: list[str]  # as written
    period_words: list[str]  # as written; kept for the trace, the resolver reads the question itself
    basis: Literal["연결", "별도"] | None  # only when written; the default is applied in code
    metric: str | None
    measure: Literal["flow", "balance", "cash_or_equity", "text"]
    intent: Literal["lookup", "comparison", "trend", "out_of_scope"]
    out_of_scope_reason: str | None
    event: bool
    language: Literal["ko", "en"]
    section: str | None
    queries: list[str]


@dataclass(frozen=True)
class Turn:
    role: Literal["user", "assistant"]
    text: str


@dataclass(frozen=True)
class Understanding:
    form: QueryForm | None  # None when no call was made (an empty question)
    question: str  # the text the resolvers read
    companies: tuple[Company, ...]  # covered, in order
    not_covered: tuple[str, ...]  # names as written
    ambiguous: tuple[CompanyMatch, ...]
    periods: PeriodResolution
    basis: str | None
    queries: tuple[str, ...]
    decision: Decision
    reason: str  # a code: "" when proceeding, else e.g. "ambiguous_company", "not_covered"
    detail: str  # for the visitor and the answer: why, or what is missing
    options: tuple[str, ...] = ()  # ask-back choices
    call: CallResult[QueryForm] | None = None


# letters and digits whose Korean reading ends in a consonant (받침), so take 은:
# 엘, 엠, 엔, 알; 영, 일, 삼, 육, 칠, 팔
_CLOSED = set("LMNR013678")


def topic_particle(name: str) -> str:
    """은 or 는 after `name`, as it is read: a Hangul syllable by its final consonant, a capital letter or
    digit by its Korean reading (LG → 엘지 → 는, 3M → 쓰리엠 → 은). An English word can't be told
    from its spelling, so it gets both, 은(는)."""
    last = name.rstrip()[-1:] or " "
    if "가" <= last <= "힣":
        return "은" if (ord(last) - ord("가")) % 28 else "는"
    if last.isdigit() or "A" <= last <= "Z":
        return "은" if last in _CLOSED else "는"
    return "은(는)"


def recent_turns(turns: Sequence[Turn]) -> tuple[Turn, ...]:
    """The latest `MAX_TURNS` turns, each cut to `MAX_QUESTION_CHARS` (assistant turns quote filings)."""
    return tuple(Turn(t.role, t.text[:MAX_QUESTION_CHARS]) for t in turns[-MAX_TURNS:])


def user_message(question: str, turns: Sequence[Turn]) -> str:
    """The changing part of the prompt: earlier turns, then the question, each as escaped data and cut
    to size, so a long question or history can't overrun the call's budget or context."""
    question, turns = question[:MAX_QUESTION_CHARS], recent_turns(turns)
    parts = []
    if turns:
        parts.append(as_data("history", "\n".join(f"{t.role}: {t.text}" for t in turns)))
    parts.append(as_data("question", question))
    return "\n".join(parts)


def understand(
    question: str,
    turns: Sequence[Turn] = (),
    *,
    coverage: Coverage,
    providers: Mapping[str, Provider],
    budgets: Sequence[Budget],
) -> Understanding:
    """One understand call, then `interpret`. Model errors (`LLMError`) propagate to the graph."""
    if not question.strip():
        return _empty(question)
    result = call(
        ROLES["understand"],
        prompt=load_prompt(PROMPT),
        user=user_message(question, turns),
        schema=QueryForm,
        providers=providers,
        budgets=budgets,
    )
    return replace(interpret(result.output, question, turns, coverage), call=result)


def interpret(form: QueryForm, question: str, turns: Sequence[Turn], coverage: Coverage) -> Understanding:
    """The form → corp codes, period labels, basis, queries and the decision. Pure code."""
    english = form.language == "en"
    question = question[:MAX_QUESTION_CHARS]
    text = (form.standalone_question if turns else question)[:MAX_QUESTION_CHARS].strip()
    # A follow-up's own words count too: a company it names is kept even if the rewrite drops it.
    written = "\n".join([question, *(t.text for t in recent_turns(turns))])
    covered, not_covered, ambiguous = _companies(
        text, form.companies, written=written, also=question if turns else ""
    )
    periods = resolve_periods(
        text, coverage, event=form.event, prior_year_columns=form.measure in ("flow", "cash_or_equity")
    )
    # Consolidated by default for a figure (SPEC §10.3); an event filing is no financial statement.
    basis = form.basis or (None if form.measure == "text" or form.event else "연결")
    queries = clean_queries(form.queries, form.standalone_question or question)

    def done(decision: Decision, reason: str, detail: str, options: tuple[str, ...] = ()) -> Understanding:
        return Understanding(
            form=form,
            question=text,
            companies=covered,
            not_covered=not_covered,
            ambiguous=ambiguous,
            periods=periods,
            basis=basis,
            queries=queries,
            decision=decision,
            reason=reason,
            detail=detail,
            options=options,
        )

    if not text:
        detail = (
            "Could you ask the whole question again?" if english else "질문을 다시 한 번 전체로 적어 주세요."
        )
        return done("ask_back", "no_rewrite", detail)
    if form.intent == "out_of_scope":
        default = (
            "The filings can't answer this kind of question."
            if english
            else "공시 자료로 답할 수 없는 종류의 질문입니다."
        )
        reason = (form.out_of_scope_reason or "").strip()[:MAX_REASON_CHARS]
        # The model's reason is shown as written: one in the other language gets the default
        # (un-001, checkpoint 6a-E: a Korean question refused in English).
        if reason and text_language(reason) != form.language:
            reason = ""
        return done("refuse", "out_of_scope", reason or default)
    if ambiguous:
        # An English visitor sees the English name too, so a reply in English ("LG Chem") names
        # a company written in the thread's history (the resolver matches either, any case).
        options = tuple(
            dict.fromkeys(
                f"{c.name} ({english_name(c)})" if english else c.name for m in ambiguous for c in m.companies
            )
        )
        names = ", ".join(m.text for m in ambiguous)
        detail = (
            f"'{names}' may mean more than one company; other {names} companies are not covered."
            if english
            else f"'{names}'{topic_particle(names)} 여러 회사를 뜻할 수 있습니다. "
            f"그 밖의 {names} 계열사는 수록 대상이 아닙니다."
        )
        return done("ask_back", "ambiguous_company", detail, options)
    if not covered:
        if not_covered:
            names = ", ".join(not_covered)
            detail = (
                f"{names} is not among the {len(COMPANIES)} covered companies."
                if english
                else f"{names}{topic_particle(names)} 수록된 {len(COMPANIES)}개 회사에 없습니다."
            )
            return done("refuse", "not_covered", detail)
        detail = "Which company do you mean?" if english else "어느 회사에 대한 질문인가요?"
        return done("ask_back", "no_company", detail)
    if periods.unresolved:
        words = ", ".join(periods.unresolved)
        detail = (
            f"Couldn't read the period '{words}'." if english else f"'{words}' 기간을 알아볼 수 없습니다."
        )
        return done("ask_back", "unresolved_period", detail)
    if not periods.periods and periods.date_range is None:
        missing = ", ".join(missing_as_asked(periods, english=english))
        detail = (
            f"The filings covered don't include {missing}."
            if english
            else f"수록된 공시에 {missing} 기간이 없습니다."
        )
        return done("refuse", "period_not_covered", detail)
    gaps = [*(f"not covered: {n}" for n in not_covered), *(f"missing period: {p}" for p in periods.missing)]
    return done("proceed", "", "; ".join(gaps))


def clean_queries(raw: Sequence[str], question: str) -> tuple[str, ...]:
    """Trimmed, figures cut (a word with three or more digits, as in task 4.9's rewrites), repeats
    dropped, at most three; with none left, the question itself."""
    cleaned = []
    for q in raw:
        words = [w for w in q.split() if sum(c.isdigit() for c in w) < 3]
        cleaned.append(" ".join(words)[:MAX_QUERY_CHARS].strip())
    queries = tuple(dict.fromkeys(q for q in cleaned if q))[:MAX_QUERIES]
    return queries or (question.strip()[:MAX_QUERY_CHARS],)


def _squash(text: str) -> str:
    return re.sub(r"\s", "", text).casefold()


def _companies(
    text: str, mentions: Sequence[str], *, written: str, also: str = ""
) -> tuple[tuple[Company, ...], tuple[str, ...], tuple[CompanyMatch, ...]]:
    """Names found in the text (and `also`), then names the model listed; each company or name once.

    Every name must be written by the visitor: in the question, or for a follow-up in the history
    (`written`), compared without spaces or case. So the model can't pick a company the question never
    named (from a product, or from nothing), and a follow-up's rewrite can't bring in a new one. A group
    name the model lists counts only if the alias scan of the written text finds that group too, so the
    LG inside LG화학 isn't a second, ambiguous company."""
    seen = _squash(written)
    resolved = [
        resolve_company(mention)
        for mention in mentions
        if mention.strip() and len(mention) <= MAX_NAME_CHARS and _squash(mention) in seen
    ]
    # A corpus nickname inside an uncovered name ("Samsung" in "Samsung SDI") is not that company.
    hide = [m.text for m in resolved if m.status == "not_covered"]
    scanned = find_companies(_mask(written, hide))
    groups = {m.companies for m in scanned if m.status == "ambiguous"}
    matches = [m for m in find_companies(_mask(text, hide)) if _squash(m.text) in seen]
    matches += find_companies(_mask(also, hide)) if also else []
    matches += [m for m in resolved if m.status != "ambiguous" or m.companies in groups]
    covered: dict[str, Company] = {}
    not_covered: dict[str, str] = {}
    ambiguous: dict[tuple[Company, ...], CompanyMatch] = {}
    for m in matches:
        if m.status == "covered":
            covered.setdefault(m.companies[0].stock_code, m.companies[0])
        elif m.status == "ambiguous":
            ambiguous.setdefault(m.companies, m)
        else:
            not_covered.setdefault(m.text.casefold(), m.text)
    return tuple(covered.values()), tuple(not_covered.values()), tuple(ambiguous.values())


def _mask(text: str, names: Sequence[str]) -> str:
    """The text with each name blanked out (case and spacing ignored), so the alias scan skips it."""
    for name in names:
        words = re.findall(r"\S+", name)
        if words:
            text = re.sub(r"\s*".join(map(re.escape, words)), " ", text, flags=re.I)
    return text


def _empty(question: str) -> Understanding:
    return Understanding(
        form=None,
        question=question,
        companies=(),
        not_covered=(),
        ambiguous=(),
        periods=PeriodResolution((), (), None, ()),
        basis=None,
        queries=(),
        decision="ask_back",
        reason="empty_question",
        detail="질문을 입력해 주세요. (Please type a question.)",
    )

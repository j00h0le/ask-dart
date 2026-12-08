"""The lean agent's formula library and expression evaluator (task L.2), pure: no database.

- **Metrics** are named ratios over catalog accounts (`financials.ACCOUNTS`) run by `calculate`'s own
  `ratio`, plus `growth` (percent change against a comparison period, a year earlier by default) and
  `cagr`. Each name has Korean and English aliases. Conventions with several readings (ROE, ROA on an
  average or an end balance) are left out on purpose: the agent writes them as an expression, and its
  formula is shown.
- **Expressions** are arithmetic (`+ - * /`, parentheses, numbers) over catalog account words
  (`영업이익`, `revenue`) and ids a tool returned, written `[id]`. Nothing else parses: no calls,
  attributes, powers or names starting with `_`. Math is `Decimal` at `calculate.PRECISION` digits.
- **Copied numbers** (task L.6a): `2,034,565,352,256[id]`, or with its unit `217,097,516천원[id]`, is a
  number copied from the passage `id`, for a figure only a filing's text holds. `read_copied` finds it
  there in code and takes its unit (beside it, else the passage's "(단위 : …)" line) and its sign from
  the passage; a number the passage doesn't show is refused by name. Known limit: which row, column
  or period it is isn't checked, so the model must pick like with like; the formula shows it.
- **Units:** amounts convert to 원 first; `+`/`-` take two figures of one dimension; `*` and `/` take a plain
  number only to scale a figure with units (an average's `/ 2`); `/` of one dimension is a ratio, of two
  different ones refused, except a whole expression of won by people (per employee, in 원). A ratio result is
  given in % (× 100 in code), so a ratio scaled by any number is refused. Typed numbers are whole, up to
  `MAX_CONSTANT`; an expression needs at least one figure; no lone minus sign (it could turn 자본잠식 into a
  positive ratio). A zero or negative denominator is refused (`calculate`'s sign rule: say 자본잠식 instead).
- **Like with like:** one basis across the inputs (report facts carry none, so they don't mix with statement
  figures; a headcount counts as 별도, so total pay by headcount stays refused, task L.6f); flows (anything
  but a balance) of one period and kind; balances at the flow's period end or since the year-end before it
  (an average). A change between periods is the `growth` metric in %, or a plain `[a] - [b]` of one figure
  in two periods (`subtraction`), which the toolbox hands to `calculate`'s `difference` once company and
  account match. Elsewhere companies aren't checked: the formula's labels name them.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Literal

from backend.agent.calculate import (
    BASE_UNIT,
    DIMENSIONS,
    MAX_ABS_WON,
    MAX_OPS,
    MONEY,
    PERIOD,
    PERIOD_END,
    PRECISION,
    Calculation,
    CalculationError,
    Operand,
    _show,
)

MAX_EXPRESSION_CHARS = 200
MAX_OPERANDS = 8
MAX_CONSTANT = 12  # a typed number only averages or annualizes a figure (2 balances, 4 quarters, 12 months)
NUMBER = re.compile(r"^\d+$")  # whole: no 1.563 for 1,563 people (pr-d2-t), no 1e9, 0x10, 1_000
SCALED_RATIO = "a ratio comes out in % already: don't scale it by a number (no × 100, / 0.01)"
REF = re.compile(r"\[([^\[\]\s]+)\]")
REF_NAME = "__ref{}"
COPIED_NAME = "__ref_copied{}"
_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_UNIT = r"조원|억원|백만원|천원|원/주|원|주(?![당주식간요])|명|%p|%"
COPIED = re.compile(
    rf"(?<![\w.,])(?:\((?P<neg>{_NUM})\)|(?P<num>{_NUM}))\s*(?P<unit>{_UNIT})?\s*\[(?P<id>[^\[\]\s]+)\]"
)
_PRINTED = re.compile(rf"(?<![\w.,])(?P<num>{_NUM})(?![\d,]*\d)(?P<close>\))?\s?(?P<unit>{_UNIT})?")
_PART_BEFORE = re.compile(r"\d\s?[조억만]\s?$")  # the 7,399억원 of 1조 7,399억원 is no number of its own
_UNIT_LINE = re.compile(r"단위\s*[:：]?\s*([^)\n|]+)")


class ExpressionError(CalculationError):
    """An expression refused, with a message the agent can act on."""


@dataclass(frozen=True)
class Metric:
    key: str
    label: str  # Korean, for answers
    op: Literal["ratio", "percent_change", "cagr"]
    accounts: tuple[str, ...]  # numerator, denominator (catalog keys); empty: the asked account
    names: tuple[str, ...]


METRICS = (
    Metric("operating_margin", "영업이익률", "ratio", ("operating_income", "revenue"), ("operating margin",)),
    Metric("net_margin", "순이익률", "ratio", ("net_income", "revenue"), ("당기순이익률", "net margin")),
    Metric("gross_margin", "매출총이익률", "ratio", ("gross_profit", "revenue"), ("gross margin",)),
    Metric("cost_of_sales_ratio", "매출원가율", "ratio", ("cost_of_sales", "revenue"), ("cogs ratio",)),
    Metric("sga_ratio", "판관비율", "ratio", ("sga", "revenue"), ("판매비와관리비율", "sg&a ratio")),
    Metric("debt_ratio", "부채비율", "ratio", ("total_liabilities", "total_equity"), ("debt ratio",)),
    Metric(
        "current_ratio", "유동비율", "ratio", ("current_assets", "current_liabilities"), ("current ratio",)
    ),
    Metric("equity_ratio", "자기자본비율", "ratio", ("total_equity", "total_assets"), ("equity ratio",)),
    Metric(
        "growth",
        "증가율",
        "percent_change",
        (),
        ("성장률", "증감률", "매출 증가율", "yoy", "growth rate", "percent change"),
    ),
    Metric("cagr", "연평균성장률", "cagr", (), ("연평균 성장률", "compound annual growth")),
)


def _key(text: str) -> str:
    return re.sub(r"[\s_\-]", "", text).lower()


_BY_NAME = {_key(n): m for m in METRICS for n in (m.key, m.label, *m.names)}


def resolve_metric(name: str) -> Metric | None:
    return _BY_NAME.get(_key(name))


def flow_kind(period: str, ytd: bool = False) -> str:
    """The kind of flow figure a period's metric takes: a quarter alone for Qn (the year to date with
    `ytd`, for Q1 and Q3), the six months for H1 and H2, the year for FY."""
    m = PERIOD.match(period)
    if not m:
        raise ExpressionError(f"not a period label (e.g. 2025FY, 2026Q3): {period!r}")
    part = m.group(2)
    if part in ("Q2", "Q4") and ytd:
        raise ExpressionError(f"the year to date at {part} is {'H1' if part == 'Q2' else 'FY'}: ask that")
    if part in ("Q1", "Q3"):
        return "ytd" if ytd else "three_month"
    if part in ("Q2", "Q4"):
        return "three_month"
    return "six_month" if part == "H2" else "ytd"


# ---------- expressions ----------


@dataclass(frozen=True)
class Copied:
    """A number written with the id of the passage it was copied from."""

    number: str
    unit: str | None  # as written after it
    id: str

    @property
    def text(self) -> str:
        return f"{self.number}{self.unit or ''}"


def read_copied(c: Copied, source: str) -> tuple[Decimal, str]:
    """The number's value (the source's sign) and unit as `source` shows them; refused when the source
    doesn't show it, shows it with another unit or with both signs, or leaves its unit open."""
    value = Decimal(c.number.replace(",", ""))
    named = {u.strip() for line in _UNIT_LINE.findall(source) for u in re.split(r"[,、·]", line)}
    in_lines = named & DIMENSIONS.keys()
    shown = False
    found: set[tuple[bool, str]] = set()
    for m in _PRINTED.finditer(source):
        before = source[max(0, m.start() - 4) : m.start()]
        if Decimal(m["num"].replace(",", "")) != value or _PART_BEFORE.search(before):
            continue
        shown = True
        negative = before[-1:] in ("-", "−", "△", "▲") or (before[-1:] == "(" and bool(m["close"]))
        units = {m["unit"]} if m["unit"] else in_lines
        found |= {(negative, u) for u in units if c.unit in (None, u)}
    where = f"{c.text} in [{c.id}]"
    if not shown:
        raise ExpressionError(f"can't find {where}: copy a number exactly as that result shows it")
    if not found:
        raise ExpressionError(f"{where}: the source shows {'another' if c.unit else 'no'} unit for it")
    if len({u for _, u in found}) > 1:
        raise ExpressionError(f"{where} could be in several units: write its unit, e.g. {c.number}천원[id]")
    if len(found) > 1:
        raise ExpressionError(f"{where} is shown with both signs: use another figure")
    ((negative, unit),) = found
    return -value if negative else value, unit


@dataclass(frozen=True)
class Parsed:
    text: str  # as written
    tree: ast.expr
    accounts: tuple[str, ...]  # account words, in order, each once
    ids: tuple[str, ...]  # `[id]` references, in order, each once
    source: str  # the parsed text, refs replaced
    copied: tuple[Copied, ...] = ()  # numbers copied with their id, in order, each once


def parse(expression: str) -> Parsed:
    text = expression.strip()
    if not text or len(text) > MAX_EXPRESSION_CHARS:
        raise ExpressionError(f"an expression is 1-{MAX_EXPRESSION_CHARS} characters")
    ids: list[str] = []
    copied: list[Copied] = []

    def copy(m: re.Match[str]) -> str:
        c = Copied(m["num"] or m["neg"], m["unit"], m["id"])
        if c not in copied:
            copied.append(c)
        return COPIED_NAME.format(copied.index(c))

    def ref(m: re.Match[str]) -> str:
        if m.group(1) not in ids:
            ids.append(m.group(1))
        return REF_NAME.format(ids.index(m.group(1)))

    source = REF.sub(ref, COPIED.sub(copy, text))
    try:
        tree = ast.parse(source, mode="eval").body
    except SyntaxError:
        raise ExpressionError(f"can't read the expression {text!r}: use + - * / ( ) and [ids]") from None
    accounts: list[str] = []
    for node in sorted(ast.walk(tree), key=lambda n: getattr(n, "col_offset", 0)):  # as written
        if isinstance(node, ast.Name):
            if node.id.startswith("__ref"):
                continue
            if node.id.startswith("_"):
                raise ExpressionError(f"name {node.id!r} not allowed")
            if node.id not in accounts:
                accounts.append(node.id)
        elif not _allowed(node):
            raise ExpressionError(f"{type(node).__name__} not allowed: use + - * / ( ), numbers and [ids]")
    if not accounts and not ids and not copied:
        raise ExpressionError("an expression needs at least one figure: an account word or an [id]")
    if len(accounts) + len(ids) + len(copied) > MAX_OPERANDS:
        raise ExpressionError(f"at most {MAX_OPERANDS} inputs in one expression")
    return Parsed(text, tree, tuple(accounts), tuple(ids), source, tuple(copied))


def subtraction(parsed: Parsed) -> tuple[str, str] | None:
    """The two ids of a plain `[a] - [b]`, else None."""
    t = parsed.tree
    if not (isinstance(t, ast.BinOp) and isinstance(t.op, ast.Sub) and len(parsed.ids) == 2):
        return None
    if not (isinstance(t.left, ast.Name) and isinstance(t.right, ast.Name)):
        return None
    first, second = parsed.ids  # in the order written
    return first, second


def _allowed(node: ast.AST) -> bool:
    """Arithmetic only: + - * / on numbers and names, a sign, the operators themselves."""
    if isinstance(node, ast.BinOp):
        return isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div))
    if isinstance(node, ast.UnaryOp):
        return isinstance(node.op, (ast.USub, ast.UAdd))
    if isinstance(node, ast.Constant):
        return type(node.value) in (int, float)
    return isinstance(node, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd, ast.Load))


@dataclass(frozen=True)
class _Value:
    value: Decimal
    dim: str | None  # None: a plain number
    text: str  # in labels
    worked: str  # in numbers


SYMBOL = {ast.Add: "+", ast.Sub: "−", ast.Mult: "×", ast.Div: "/"}


def evaluate(
    parsed: Parsed, operands: Mapping[str, Operand], copied: Mapping[Copied, Operand] | None = None
) -> Calculation:
    """The expression's value. `operands` maps each account word, and each id as `[id]`, to its operand;
    `copied` each copied number to its own."""
    copies = [(copied or {})[c] for c in parsed.copied]
    inputs = [operands[a] for a in parsed.accounts] + [operands[f"[{i}]"] for i in parsed.ids] + copies
    _like_for_like(inputs)
    used = 1 + sum(o.ops for o in inputs)
    if used > MAX_OPS:
        raise ExpressionError(f"a figure may take at most {MAX_OPS} steps; this one would take {used}")
    names = {a: operands[a] for a in parsed.accounts}
    names.update({REF_NAME.format(n): operands[f"[{i}]"] for n, i in enumerate(parsed.ids)})
    names.update({COPIED_NAME.format(n): o for n, o in enumerate(copies)})

    def walk(node: ast.expr, top: bool = False) -> _Value:
        if isinstance(node, ast.Name):
            o = names[node.id]
            dim = DIMENSIONS.get(o.unit)
            if dim is None:
                raise ExpressionError(f"{o.id}: unit {o.unit!r} can't be calculated with")
            value = o.value * MONEY.get(o.unit, 1)
            return _Value(value, dim, f"{o.term} [{o.id}]", _show(value))
        if isinstance(node, ast.Constant):
            seg = ast.get_source_segment(parsed.source, node) or ""
            if not NUMBER.match(seg) or Decimal(seg) > MAX_CONSTANT:
                raise ExpressionError(
                    f"number {seg!r} not allowed: a typed number is whole and at most {MAX_CONSTANT}. "
                    "Units are converted and a ratio comes out in % already; write a number from a source "
                    "as number[id]"
                )
            return _Value(Decimal(seg), None, seg, seg)
        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.USub):
                raise ExpressionError("a minus sign on its own isn't allowed: write the subtraction")
            return walk(node.operand)
        assert isinstance(node, ast.BinOp)
        a, b = walk(node.left), walk(node.right)
        sym = SYMBOL[type(node.op)]
        if isinstance(node.op, (ast.Add, ast.Sub)):
            if a.dim is None or b.dim is None:
                raise ExpressionError(f"can't {sym} a bare number: every term is a figure")
            if a.dim != b.dim:
                raise ExpressionError(f"can't {sym} different units ({a.dim}, {b.dim})")
            value, dim = (a.value + b.value) if sym == "+" else (a.value - b.value), a.dim
        elif isinstance(node.op, ast.Mult):
            if a.dim and b.dim:
                raise ExpressionError(f"can't multiply two amounts with units ({a.dim}, {b.dim})")
            if a.dim is None and b.dim is None:
                raise ExpressionError(SCALED_RATIO)  # a ratio or a number scaled by a number
            value, dim = a.value * b.value, a.dim or b.dim
        else:
            if a.dim is None:
                raise ExpressionError(SCALED_RATIO if b.dim is None else "can't divide a number by a figure")
            per_head = top and (a.dim, b.dim) == ("money", "people")
            if b.dim is not None and a.dim != b.dim and not per_head:
                raise ExpressionError(f"can't divide different units ({a.dim} / {b.dim})")
            if b.value == 0:
                raise ExpressionError(f"division by zero: {b.text} is 0")
            if b.value < 0:
                raise ExpressionError(
                    f"division by a negative: {b.text} is {_show(b.value)} "
                    "(e.g. 자본잠식: say so instead of a percentage)"
                )
            value = a.value / b.value
            dim = a.dim if b.dim is None or per_head else None
        if abs(value) > MAX_ABS_WON:
            raise ExpressionError("value too large")
        text, worked = f"{a.text} {sym} {b.text}", f"{a.worked} {sym} {b.worked}"
        if not top:
            text, worked = f"({text})", f"({worked})"
        return _Value(value, dim, text, worked)

    with localcontext() as ctx:
        ctx.prec = PRECISION
        result = walk(parsed.tree, top=True)
        value, text, worked = +result.value, result.text, result.worked
        if result.dim is None:
            value, text, worked, unit = +(value * 100), f"{text} × 100", f"{worked} × 100", "%"
        else:
            unit = BASE_UNIT[result.dim]

    def shared(values: set[str | None]) -> str | None:
        return values.pop() if len(values) == 1 else None

    step = f"expression: {text} = {worked} = {_show(value)} {unit}"
    return Calculation(
        "expression",
        value,
        unit,
        text,
        (*dict.fromkeys(s for o in inputs for s in o.steps), step),
        tuple(o.id for o in inputs),
        tuple(dict.fromkeys(s for o in inputs for s in o.sources)),
        used,
        shared({o.period for o in inputs}),
        shared({o.kind for o in inputs}),
        shared({_basis(o) for o in inputs}),
    )


def _basis(o: Operand) -> str | None:
    """A headcount is 별도: DART's employee table covers the reporting company, not its subsidiaries."""
    return "별도" if o.unit == "명" else o.basis


def _like_for_like(inputs: list[Operand]) -> None:
    bases = {_basis(o) for o in inputs}
    if len(bases) > 1:
        named = sorted(b or "unknown" for b in bases)
        people = any(o.unit == "명" for o in inputs)
        hint = "; a headcount covers the company alone: use 별도 statement amounts with it" if people else ""
        raise ExpressionError(f"can't mix basis {named} (consolidated vs separate) in one expression{hint}")
    flows = {(o.period, o.kind) for o in inputs if o.kind not in (None, "balance")}
    if len(flows) > 1:
        shown = ", ".join(f"{p} {k}" for p, k in sorted(flows, key=str))
        raise ExpressionError(
            f"flows of different periods or kinds ({shown}) don't mix in one expression; "
            "for a change between periods use the metric growth, or subtract one figure from the same "
            "figure of the other period: [id] - [id]"
        )
    if flows:
        ((period, _),) = flows
        for o in inputs:
            if o.kind == "balance" and period and o.period and not _near(o.period, period):
                raise ExpressionError(
                    f"balance {o.period} [{o.id}] is not at {period}'s end or the year-end before it"
                )


def _near(balance: str, flow: str) -> bool:
    """A balance used with a flow: at the flow's period end, or a period end since the year-end before
    it (an average balance)."""
    b, f = PERIOD.match(balance), PERIOD.match(flow)
    if not (b and f):
        return False
    bk = (int(b.group(1)), PERIOD_END[b.group(2)])
    fk = (int(f.group(1)), PERIOD_END[f.group(2)])
    return (fk[0] - 1, 4) <= bk <= fk

"""`calculate`: a fixed set of operations on cited figures, in code (task 6a.7, ADR 0042).

The model never does arithmetic: every derived figure in an answer (영업이익률, growth, a sum across
years, Q4) comes from here, and verification recomputes it the same way (SPEC §10.3).
- **Operations:** sum, difference (first − second), ratio (first / second × 100, in %), percent change
  (base, then new), CAGR (start, then end), Q4 = FY − Q3. No free-form expressions.
- **Inputs** are figures a tool returned, each with its source id. Through the `Ledger`, an id it hasn't
  seen is refused, and a calculation's result gets an id of its own (`calc:N`) so it can feed the next
  one; a chain is capped at `MAX_OPS` operations (FinQA: accuracy falls from 59 to 23 past two steps,
  `research/findings/agentic-rag-references.md`).
- **Exact decimals:** values are `int`, `Decimal` or a numeric string, never a float. Sums and
  differences are exact; a division or root is rounded to 34 significant digits.
- **Units are explicit:** amounts in 천원, 백만원, 억원 or 조원 are converted to 원 by a named `convert`
  step before any operation, so a result in money is always in 원. Per-share amounts (원/주), share
  counts (주) and percentages (%, %p) are kept apart; an operation that would mix them is refused.
- **Like with like (ADR 0050):** a figure may say its period, kind (the quarter alone, the year to
  date, a balance) and basis (연결 / 별도). Q4 takes the year-to-date FY and Q3; a growth rate needs
  both kinds, equal, over one length of period (balances: any two period ends, but a CAGR spans whole
  years); bases never mix. A result keeps what its inputs share (a Q4 is that quarter alone), so a
  chain is checked like figures.
- **Signs (ADR 0050):** a percent change from a base at or below zero, or into a loss, and a ratio over
  a zero or negative denominator are refused with the word to use instead (흑자전환, 적자전환,
  자본잠식). Shown values round half up; `Calculation.rounded` is the one rounding answers and the
  number check share.
- **Refusals** are `CalculationError`, with a message the caller can show the model.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from typing import Literal, get_args

Op = Literal["sum", "difference", "ratio", "percent_change", "cagr", "q4"]
OPS: tuple[str, ...] = get_args(Op)
CHANGE_OPS = ("difference", "percent_change", "cagr")  # with no period, a change between periods
MAX_INPUTS = 12  # a sum's inputs
MAX_OPS = 4  # operations behind one figure, counting the chain that led to it
PRECISION = 34
MAX_ABS_WON = Decimal(10) ** 20  # 1억 조원: past any filing's amount, inside what 34 digits show exactly
CALC_PREFIX = "calc:"
KINDS = ("three_month", "six_month", "ytd", "balance")  # a quarter alone, a half alone, the year to
BASES = ("연결", "별도")  # date, a balance at the end

MONEY = {"원": 1, "천원": 10**3, "백만원": 10**6, "억원": 10**8, "조원": 10**12}
UNIT_ALIASES = {"천": "천원", "백만": "백만원", "억": "억원", "조": "조원"}
# unit → dimension; only units of one dimension combine
DIMENSIONS = {
    **dict.fromkeys(MONEY, "money"),
    "원/주": "per_share",
    "주": "shares",
    "명": "people",  # ADR 0063 decision 9 (built with report facts, task 6b.10e)
    "%": "percent",
    "%p": "pp",
}
BASE_UNIT = {"money": "원", "per_share": "원/주", "shares": "주", "people": "명", "percent": "%", "pp": "%p"}
ADDITIVE = (
    "money",
    "per_share",
    "shares",
    "people",
)  # dimensions a sum, ratio or growth rate means something in
PERIOD = re.compile(r"^((?:19|20)\d{2})(Q1|Q2|H1|Q3|Q4|H2|FY)$")
PERIOD_END = {"Q1": 1, "Q2": 2, "H1": 2, "Q3": 3, "Q4": 4, "H2": 4, "FY": 4}  # quarter it ends in
# a period inside a report, worked out from two of the same year's: (end, earlier), and what it is
DERIVED = {"Q2": ("H1", "Q1"), "Q4": ("FY", "Q3"), "H2": ("FY", "H1")}
DerivedKind = Literal["three_month", "six_month"]
DERIVED_KIND: dict[str, DerivedKind] = {"Q2": "three_month", "Q4": "three_month", "H2": "six_month"}
ARITY = {"difference": 2, "ratio": 2, "percent_change": 2, "cagr": 2, "q4": 2}


class CalculationError(ValueError):
    """A calculation refused: unknown id, bad input, units that don't combine, a bad operation."""


@dataclass(frozen=True)
class Operand:
    """A value an operation can take: a cited figure, or an earlier calculation's result."""

    id: str
    value: Decimal
    unit: str
    label: str
    period: str | None = None
    sources: tuple[str, ...] = ()  # the cited figures' ids behind it; a figure is its own source
    steps: tuple[str, ...] = ()  # the steps that made it (a calculation's)
    ops: int = 0  # operations behind it
    kind: str | None = None  # three_month | ytd | balance: what a period label alone doesn't say
    basis: str | None = None  # 연결 | 별도
    trend: int | None = None  # a change between periods: +1 up, −1 down, 0 flat; None for a level

    @property
    def term(self) -> str:
        """How it reads inside a larger expression."""
        return f"({self.label})" if self.ops else self.label


@dataclass(frozen=True)
class Calculation:
    """A result in code, with how it was got: the expression in labels, each named step with its values,
    the inputs it took and the cited figures behind them."""

    op: str
    value: Decimal
    unit: str
    expression: str
    steps: tuple[str, ...]
    input_ids: tuple[str, ...]
    source_ids: tuple[str, ...]
    ops: int
    period: str | None = None  # kept when every input shares it, so a chain is checked like figures
    kind: str | None = None
    basis: str | None = None
    years: int | None = None  # a CAGR's years as given (None: from its periods), so it can be rerun
    id: str | None = None  # given by the ledger
    trend: int | None = None  # a change between periods: +1 up, −1 down, 0 flat (`_trend`); None a level

    @property
    def formula(self) -> str:
        return "; ".join(self.steps)

    def rounded(self, places: int = 2) -> Decimal:
        """The value to show, half up: answers and the number check round the same way."""
        if isinstance(places, bool) or not isinstance(places, int) or not 0 <= places <= 10:
            raise CalculationError(f"places must be 0 to 10, got {places!r}")
        with localcontext() as ctx:
            ctx.prec = PRECISION
            try:
                return self.value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
            except InvalidOperation:
                raise CalculationError(f"{self.value} has too many digits for {places} places") from None

    @property
    def change(self) -> bool:
        """A change between periods (a growth rate, a difference across periods): it has a direction.
        A derived quarter or one period's gap between companies is a level."""
        return self.trend is not None

    def operand(self) -> Operand:
        assert self.id is not None, "only a calculation the ledger gave an id can feed another"
        return Operand(
            self.id,
            self.value,
            self.unit,
            self.expression,
            self.period,
            self.source_ids,
            self.steps,
            self.ops,
            self.kind,
            self.basis,
            self.trend,
        )


def _value(value: object) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | Decimal | str):
        raise CalculationError(f"a value must be an int, a Decimal or a numeric string, got {value!r}")
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise CalculationError(f"not a numeric value: {value!r}") from None
    if not number.is_finite():
        raise CalculationError(f"a value must be finite, got {value!r}")
    return number


def _unit(unit: str) -> str:
    unit = UNIT_ALIASES.get(unit.strip(), unit.strip())
    if unit not in DIMENSIONS:
        raise CalculationError(f"unknown unit {unit!r}; one of {', '.join(DIMENSIONS)}")
    return unit


def figure(
    id: str,
    value: object,
    unit: str,
    label: str,
    period: str | None = None,
    *,
    kind: str | None = None,
    basis: str | None = None,
) -> Operand:
    """A cited figure as an operand: its source id, its value as printed, its unit and a label to read;
    its period, kind (three_month | ytd | balance) and basis where known, so like is checked against like."""
    if not isinstance(id, str) or not id.strip():
        raise CalculationError("a figure needs its source id")
    if not isinstance(label, str) or not label.strip():
        raise CalculationError(f"figure {id!r} needs a label")
    if period is not None and not PERIOD.match(period):
        raise CalculationError(f"not a period label (e.g. 2025FY, 2026Q3): {period!r}")
    if kind is not None and kind not in KINDS:
        raise CalculationError(f"kind must be one of {KINDS}: {kind!r}")
    if basis is not None and basis not in BASES:
        raise CalculationError(f"basis must be one of {BASES}: {basis!r}")
    number, unit = _value(value), _unit(unit)
    if abs(number) * MONEY.get(unit, 1) > MAX_ABS_WON:
        raise CalculationError(f"value too large: {value!r} {unit}")
    return Operand(id.strip(), number, unit, label.strip(), period, (id.strip(),), (), 0, kind, basis)


def _show(v: Decimal) -> str:
    """A value in a step, half up to 4 places (never "-0")."""
    with localcontext() as ctx:
        ctx.prec = PRECISION
        shown = v.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        if shown == 0:
            return "0"
        if shown == shown.to_integral_value():
            return f"{shown.quantize(Decimal(1)):,}"
        return f"{shown:,}".rstrip("0").rstrip(".")


def _period_key(period: str) -> tuple[int, int]:
    m = PERIOD.match(period)
    assert m
    return int(m.group(1)), PERIOD_END[m.group(2)]


def _trend(op: str, inputs: Sequence[Operand], value: Decimal, period: str | None) -> int | None:
    """Which way a change between periods went: the sign of later − earlier. A growth rate's inputs are
    in order already; a difference may take them either way round (2024 − 2025 is how much it fell)."""
    if op not in CHANGE_OPS or period is not None:
        return None
    sign = (value > 0) - (value < 0)
    if op != "difference":
        return sign
    first, second = (i.period for i in inputs)
    if not (first and second and PERIOD.match(first) and PERIOD.match(second)):
        return None
    return sign if _period_key(first) > _period_key(second) else -sign


def _check_inputs(op: str, inputs: Sequence[Operand], years: object, *, derived: bool = False) -> str:
    """The dimension the inputs share, once every rule for `op` holds."""
    if op not in OPS:
        raise CalculationError(f"unknown operation {op!r}; one of {', '.join(OPS)}")
    n = ARITY.get(op)
    if n is not None and len(inputs) != n:
        raise CalculationError(f"{op} takes {n} inputs, got {len(inputs)}")
    if op == "sum" and not 2 <= len(inputs) <= MAX_INPUTS:
        raise CalculationError(f"sum takes 2 to {MAX_INPUTS} inputs, got {len(inputs)}")
    ids = [i.id for i in inputs]
    if len(set(ids)) != len(ids):
        raise CalculationError(f"one input given twice: {ids}")
    if years is not None and op != "cagr":
        raise CalculationError("years are for cagr only")
    dims = {DIMENSIONS[i.unit] for i in inputs}
    if len(dims) > 1:
        raise CalculationError(f"{op} can't combine units {[i.unit for i in inputs]}")
    (dim,) = dims
    if op in ("sum", "ratio", "percent_change", "cagr") and dim not in ADDITIVE:
        raise CalculationError(f"{op} doesn't take unit {inputs[0].unit}")
    if op == "q4" and dim != "money":
        raise CalculationError(f"q4 takes amounts in won, not unit {inputs[0].unit}")
    bases = {i.basis for i in inputs}
    if len(bases) > 1:
        named = sorted(b or "unknown" for b in bases)
        raise CalculationError(f"{op} can't mix basis {named} (consolidated vs separate)")
    if op == "q4" and any(i.kind != "ytd" for i in inputs):
        raise CalculationError("q4 takes year to date figures (FY ytd − Q3 ytd)")
    if op in ("percent_change", "cagr"):
        _like_for_like(op, inputs[0], inputs[1])
    elif op == "difference" and dim in ADDITIVE and not derived and _across_periods(inputs):
        # how much it rose or fell: nine months against a full year is no change (review, checkpoint 6a)
        _like_for_like(op, inputs[0], inputs[1])
    used = 1 + sum(i.ops for i in inputs)
    if used > MAX_OPS:
        raise CalculationError(f"a figure may take at most {MAX_OPS} steps; this one would take {used}")
    return dim


def _across_periods(inputs: Sequence[Operand]) -> bool:
    """Two inputs from two different periods: a change, not a gap between two figures of one period."""
    first, second = (i.period for i in inputs)
    return bool(first and second and first != second)


def _months(o: Operand) -> int | None:
    """How long a flow figure runs: a quarter alone 3, a half alone 6, a year to date from January to
    its period's end (Q1 3, H1 6, Q3 9, FY 12). None for a balance, or a year to date with no period."""
    if o.kind == "three_month":
        return 3
    if o.kind == "six_month":
        return 6
    if o.kind == "ytd" and o.period:
        return 3 * _period_key(o.period)[1]
    return None


def _like_for_like(op: str, a: Operand, b: Operand) -> None:
    """A growth rate compares one length of time: a quarter with any quarter (Q3 → Q4 is quarter on
    quarter), never nine months with a full year or a quarter with a half. Balances compare at any two
    period ends. A CAGR spans whole years, so its two figures also end in the same quarter."""
    if not (a.kind and b.kind):
        raise CalculationError(f"{op} needs each input's kind (three_month, six_month, ytd or balance)")
    if (a.kind == "balance") != (b.kind == "balance"):
        raise CalculationError(f"{op} compares like with like: {a.kind} vs {b.kind}")
    if a.kind != "balance":
        months = (_months(a), _months(b))
        if None in months and a.kind != b.kind:
            raise CalculationError(f"{op} compares like with like: {a.kind} vs {b.kind}")
        if None not in months and months[0] != months[1]:
            raise CalculationError(
                f"{op} compares like with like: {a.period} {a.kind} ({months[0]} months) "
                f"vs {b.period} {b.kind} ({months[1]} months)"
            )
    if op == "cagr" and a.period and b.period and _period_key(a.period)[1] != _period_key(b.period)[1]:
        raise CalculationError(
            f"{op} compares like with like: {a.period} and {b.period} end in different quarters"
        )


def _cagr_years(start: Operand, end: Operand, years: object) -> int:
    from_periods = None
    if start.period and end.period:
        from_periods = int(end.period[:4]) - int(start.period[:4])  # same end quarter: checked before
    if years is None:
        if from_periods is None:
            raise CalculationError("cagr needs years, or two like periods (e.g. 2023FY, 2025FY)")
        years = from_periods
    if isinstance(years, bool) or not isinstance(years, int) or years < 1:
        raise CalculationError(f"cagr years must be a whole number from 1, got {years!r}")
    if from_periods is not None and from_periods != years:
        raise CalculationError(f"cagr years {years} disagree with the periods ({from_periods} years apart)")
    return years


def _in_order(op: str, base: Operand, new: Operand) -> None:
    """The base comes first in time; one period for both is a comparison across companies."""
    if base.period and new.period and _period_key(base.period) > _period_key(new.period):
        raise CalculationError(
            f"{op} takes the base period first: {base.period} must end before or with {new.period}"
        )


def calculate(
    op: str, inputs: Sequence[Operand], *, years: int | None = None, derived: bool = False
) -> Calculation:
    """Run one operation on operands (see the module docstring for each); refused with
    `CalculationError`. Use a `Ledger` to check ids and chain results. `derived` is for
    `derive_period` only: H2 = FY − H1 subtracts unlike periods on purpose."""
    inputs = list(inputs)
    dim = _check_inputs(op, inputs, years, derived=derived)
    steps: list[str] = [s for i in inputs for s in i.steps]
    vals: list[Decimal] = []
    for i in inputs:
        factor = MONEY.get(i.unit, 1)
        if factor == 1:
            vals.append(i.value)
            continue
        converted = i.value * factor
        steps.append(
            f"convert {i.label} [{i.id}]: {_show(i.value)} {i.unit} × {factor:,} = {_show(converted)} 원"
        )
        vals.append(converted)
    unit = BASE_UNIT[dim]
    terms = [i.term for i in inputs]

    with localcontext() as ctx:
        ctx.prec = PRECISION
        if op == "sum":
            value, expression = sum(vals, Decimal(0)), " + ".join(terms)
            worked = " + ".join(map(_show, vals))
        elif op in ("difference", "q4"):
            if op == "q4":
                _check_q4(inputs)
            value, expression = vals[0] - vals[1], f"{terms[0]} − {terms[1]}"
            worked = f"{_show(vals[0])} − {_show(vals[1])}"
            unit = "%p" if dim in ("percent", "pp") else unit
        elif op == "ratio":
            if vals[1] == 0:
                raise CalculationError(f"ratio by zero: {inputs[1].label} is 0")
            if vals[1] < 0:
                raise CalculationError(
                    f"ratio over a negative denominator: {inputs[1].label} is {_show(vals[1])} "
                    "(e.g. 자본잠식: say so instead of a percentage)"
                )
            value, expression = vals[0] * 100 / vals[1], f"{terms[0]} / {terms[1]} × 100"
            worked, unit = f"{_show(vals[0])} / {_show(vals[1])} × 100", "%"
        elif op == "percent_change":
            base, new = inputs
            _in_order(op, base, new)
            if vals[0] <= 0:
                raise CalculationError(
                    f"percent change needs a positive base; {base.label} is {_show(vals[0])} "
                    "(say 흑자전환 / 적자지속 instead)"
                )
            if vals[1] < 0:
                raise CalculationError(
                    f"percent change into a loss: {new.label} is {_show(vals[1])} (say 적자전환 instead)"
                )
            value = (vals[1] - vals[0]) * 100 / vals[0]
            expression = f"({terms[1]} − {terms[0]}) / {terms[0]} × 100"
            worked, unit = f"({_show(vals[1])} − {_show(vals[0])}) / {_show(vals[0])} × 100", "%"
        else:  # cagr
            start, end = inputs
            _in_order(op, start, end)
            n = _cagr_years(start, end, years)
            if vals[0] <= 0 or vals[1] <= 0:
                raise CalculationError("cagr needs a positive start and a positive end")
            value = ((vals[1] / vals[0]) ** (Decimal(1) / n) - 1) * 100
            expression = f"(({terms[1]} / {terms[0]}) ^ (1 / {n}) − 1) × 100"
            worked, unit = (
                f"(({_show(vals[1])} / {_show(vals[0])}) ^ (1 / {n}) − 1) × 100 over {n} years",
                "%",
            )
        value = +value  # rounded to the context's precision

    steps.append(f"{op}: {expression} = {worked} = {_show(value)} {unit}")

    def shared(attr: str) -> str | None:
        values = {getattr(i, attr) for i in inputs}
        return values.pop() if len(values) == 1 else None

    # what the result is: q4 is that quarter alone; anything else keeps the period and kind only when
    # every input is the same period (a sum across companies, a margin), never for a growth rate
    period, kind = shared("period"), shared("kind")
    if op == "q4":
        period, kind = f"{(inputs[0].period or '')[:4]}Q4", "three_month"  # periods checked above
    elif period is None or op in ("percent_change", "cagr"):
        period, kind = None, None

    return Calculation(
        op,
        value,
        unit,
        expression,
        tuple(dict.fromkeys(steps)),
        tuple(i.id for i in inputs),
        tuple(dict.fromkeys(s for i in inputs for s in i.sources)),
        1 + sum(i.ops for i in inputs),
        period,
        kind,
        shared("basis"),
        years,
        trend=_trend(op, inputs, value, period),
    )


def _check_q4(inputs: Sequence[Operand]) -> None:
    fy, q3 = inputs
    if not (fy.period and q3.period and fy.period.endswith("FY") and q3.period.endswith("Q3")):
        raise CalculationError(
            f"q4 takes a year's FY figure then its Q3 figure, got {fy.period}, {q3.period}"
        )
    if fy.period[:4] != q3.period[:4]:
        raise CalculationError(f"q4 takes FY and Q3 of one year, got {fy.period}, {q3.period}")


def derive_period(period: str, end: Operand, prev: Operand) -> Calculation:
    """Q2, Q4 or H2 alone, from the same year's two year-to-date figures: Q4 = FY − Q3 by its own op
    (money only; a per-share Q4 is a plain difference), Q2 = H1 − Q1, H2 = FY − H1. The result is that
    period, of kind three_month (Q2, Q4) or six_month (H2), so growth between two of them is like for like."""
    m = PERIOD.match(period or "")
    year, part = m.groups() if m else ("", "")
    wanted = tuple(year + p for p in DERIVED[part]) if part in DERIVED else None
    if wanted is None or (end.period, prev.period) != wanted:
        raise CalculationError(f"can't derive {period!r} from {end.period}, {prev.period}")
    if end.kind != "ytd" or prev.kind != "ytd":
        raise CalculationError(f"derive {period} takes year to date figures, got {end.kind}, {prev.kind}")
    op = "q4" if part == "Q4" and DIMENSIONS[end.unit] == "money" else "difference"
    result = calculate(op, [end, prev], derived=True)
    return Calculation(**{**result.__dict__, "period": period, "kind": DERIVED_KIND[part], "trend": None})


class Ledger:
    """The values one question may calculate with: figures the tools returned, by source id, and every
    result so far, as `calc:N`. An id it doesn't hold is refused, so an invented figure can't enter."""

    def __init__(self) -> None:
        self._items: dict[str, Operand] = {}
        self._count = 0

    def __contains__(self, id: object) -> bool:
        return id in self._items

    def add(self, operand: Operand) -> None:
        """A figure a tool returned, made by `figure()`; nothing else enters but the ledger's own results."""
        if operand.id.startswith(CALC_PREFIX):
            raise CalculationError(f"ids starting {CALC_PREFIX!r} are the ledger's own: {operand.id!r}")
        o = operand
        if o != figure(o.id, o.value, o.unit, o.label, o.period, kind=o.kind, basis=o.basis):
            raise CalculationError(f"{o.id!r} isn't a plain figure: build it with figure()")
        held = self._items.get(operand.id)
        if held is not None and (held.value, held.unit) != (operand.value, operand.unit):
            raise CalculationError(f"id {operand.id!r} already holds {_show(held.value)} {held.unit}")
        self._items.setdefault(operand.id, operand)

    def calculate(self, op: str, ids: Sequence[str], *, years: int | None = None) -> Calculation:
        self._known(ids)
        return self._register(calculate(op, [self._items[i] for i in ids], years=years))

    def derive(self, period: str, end_id: str, prev_id: str) -> Calculation:
        """`derive_period` on two figures the ledger holds, registered as `calc:N`."""
        self._known([end_id, prev_id])
        return self._register(derive_period(period, self._items[end_id], self._items[prev_id]))

    def ids(self) -> tuple[str, ...]:
        """Every id the ledger holds, figures first in the order they came, then results."""
        return tuple(self._items)

    def get(self, id: str) -> Operand:
        """A figure or result the ledger holds (verification reruns calculations from these)."""
        self._known([id])
        return self._items[id]

    def _known(self, ids: Sequence[str]) -> None:
        unknown = [i for i in ids if i not in self._items]
        if unknown:
            raise CalculationError(f"unknown ids {unknown}: use the source ids the tools returned")

    def _register(self, result: Calculation) -> Calculation:
        self._count += 1
        result = Calculation(**{**result.__dict__, "id": f"{CALC_PREFIX}{self._count}"})
        self._items[result.id] = result.operand()
        return result

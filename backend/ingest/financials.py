"""DART structured financials → rows for the `financials` table (ADR 0023).

DART's amount fields change meaning by statement and period (fnlttSinglAcntAll docs:
https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS003&apiId=2019020), so each line is
translated into columns that mean one thing:

    statement      DART field            → column
    IS, CIS        thstrm_amount         → three_month_amount (Q1/H1/Q3 reports only)
    IS, CIS        thstrm_add_amount     → ytd_amount (Q1/H1/Q3); thstrm_amount in an annual report
    CF, SCE        thstrm_amount         → ytd_amount (flows since the year began)
    BS             thstrm_amount         → balance (at period end)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from backend.ingest.dart_client import DartClient, Filing

FLOW_STATEMENTS = {"CF", "SCE"}
INCOME_STATEMENTS = {"IS", "CIS"}
# fs_div → our basis label, consolidated first (the task's rule: separate only as a fallback).
BASES = (("CFS", "연결"), ("OFS", "별도"))


@dataclass(frozen=True)
class FinancialLine:
    rcept_no: str
    line_no: int  # order in DART's response
    corp_code: str
    fiscal_year: int
    period: str  # Q1 | H1 | Q3 | FY
    basis: str  # 연결 | 별도
    statement: str  # BS | IS | CIS | CF | SCE
    account_id: str | None  # XBRL id; None when DART has none
    account_name: str
    account_detail: str | None  # equity column, SCE only
    three_month_amount: int | None
    ytd_amount: int | None
    balance: int | None
    currency: str


def _amount(value: str | None) -> int | None:
    """DART amounts are strings in won; blank means no figure."""
    if value is None or not value.strip():
        return None
    return int(value.replace(",", ""))


def _blank_to_none(value: str | None) -> str | None:
    """DART fills missing labels with placeholders like "-" or "-표준계정코드 미사용-"."""
    if value is None or value.strip() == "" or value.startswith("-"):
        return None
    return value


def financial_lines(filing: Filing, basis: str, items: list[dict]) -> list[FinancialLine]:
    lines = []
    for line_no, item in enumerate(items):
        statement = item["sj_div"]
        current = _amount(item.get("thstrm_amount"))
        three_month = ytd = balance = None
        if statement == "BS":
            balance = current
        elif statement in FLOW_STATEMENTS:
            ytd = current
        elif statement in INCOME_STATEMENTS:
            if filing.period == "FY":
                ytd = current
            else:
                three_month = current
                ytd = _amount(item.get("thstrm_add_amount"))
                if ytd is None and filing.period == "Q1":
                    ytd = current  # the first quarter is the year so far
        else:
            raise ValueError(f"Unknown statement type {statement!r} in {filing.rcept_no}")
        lines.append(
            FinancialLine(
                rcept_no=filing.rcept_no,
                line_no=line_no,
                corp_code=filing.corp_code,
                fiscal_year=filing.fiscal_year,
                period=filing.period,
                basis=basis,
                statement=statement,
                account_id=_blank_to_none(item.get("account_id")),
                account_name=item["account_nm"].strip(),
                account_detail=_blank_to_none(item.get("account_detail")),
                three_month_amount=three_month,
                ytd_amount=ytd,
                balance=balance,
                currency=item.get("currency") or "KRW",
            )
        )
    return lines


class FinancialsMismatch(ValueError):
    """DART's statements belong to another receipt than the filing being stored."""


def _other_receipts(items: list[dict], filing: Filing) -> set[str]:
    return {item.get("rcept_no") for item in items} - {filing.rcept_no}


def fetch_statements(client: DartClient, filing: Filing) -> tuple[str | None, list[dict]]:
    """(basis, DART lines) for one filing: consolidated, else separate, else (None, []).

    Every line names the receipt it comes from. A cached answer for an earlier version of the
    report (before a correction) is fetched again; one that still doesn't match is an error,
    so the filing fails instead of storing another version's numbers under its receipt.
    """
    for fs_div, basis in BASES:
        args = (filing.corp_code, filing.fiscal_year, filing.period, fs_div)
        items = client.financial_statements(*args)
        if items and _other_receipts(items, filing):
            items = client.financial_statements(*args, refresh=True)
            if items and (others := _other_receipts(items, filing)):
                raise FinancialsMismatch(
                    f"{filing.report_name} ({filing.rcept_no}): {fs_div} statements are from {sorted(others)}"
                )
        if items:
            return basis, items
    return None, []

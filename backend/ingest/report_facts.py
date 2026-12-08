"""DART report facts → rows for the `report_facts` table (task 6b.10d, ADR 0068, ADR 0072).

DS002 (정기보고서 주요정보) answers per regular report and DS005 (주요사항보고서 주요정보) per company and
date range; each list row names the filing it comes from (`rcept_no`). Code keeps only rows of a stored
filing and reads each into facts, one table row per fact: the key in DART's own Korean field name, the
value a number where DART prints one ("1,234" → 1234, "25.10" kept as 25.10) and the text otherwise, its
unit, and the string DART printed. A fact's natural key, (filing, item, row number, key), stays the same
on every reload of the same answer, so it can be cited (ADR 0072). Fields the mapping below doesn't name
stay only in the cached answer under `data/raw/report_facts/`.

    rows = company_fact_rows(client, company_filings)   # every fact row, company headcount included

Field names and meanings: each endpoint's detail page on DART's guide (read 2026-12-04,
`research/findings/dart-api.md`).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from backend.ingest.dart_client import DS002_ENDPOINTS

if TYPE_CHECKING:
    from collections.abc import Sequence

    from backend.ingest.dart_client import Filing

# A child of the ingest command's logger, so its lines carry the run's JSON handler and fields.
log = logging.getLogger("ingest.report_facts")


def _log(level: int, event: str, **fields: Any) -> None:
    log.log(level, event, extra={"fields": fields})


# Units: 명 people, 주 shares, 원 won, % percent, 년 years; None for text (dates stay as DART writes them).
# DS002
_EMP = (
    ("rgllbr_co", "정규직 수", "명"),
    ("rgllbr_abacpt_labrr_co", "정규직 단시간 근로자 수", "명"),
    ("cnttk_co", "계약직 수", "명"),
    ("cnttk_abacpt_labrr_co", "계약직 단시간 근로자 수", "명"),
    ("sm", "합계", "명"),
    ("avrg_cnwk_sdytrn", "평균 근속연수", "년"),
    ("fyer_salary_totamt", "연간 급여 총액", "원"),  # 급여 총액(누적) in a half-year or quarterly report
    ("jan_salary_am", "1인평균 급여액", "원"),  # 1인평균 급여액(누적) likewise
)
_HYSLR = (
    ("bsis_posesn_stock_co", "기초 소유 주식 수", "주"),
    ("bsis_posesn_stock_qota_rt", "기초 지분율", "%"),
    ("trmend_posesn_stock_co", "기말 소유 주식 수", "주"),
    ("trmend_posesn_stock_qota_rt", "기말 지분율", "%"),
)
_STOCK_TOTAL = (
    ("isu_stock_totqy", "발행할 주식의 총수", "주"),
    ("now_to_isu_stock_totqy", "현재까지 발행한 주식의 총수", "주"),
    ("now_to_dcrs_stock_totqy", "현재까지 감소한 주식의 총수", "주"),
    ("redc", "감자", "주"),
    ("profit_incnr", "이익소각", "주"),
    ("rdmstk_repy", "상환주식의 상환", "주"),
    ("etc", "기타", "주"),
    ("istc_totqy", "발행주식의 총수", "주"),
    ("tesstk_co", "자기주식수", "주"),
    ("distb_stock_co", "유통주식수", "주"),
)
_TREASURY = (
    ("bsis_qy", "기초 수량", "주"),
    ("change_qy_acqs", "취득", "주"),
    ("change_qy_dsps", "처분", "주"),
    ("change_qy_incnr", "소각", "주"),
    ("trmend_qy", "기말 수량", "주"),
)
_AUDIT = (
    ("adtor", "감사인", None),
    ("adt_opinion", "감사의견", None),
    ("adt_reprt_spcmnt_matter", "감사보고서 특기사항", None),
    ("emphs_matter", "강조사항 등", None),
    ("core_adt_matter", "핵심감사사항", None),
)
# DS005: the holdings before a decision, shared by the treasury-share items
_HOLDINGS = (
    ("aq_wtn_div_ostk", "배당가능이익 범위 내 취득 자기주식(보통주식)", "주"),
    ("aq_wtn_div_ostk_rt", "배당가능이익 범위 내 취득 자기주식 비율(보통주식)", "%"),
    ("aq_wtn_div_estk", "배당가능이익 범위 내 취득 자기주식(기타주식)", "주"),
    ("aq_wtn_div_estk_rt", "배당가능이익 범위 내 취득 자기주식 비율(기타주식)", "%"),
    ("eaq_ostk", "기타취득 자기주식(보통주식)", "주"),
    ("eaq_ostk_rt", "기타취득 자기주식 비율(보통주식)", "%"),
    ("eaq_estk", "기타취득 자기주식(기타주식)", "주"),
    ("eaq_estk_rt", "기타취득 자기주식 비율(기타주식)", "%"),
)
_BOARD = (
    ("od_a_at_t", "사외이사 참석", "명"),
    ("od_a_at_b", "사외이사 불참", "명"),
    ("adt_a_atn", "감사위원 참석여부", None),
)
_BUYBACK = (
    ("aqpln_stk_ostk", "취득예정주식(보통주식)", "주"),
    ("aqpln_stk_estk", "취득예정주식(기타주식)", "주"),
    ("aqpln_prc_ostk", "취득예정금액(보통주식)", "원"),
    ("aqpln_prc_estk", "취득예정금액(기타주식)", "원"),
    ("aqexpd_bgd", "취득예상기간 시작일", None),
    ("aqexpd_edd", "취득예상기간 종료일", None),
    ("hdexpd_bgd", "보유예상기간 시작일", None),
    ("hdexpd_edd", "보유예상기간 종료일", None),
    ("aq_pp", "취득목적", None),
    ("aq_mth", "취득방법", None),
    ("cs_iv_bk", "위탁투자중개업자", None),
    *_HOLDINGS,
    ("aq_dd", "취득결정일", None),
    *_BOARD,
    ("d1_prodlm_ostk", "1일 매수 주문수량 한도(보통주식)", "주"),
    ("d1_prodlm_estk", "1일 매수 주문수량 한도(기타주식)", "주"),
)
_TRUST = (
    ("ctr_prc", "계약금액", "원"),
    ("ctr_pd_bgd", "계약기간 시작일", None),
    ("ctr_pd_edd", "계약기간 종료일", None),
    ("ctr_pp", "계약목적", None),
    ("ctr_cns_int", "계약체결기관", None),
    ("ctr_cns_prd", "계약체결 예정일자", None),
    *_HOLDINGS,
    ("bddd", "이사회결의일(결정일)", None),
    *_BOARD,
    ("cs_iv_bk", "위탁투자중개업자", None),
)
_TRUST_END = (
    ("ctr_prc_bfcc", "계약금액(해지 전)", "원"),
    ("ctr_prc_atcc", "계약금액(해지 후)", "원"),
    ("ctr_pd_bfcc_bgd", "해지 전 계약기간 시작일", None),
    ("ctr_pd_bfcc_edd", "해지 전 계약기간 종료일", None),
    ("cc_pp", "해지목적", None),
    ("cc_int", "해지기관", None),
    ("cc_prd", "해지예정일자", None),
    ("tp_rm_atcc", "해지후 신탁재산의 반환방법", None),
    *_HOLDINGS,
    ("bddd", "이사회결의일(결정일)", None),
    *_BOARD,
)
_DISPOSAL = (
    ("dppln_stk_ostk", "처분예정주식(보통주식)", "주"),
    ("dppln_stk_estk", "처분예정주식(기타주식)", "주"),
    ("dpstk_prc_ostk", "처분 대상 주식가격(보통주식)", "원"),
    ("dpstk_prc_estk", "처분 대상 주식가격(기타주식)", "원"),
    ("dppln_prc_ostk", "처분예정금액(보통주식)", "원"),
    ("dppln_prc_estk", "처분예정금액(기타주식)", "원"),
    ("dpprpd_bgd", "처분예정기간 시작일", None),
    ("dpprpd_edd", "처분예정기간 종료일", None),
    ("dp_pp", "처분목적", None),
    ("dp_m_mkt", "시장을 통한 매도", "주"),
    ("dp_m_ovtm", "시간외대량매매", "주"),
    ("dp_m_otc", "장외처분", "주"),
    ("dp_m_etc", "기타 처분", "주"),
    ("cs_iv_bk", "위탁투자중개업자", None),
    *_HOLDINGS,
    ("dp_dd", "처분결정일", None),
    *_BOARD,
    ("d1_slodlm_ostk", "1일 매도 주문수량 한도(보통주식)", "주"),
    ("d1_slodlm_estk", "1일 매도 주문수량 한도(기타주식)", "주"),
)
_RIGHTS_ISSUE = (
    ("nstk_ostk_cnt", "신주의 수(보통주식)", "주"),
    ("nstk_estk_cnt", "신주의 수(기타주식)", "주"),
    ("fv_ps", "1주당 액면가액", "원"),
    ("bfic_tisstk_ostk", "증자전 발행주식총수(보통주식)", "주"),
    ("bfic_tisstk_estk", "증자전 발행주식총수(기타주식)", "주"),
    ("fdpp_fclt", "시설자금", "원"),
    ("fdpp_bsninh", "영업양수자금", "원"),
    ("fdpp_op", "운영자금", "원"),
    ("fdpp_dtrp", "채무상환자금", "원"),
    ("fdpp_ocsa", "타법인 증권 취득자금", "원"),
    ("fdpp_etc", "기타자금", "원"),
    ("ic_mthn", "증자방식", None),
    ("ssl_at", "공매도 해당여부", None),
    ("ssl_bgd", "공매도 시작일", None),
    ("ssl_edd", "공매도 종료일", None),
)
# Merger financials stay text: DART's page names no unit and filers differ (카카오 2026-11-05 prints 자산총계
# 2,769,273,683,101 beside 매출액 1,263,184), so a unit here would be a guess.
_MERGER = (
    ("mg_mth", "합병방법", None),
    ("mg_stn", "합병형태", None),
    ("mg_pp", "합병목적", None),
    ("mg_rt", "합병비율", None),
    ("mg_rt_bs", "합병비율 산출근거", None),
    ("exevl_atn", "외부평가 여부", None),
    ("exevl_bs_rs", "외부평가 근거 및 사유", None),
    ("exevl_intn", "외부평가기관의 명칭", None),
    ("exevl_pd", "외부평가 기간", None),
    ("exevl_op", "외부평가 의견", None),
    ("mgnstk_ostk_cnt", "합병신주(보통주식)", "주"),
    ("mgnstk_cstk_cnt", "합병신주(종류주식)", "주"),
    ("mgptncmp_cmpnm", "합병상대회사 회사명", None),
    ("mgptncmp_mbsn", "합병상대회사 주요사업", None),
    ("mgptncmp_rl_cmpn", "합병상대회사 회사와의 관계", None),
    ("rbsnfdtl_tast", "합병상대회사 최근 사업연도 자산총계", None),
    ("rbsnfdtl_tdbt", "합병상대회사 최근 사업연도 부채총계", None),
    ("rbsnfdtl_teqt", "합병상대회사 최근 사업연도 자본총계", None),
    ("rbsnfdtl_cpt", "합병상대회사 최근 사업연도 자본금", None),
    ("rbsnfdtl_sl", "합병상대회사 최근 사업연도 매출액", None),
    ("rbsnfdtl_nic", "합병상대회사 최근 사업연도 당기순이익", None),
    ("eadtat_intn", "합병상대회사 외부감사 기관명", None),
    ("eadtat_op", "합병상대회사 감사의견", None),
    ("nmgcmp_cmpnm", "신설합병회사 회사명", None),
    ("ffdtl_tast", "신설합병회사 설립시 자산총계", None),
    ("ffdtl_tdbt", "신설합병회사 설립시 부채총계", None),
    ("ffdtl_teqt", "신설합병회사 설립시 자본총계", None),
    ("ffdtl_cpt", "신설합병회사 설립시 자본금", None),
    ("ffdtl_std", "신설합병회사 설립시 재무내용 현재기준", None),
    ("nmgcmp_nbsn_rsl", "신설사업부문 최근 사업연도 매출액", None),
    ("nmgcmp_mbsn", "신설합병회사 주요사업", None),
    ("nmgcmp_rlst_atn", "신설합병회사 재상장신청 여부", None),
    ("mgsc_mgctrd", "합병계약일", None),
    ("mgsc_shddstd", "주주확정기준일", None),
    ("mgsc_shclspd_bgd", "주주명부 폐쇄기간 시작일", None),
    ("mgsc_shclspd_edd", "주주명부 폐쇄기간 종료일", None),
    ("mgsc_mgop_rcpd_bgd", "합병반대의사통지 접수기간 시작일", None),
    ("mgsc_mgop_rcpd_edd", "합병반대의사통지 접수기간 종료일", None),
    ("mgsc_gmtsck_prd", "주주총회예정일자", None),
    ("mgsc_aprskh_expd_bgd", "주식매수청구권 행사기간 시작일", None),
    ("mgsc_aprskh_expd_edd", "주식매수청구권 행사기간 종료일", None),
    ("mgsc_osprpd_bgd", "구주권 제출기간 시작일", None),
    ("mgsc_osprpd_edd", "구주권 제출기간 종료일", None),
    ("mgsc_trspprpd_bgd", "매매거래 정지예정기간 시작일", None),
    ("mgsc_trspprpd_edd", "매매거래 정지예정기간 종료일", None),
    ("mgsc_cdobprpd_bgd", "채권자이의 제출기간 시작일", None),
    ("mgsc_cdobprpd_edd", "채권자이의 제출기간 종료일", None),
    ("mgsc_mgdt", "합병기일", None),
    ("mgsc_ergmd", "종료보고 총회일", None),
    ("mgsc_mgrgsprd", "합병등기예정일자", None),
    ("mgsc_nstkdlprd", "신주권교부예정일", None),
    ("mgsc_nstklstprd", "신주의 상장예정일", None),
    ("otcpr_bdlst_sf_atn", "타법인의 우회상장 요건 충족여부", None),
    ("aprskh_pym_plpd_mth", "주식매수청구권 지급예정시기, 지급방법", None),
    ("aprskh_ctref", "주식매수청구권 계약에 미치는 효력", None),
    ("popt_ctr_atn", "풋옵션 등 계약 체결여부", None),
    ("popt_ctr_cn", "풋옵션 등 계약내용", None),
    ("rs_sm_atn", "증권신고서 제출대상 여부", None),
    ("ex_sm_r", "증권신고서 제출 면제 사유", None),
    ("bdlst_atn", "우회상장 해당 여부", None),
    ("aprskh_plnprc", "주식매수청구권 매수예정가격", None),
    ("bddd", "이사회결의일", None),
    *_BOARD,
)

FIELDS: dict[str, tuple[tuple[str, str, str | None], ...]] = {
    "empSttus": _EMP,
    "hyslrSttus": _HYSLR,
    "alotMatter": (),  # three periods per row, the unit in its label: read by `_dividend`
    "stockTotqySttus": _STOCK_TOTAL,
    "tesstkAcqsDspsSttus": _TREASURY,
    "accnutAdtorNmNdAdtOpinion": _AUDIT,
    "tsstkAqDecsn": _BUYBACK,
    "tsstkAqTrctrCnsDecsn": _TRUST,
    "tsstkAqTrctrCcDecsn": _TRUST_END,
    "tsstkDpDecsn": _DISPOSAL,
    "piicDecsn": _RIGHTS_ISSUE,
    "cmpMgDecsn": _MERGER,
}
EVENT_LABELS = {
    "tsstkAqDecsn": "자기주식 취득 결정",
    "tsstkAqTrctrCnsDecsn": "자기주식취득 신탁계약 체결 결정",
    "tsstkAqTrctrCcDecsn": "자기주식취득 신탁계약 해지 결정",
    "tsstkDpDecsn": "자기주식 처분 결정",
    "piicDecsn": "유상증자 결정",
    "cmpMgDecsn": "회사합병 결정",
}

# Dividend rows give three periods; in a half-year or quarterly report the first is the year to date.
_DIVIDEND_KEYS = {
    "FY": ("당기", "전기", "전전기"),
    "H1": ("당반기(누적)", "전기", "전전기"),
    "Q1": ("당분기(누적)", "전기", "전전기"),
    "Q3": ("당분기(누적)", "전기", "전전기"),
}
_DIVIDEND_FIELDS = ("thstrm", "frmtrm", "lwfr")
_UNIT_IN_LABEL = re.compile(r"\(([^()]+)\)\s*$")
_NUMBER = re.compile(r"-?\d{1,3}(?:,\d{3})*(?:\.\d+)?|-?\d+(?:\.\d+)?")
# Units a fact may carry (the table checks the same list); a number with another unit is kept as text.
UNITS = frozenset({"명", "주", "원", "천원", "백만원", "억원", "%", "년"})
# Employee-table divisions that print the company's own total beside the parts, spaces removed.
TOTAL_BUCKETS = frozenset({"성별합계", "합계", "총계", "계", "소계", "전체", "전사합계"})
SEXES = frozenset({"남", "여"})
HEADCOUNT_KEY = "합계"
_COUNT_FIELDS = ("rgllbr_co", "rgllbr_abacpt_labrr_co", "cnttk_co", "cnttk_abacpt_labrr_co", "sm")


def field_name(item: str, key: str, *, derived: bool = False) -> str:
    """The DART field a stored key was read from (task 6b.10e: a fact's source id names it, so the id is
    short and holds no Korean). A renamed key names its field: a dividend's 당기 / 당반기(누적) /
    당분기(누적) is `thstrm`, a year-to-date pay figure its annual field, the derived headcount `sm`."""
    if derived:
        return "sm"
    if item == "alotMatter":
        for keys in _DIVIDEND_KEYS.values():
            if key in keys:
                return _DIVIDEND_FIELDS[keys.index(key)]
        raise KeyError(f"no dividend field for {key!r}")
    original = {v: k for k, v in _YEAR_TO_DATE_KEYS.items()}.get(key, key)
    for name, mapped, _ in FIELDS[item]:
        if mapped == original:
            return name
    raise KeyError(f"no {item} field for {key!r}")


@dataclass(frozen=True)
class FactRow:
    """One row of DART's answer for a stored filing (or code's derived headcount), with its facts:
    each `{key, value, unit, printed}`, `value` a `Decimal` when `unit` is set, else text."""

    rcept_no: str
    corp_code: str
    fiscal_year: int | None  # DS002: the filing's; DS005: None
    period: str | None
    item: str
    row_no: int  # the row's place among this filing's rows in DART's answer; 0 for a derived row
    base_date: str | None  # DS002: DART's stlm_dt
    filing_date: str | None  # DS005: the event filing's date
    label: str
    facts: tuple[tuple[tuple[str, Any], ...], ...]  # each fact as sorted (name, value) pairs
    derived: bool = False

    def fact_dicts(self) -> list[dict[str, Any]]:
        return [dict(f) for f in self.facts]


def _fact(key: str, value: Any, unit: str | None, printed: str | None) -> tuple[tuple[str, Any], ...]:
    return tuple(sorted({"key": key, "value": value, "unit": unit, "printed": printed}.items()))


def _blank(value: Any) -> bool:
    return value is None or not str(value).strip() or str(value).strip() == "-"


def number(value: Any) -> Decimal | None:
    """A number as DART prints it ("1,234", "25.10", "-1,500"), digits and scale kept; None for a
    blank or for text."""
    if _blank(value):
        return None
    text = str(value).strip()
    return Decimal(text.replace(",", "")) if _NUMBER.fullmatch(text) else None


def _text(value: Any) -> str | None:
    return None if _blank(value) else " ".join(str(value).split())


def _read(key: str, raw: Any, unit: str | None, notes: list[str]) -> tuple | None:
    """One field read: a number with its unit, or text (a note printed in a number column is kept as
    text and counted in `notes`)."""
    if _blank(raw):
        return None
    printed = str(raw).strip()
    if unit:
        value = number(raw)
        if value is not None:
            return _fact(key, value, unit, printed)
        notes.append(key)
    return _fact(key, _text(raw), None, printed)


# In a half-year or quarterly report DART's pay figures run from the start of the year (현대자동차 H1 2026:
# 46,000,000 a head against 132,000,000 for FY2025), so their keys say so.
_YEAR_TO_DATE_KEYS = {"연간 급여 총액": "급여 총액(누적)", "1인평균 급여액": "1인평균 급여액(누적)"}


def _facts(
    row: dict, fields: Sequence[tuple[str, str, str | None]], notes: list[str], period: str | None = None
) -> list[tuple]:
    rename = _YEAR_TO_DATE_KEYS if period not in (None, "FY") else {}
    return [
        f
        for name, key, unit in fields
        if (f := _read(rename.get(key, key), row.get(name), unit, notes)) is not None
    ]


def _dividend(row: dict, period: str, notes: list[str]) -> list[tuple]:
    found = _UNIT_IN_LABEL.search(row.get("se") or "")
    unit = found.group(1) if found and found.group(1) in UNITS else None
    keys = _DIVIDEND_KEYS[period]
    return [
        f
        for name, key in zip(_DIVIDEND_FIELDS, keys, strict=True)
        if (f := _read(key, row.get(name), unit, notes))
    ]


def _with_kind(label: str, row: dict) -> str:
    kind = _text(row.get("stock_knd"))
    return f"{label} · {kind}" if kind else label


def _label(item: str, row: dict) -> str:
    if item in EVENT_LABELS:
        return EVENT_LABELS[item]
    if item == "empSttus":
        return " · ".join(x for x in (_text(row.get("fo_bbm")), _text(row.get("sexdstn"))) if x) or "직원"
    if item == "hyslrSttus":
        name, relate = _text(row.get("nm")) or "-", _text(row.get("relate"))
        return _with_kind(f"{name} ({relate})" if relate else name, row)
    if item == "alotMatter":
        return _with_kind(_text(row.get("se")) or "배당", row)
    if item == "stockTotqySttus":
        return _text(row.get("se")) or "주식의 총수"
    if item == "tesstkAcqsDspsSttus":
        how = " / ".join(x for x in (_text(row.get(f"acqs_mth{i}")) for i in (1, 2, 3)) if x)
        return _with_kind(how or "자기주식", row)
    return _text(row.get("bsns_year")) or "감사의견"  # accnutAdtorNmNdAdtOpinion


def own_rows(filing: Filing, rows: Sequence[dict]) -> list[dict]:
    """The rows of DART's answer that come from `filing`, in DART's order."""
    return [r for r in rows if r.get("rcept_no") == filing.rcept_no]


def fact_rows(filing: Filing, item: str, rows: Sequence[dict]) -> list[FactRow]:
    """DART's rows for `filing` read into facts. Rows of another filing are left out (DART serves its
    own latest version of a report; `company_fact_rows` asks again when that is all it got), and so is
    a row with no fact in it. A row number is the row's place among the filing's own rows, so it doesn't
    move when DART's answer holds other filings too. Repeated labels get " (2)", " (3)"."""
    if item not in FIELDS:
        raise ValueError(f"no mapping for {item!r}")
    ds002 = item in DS002_ENDPOINTS
    out: list[FactRow] = []
    seen: dict[str, int] = {}
    notes: list[str] = []
    for n, row in enumerate(own_rows(filing, rows)):
        facts = (
            _dividend(row, filing.period or "FY", notes)
            if item == "alotMatter"
            else _facts(row, FIELDS[item], notes, filing.period)
        )
        if not facts:
            continue
        base = _text(row.get("stlm_dt")) if ds002 else None
        if ds002 and base is None:
            raise ValueError(f"{item} row {n} of {filing.rcept_no} has no base date (stlm_dt)")
        label = _label(item, row)
        seen[label] = seen.get(label, 0) + 1
        out.append(
            FactRow(
                rcept_no=filing.rcept_no,
                corp_code=filing.corp_code,
                fiscal_year=filing.fiscal_year if ds002 else None,
                period=filing.period if ds002 else None,
                item=item,
                row_no=n,
                base_date=base,
                filing_date=None if ds002 else filing.filing_date,
                label=label if seen[label] == 1 else f"{label} ({seen[label]})",
                facts=tuple(facts),
            )
        )
    if notes:
        _log(
            logging.INFO,
            "report_fact_notes_as_text",
            rcept_no=filing.rcept_no,
            item=item,
            fields=sorted(set(notes)),
        )
    return out


def company_headcount(filing: Filing, rows: Sequence[dict]) -> FactRow | None:
    """The company's headcount from DART's employee rows for `filing` (ADR 0068, refined by ADR
    0072), or None.

    Judged on every row DART gave for the filing, not only the rows kept: each must be 남 or 여 with a
    count (a row with "-" in every count is 0: 에코프로비엠 prints its female operations staff so), and
    a 사업부문 × 성별 pair may not repeat. Rows under a total bucket (성별합계) are the company's printed
    total, used only when, for each sex, the other rows add up to it. With no total
    bucket the rows are summed, unless one division is, sex by sex, the sum of two or more others (a total
    or subtotal under a name code doesn't know, `_has_subtotal`). Anything else gives no total.
    """
    own = own_rows(filing, rows)
    if not own or all(_blank(r.get("sm")) for r in own):
        return None  # a report with no employee table (most quarterly reports)
    parts: dict[tuple[str, str], Decimal] = {}
    totals: dict[str, Decimal] = {}
    for r in own:
        division = "".join((r.get("fo_bbm") or "").split())
        sex, count = _text(r.get("sexdstn")), number(r.get("sm"))
        if count is None and all(_blank(r.get(f)) for f in _COUNT_FIELDS):
            count = Decimal(0)  # a division with no one of this sex: DART prints "-" in every count
        if sex not in SEXES or count is None or count != count.to_integral_value():
            return None
        if division in TOTAL_BUCKETS:
            if sex in totals:
                return None
            totals[sex] = count
        elif (division, sex) in parts:
            return None
        else:
            parts[(division, sex)] = count
    by_sex: dict[str, Decimal] = {}
    for (_, sex), count in parts.items():
        by_sex[sex] = by_sex.get(sex, Decimal(0)) + count
    if totals:
        if parts and by_sex != totals:
            return None
        count, how = (
            sum(totals.values()),
            "성별합계 행의 합, 사업부문 합계와 일치" if parts else "성별합계 행의 합",
        )
    else:
        if _has_subtotal(parts):
            return None  # a division that is the sum of others: a total under a name code doesn't know
        count, how = sum(by_sex.values()), f"사업부문·성별 {len(parts)}행의 합계"
    return FactRow(
        rcept_no=filing.rcept_no,
        corp_code=filing.corp_code,
        fiscal_year=filing.fiscal_year,
        period=filing.period,
        item="empSttus",
        row_no=0,
        base_date=_text(own[0].get("stlm_dt")),
        filing_date=None,
        label=f"회사 전체 ({how}, 코드 계산)",
        facts=(_fact(HEADCOUNT_KEY, count, "명", None),),
        derived=True,
    )


MAX_SUBTOTAL_DIVISIONS = 14  # past this, a table is refused rather than searched for subtotals


def _has_subtotal(parts: dict[tuple[str, str], Decimal]) -> bool:
    """True when some division's count, for each sex it has a row for, equals the same-sex sum of two or
    more other divisions: a total or subtotal under a name not in TOTAL_BUCKETS ("A+B소계", "모든 직원").
    Two identical divisions are not each other's total (a sum needs two). Too many divisions to search
    counts as true: a wrong company total is worse than none."""
    from itertools import combinations

    divisions = sorted({d for d, _ in parts})
    if len(divisions) > MAX_SUBTOTAL_DIVISIONS:
        return True
    for d in divisions:
        mine = {sex: c for (dd, sex), c in parts.items() if dd == d}
        others = [o for o in divisions if o != d]
        for size in range(2, len(others) + 1):
            for group in combinations(others, size):
                if all(sum(parts.get((o, sex), Decimal(0)) for o in group) == c for sex, c in mine.items()):
                    return True
    return False


def company_fact_rows(client: Any, filings: Sequence[Filing]) -> list[FactRow]:
    """Every fact row for one company's stored filings: each DS002 item of each regular report (with
    the company headcount where ADR 0072 allows one), then each DS005 item over the company's event
    window (`corpus.event_window_start`, or its oldest stored event filing if older) up to its latest
    stored event filing, keeping only rows of stored filings.

    A cached DS002 answer that names another version of the report (a correction filed since) is asked
    for again once; if DART still names another version, the filing gets no facts for that item and
    the mismatch is logged."""
    from datetime import date

    from backend.ingest.corpus import event_window_start
    from backend.ingest.dart_client import DS005_ENDPOINTS

    out: list[FactRow] = []
    regular = [f for f in filings if f.period]
    for f in regular:
        found = 0
        for item in sorted(DS002_ENDPOINTS):
            rows = client.report_items(item, f.corp_code, f.fiscal_year, f.period)
            if rows and not own_rows(f, rows):
                rows = client.report_items(item, f.corp_code, f.fiscal_year, f.period, refresh=True)
                if rows and not own_rows(f, rows):
                    _log(
                        logging.WARNING,
                        "report_facts_other_version",
                        rcept_no=f.rcept_no,
                        item=item,
                        dart_rcept_no=rows[0].get("rcept_no"),
                    )
            kept = fact_rows(f, item, rows)
            found += len(kept)
            out.extend(kept)
            if item == "empSttus":
                total = company_headcount(f, rows)
                if total is not None:
                    out.append(total)
                elif any(not _blank(r.get("sm")) for r in own_rows(f, rows)):
                    _log(logging.WARNING, "company_headcount_refused", rcept_no=f.rcept_no)
        if not found:  # DART may not have published it yet; its "no data" answers stay cached
            _log(logging.WARNING, "report_facts_none_for_filing", rcept_no=f.rcept_no)
    events = {f.rcept_no: f for f in filings if not f.period}
    if events:
        dates = [date.fromisoformat(f.filing_date) for f in events.values()]
        begin = min([*dates, event_window_start(regular)]) if regular else min(dates)
        corp = next(iter(events.values())).corp_code
        answered: set[str] = set()
        for item in sorted(DS005_ENDPOINTS):
            items = client.event_items(item, corp, begin, max(dates))
            unstored = sum(1 for r in items if r.get("rcept_no") not in events)
            if unstored:
                _log(logging.INFO, "event_rows_of_unstored_filings", corp_code=corp, item=item, rows=unstored)
            for rcept_no in sorted({r.get("rcept_no") for r in items} & events.keys()):
                answered.add(rcept_no)
                out.extend(fact_rows(events[rcept_no], item, items))
        for rcept_no in sorted(events.keys() - answered):
            # an event type outside DS005's six, a correction of an event first filed before the window,
            # or data DART hasn't published: the filing's text is still searched
            _log(
                logging.INFO,
                "event_facts_none_for_filing",
                rcept_no=rcept_no,
                event_type=events[rcept_no].event_type,
            )
    return out


def load(conn: Any, client: Any, corp_codes: Sequence[str] | None = None) -> tuple[dict[str, int], list[str]]:
    """Fetch (or read from the cache) and store the report facts of every stored filing of these
    companies (default: all), one transaction per company. A company that fails is logged and
    skipped, so the rest still load. Returns the facts written per item and the companies that failed."""
    from collections import Counter, defaultdict

    from backend.ingest import store

    by_company: dict[str, list[Filing]] = defaultdict(list)
    for f in store.stored_filings(conn):
        if corp_codes is None or f.corp_code in corp_codes:
            by_company[f.corp_code].append(f)
    written: Counter[str] = Counter()
    failed: list[str] = []
    for corp, filings in sorted(by_company.items()):
        try:
            rows = company_fact_rows(client, filings)
            store.replace_report_facts(conn, [f.rcept_no for f in filings], rows)
        except Exception as exc:
            failed.append(corp)
            _log(
                logging.ERROR,
                "report_facts_failed",
                corp_code=corp,
                error_type=type(exc).__name__,
                error=str(exc)[:500],
            )
            continue
        for r in rows:
            written[r.item] += len(r.facts)
        _log(logging.INFO, "report_facts_stored", corp_code=corp, filings=len(filings), rows=len(rows))
    return dict(written), failed


def main(argv: Sequence[str]) -> int:
    """`uv run python -m backend.ingest.report_facts [stock_code ...]`: refill the stored filings'
    report facts (default: every stored company); DART answers come from `data/raw/report_facts/`."""
    import sys
    import uuid

    from backend.ingest import store
    from backend.ingest.__main__ import JsonFormatter
    from backend.ingest.dart_client import DartClient

    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter(run_id=uuid.uuid4().hex[:12], entry_point="report_facts"))
    logging.getLogger("ingest").addHandler(handler)
    logging.getLogger("ingest").setLevel(logging.INFO)
    client = DartClient()
    corps = [client.find_company_by_stock_code(code).corp_code for code in argv] or None
    with store.connect() as conn:
        written, failed = load(conn, client, corps)
    print(f"report facts written: {sum(written.values())} {written}; failed: {failed}")
    print(f"DART calls: {client.calls_made}")
    return 1 if failed else 0


if __name__ == "__main__":
    import sys

    sys.exit(main(sys.argv[1:]))

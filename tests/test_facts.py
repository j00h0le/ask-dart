"""get_facts (task 6a.15, ADR 0037 stage A): XBRL notes facts found by label, cited through the note
table cell that shows them, or loosely by the notes section when no cell clearly does."""

from __future__ import annotations

import io
import zipfile
from decimal import Decimal

import pytest

from backend.agent.facts import (
    Filing,
    NoteChunk,
    get_facts,
    notes_section,
    parse_filing,
    search_text,
)

R = "20260318000001"
STD = "http://www.xbrl.org/2003/role/label"
BASIS = "ifrs-full:ConsolidatedAndSeparateFinancialStatementsAxis"


def context(
    cid: str, period: str, basis: str | None = "ifrs-full:ConsolidatedMember", member: str = ""
) -> str:
    if period.count("/") == 1:
        start, end = period.split("/")
        p = f"<xbrli:startDate>{start}</xbrli:startDate><xbrli:endDate>{end}</xbrli:endDate>"
    else:
        p = f"<xbrli:instant>{period}</xbrli:instant>"
    dims = ""
    if basis:
        dims += f'<xbrldi:explicitMember dimension="{BASIS}">{basis}</xbrldi:explicitMember>'
    if member:
        dims += f'<xbrldi:explicitMember dimension="ifrs-full:SegmentsAxis">{member}</xbrldi:explicitMember>'
    scenario = f"<xbrli:scenario>{dims}</xbrli:scenario>" if dims else ""
    return (
        f'<xbrli:context id="{cid}"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier>'
        f"</xbrli:entity><xbrli:period>{p}</xbrli:period>{scenario}</xbrli:context>"
    )


def xbrl_zip(facts: list[tuple[str, str, str, str]], contexts: list[str], labels: dict[str, str],
             notes: list[str], statements: list[str] = ()) -> bytes:  # fmt: skip
    """A ZIP shaped like DART's: instance, Korean labels, presentation (notes roles D8…)."""
    body = "".join(contexts) + "".join(
        f'<{c} contextRef="{ctx}" unitRef="{unit}" decimals="-3">{value}</{c}>'
        for c, ctx, unit, value in facts
    )
    instance = (
        '<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:xbrldi="http://xbrl.org/2006/xbrldi"'
        ' xmlns:ifrs-full="http://xbrl.ifrs.org/taxonomy/ifrs-full" xmlns:dart="http://dart.fss.or.kr/dart"'
        ' xmlns:entity001="http://dart.fss.or.kr/entity001">' + body + "</xbrli:xbrl>"
    )
    head = (
        '<link:linkbase xmlns:link="http://www.xbrl.org/2003/linkbase"'
        ' xmlns:xlink="http://www.w3.org/1999/xlink">'
    )
    locs = "".join(
        f'<link:loc xlink:label="l{i}" xlink:href="x.xsd#{c}"/>'
        f'<link:label xlink:label="t{i}" xlink:role="{STD}">{text}</link:label>'
        f'<link:labelArc xlink:from="l{i}" xlink:to="t{i}"/>'
        for i, (c, text) in enumerate(labels.items())
    )
    lab = head + f"<link:labelLink>{locs}</link:labelLink></link:linkbase>"

    def pre_link(role: str, concepts: list[str]) -> str:
        inner = "".join(
            f'<link:loc xlink:label="p{i}" xlink:href="x.xsd#{c}"/>' for i, c in enumerate(concepts)
        )
        return f'<link:presentationLink xlink:role="http://dart/role-{role}">{inner}</link:presentationLink>'

    pre = head + pre_link("D822100", notes) + pre_link("D210000", list(statements)) + "</link:linkbase>"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("entity_2025-12-31.xbrl", instance)
        z.writestr("entity_2025-12-31_lab-ko.xml", lab)
        z.writestr("entity_2025-12-31_pre.xml", pre)
    return out.getvalue()


LABELS = {
    "ifrs-full_RawMaterials": "유동원재료",
    "ifrs-full_CurrentLeaseLiabilities": "유동 리스부채",
    "dart_AverageEffectiveTaxRate": "평균유효세율",
    "ifrs-full_Revenue": "수익(매출액)",
    "ifrs-full_NorthAmericaMember": "북미",
    "entity001_Odd": "기타 이상한 항목",
    "dart_Emissions": "무상할당받은 배출권수량",
    "ifrs-full_TreasuryShares": "자기주식수",
}
NOTES = ["ifrs-full_RawMaterials", "ifrs-full_CurrentLeaseLiabilities", "dart_AverageEffectiveTaxRate",
         "ifrs-full_Revenue", "entity001_Odd", "dart_Emissions", "ifrs-full_TreasuryShares"]  # fmt: skip
CONTEXTS = [
    context("now", "2025-12-31"),
    context("prior", "2024-12-31"),
    context("year", "2025-01-01/2025-12-31"),
    context("sep", "2025-12-31", basis="ifrs-full:SeparateMember"),
    context("na", "2025-01-01/2025-12-31", member="ifrs-full:NorthAmericaMember"),
]
FACTS = [
    ("ifrs-full:RawMaterials", "now", "KRW", "41234567000"),
    ("ifrs-full:RawMaterials", "prior", "KRW", "80000000000"),
    ("ifrs-full:CurrentLeaseLiabilities", "sep", "KRW", "7777000000"),
    ("dart:AverageEffectiveTaxRate", "year", "PURE", "0.2457"),
    ("ifrs-full:Revenue", "na", "KRW", "512345000000"),
    ("entity001:Odd", "now", "KRW", "0"),
    ("entity001:Odd", "year", "USD", "5000"),
    ("dart:Emissions", "now", "PURE", "3064300"),
    ("ifrs-full:TreasuryShares", "now", "SHARES", "1200000"),
]


@pytest.fixture
def xbrl(tmp_path):
    (tmp_path / f"{R}.zip").write_bytes(xbrl_zip(FACTS, CONTEXTS, LABELS, NOTES))
    parse_filing.cache_clear()
    return tmp_path


def table(caption: str, rows: list[str], unit_line: str = "(단위 : 천원)") -> str:
    return "\n".join([f"{caption} {unit_line}", "", "|  |  | 공시금액 |", "| --- | --- | --- |", *rows])


INVENTORY = table("재고자산의 내역 당기", ["| 원재료 | 원재료 | 41,234,567 |", "| 제품 | 제품 | 12,000 |"])
INVENTORY_PRIOR = table("재고자산의 내역 전기", ["| 원재료 | 원재료 | 80,000,000 |"])
TAX = table("법인세비용 조정 당기", ["| 평균유효세율 | 평균유효세율 | 0.2457 |"])
SEGMENTS = table("지역별 매출", ["| 북미 | 매출액 | 512,345 |"], unit_line="(단위 : 백만원)")
CONSOLIDATED = ("III. 재무에 관한 사항", "3. 연결재무제표 주석")
SEPARATE = ("III. 재무에 관한 사항", "5. 재무제표 주석")


def chunks(*items: tuple[int, str, str, tuple[str, ...]]) -> list[NoteChunk]:
    return [NoteChunk(i, path, None, basis, content) for i, content, basis, path in items]


def run(xbrl, queries, *, period="2025FY", basis="연결", notes=(), k=5, filing=True):
    found = Filing(R, "사업보고서 (2025.12)") if filing else None
    return get_facts(
        None,
        "00000001",
        period,
        queries,
        basis,
        k=k,
        cache=xbrl,
        find_filing=lambda *a: found,
        load_chunks=lambda conn, rcept_no: list(notes),
    )


# ---- reading the filing ----------------------------------------------------------


def test_only_numeric_nonzero_notes_facts_in_won_shares_eps_or_ratios_are_read(xbrl):
    filing = parse_filing(str(xbrl / f"{R}.zip"))
    kept = {(f.concept, f.unit) for f in filing.facts}
    assert ("entity001:Odd", "KRW") not in kept  # zero: can't be cited by value
    assert ("entity001:Odd", "USD") not in kept  # foreign currency: tables state its unit loosely
    assert ("dart:Emissions", "PURE") not in kept  # PURE that isn't a ratio (율): a count, here tonnes
    assert ("ifrs-full:RawMaterials", "KRW") in kept
    assert filing.has_notes


def test_a_statement_only_filing_has_no_notes(tmp_path):
    (tmp_path / f"{R}.zip").write_bytes(
        xbrl_zip(FACTS[:1], CONTEXTS, LABELS, notes=[], statements=["ifrs-full_RawMaterials"])
    )
    parse_filing.cache_clear()
    out = run(tmp_path, ["원재료"])
    assert out.facts == ()
    assert [m.reason for m in out.missing] == ["no_notes"]


def test_search_text_is_the_concept_label_and_breakdown_labels_without_the_component_tag():
    assert search_text("평균유효세율 공시금액 [구성요소]", ("북미",)) == "평균유효세율 공시금액 북미"


# ---- finding ----------------------------------------------------------------------


def test_the_current_periods_fact_is_found_by_its_label_and_cited_through_its_cell(xbrl):
    out = run(xbrl, ["삼양식품 재고자산 원재료"], notes=chunks((40, INVENTORY, "연결", CONSOLIDATED)))
    top = out.facts[0]
    assert top.label == "유동원재료" and top.period == "2025FY" and top.kind == "balance"
    assert (top.value, top.unit) == (Decimal(41234567000), "원")
    c = top.citation
    assert c.mapped and c.source_id == f"{R}#40:r0c1"
    assert (c.row_label, c.shown_value, c.table_unit) == ("원재료", Decimal(41234567), "천원")
    assert c.section_path == CONSOLIDATED


def test_prior_period_facts_are_left_out(xbrl):
    out = run(xbrl, ["원재료"], notes=chunks((40, INVENTORY, "연결", CONSOLIDATED)))
    assert Decimal(80000000000) not in {f.value for f in out.facts}


def test_a_table_captioned_for_the_prior_period_cannot_cite_a_current_fact(xbrl):
    prior_only = table("재고자산 전기", ["| 원재료 | 원재료 | 41,234,567 |"])
    out = run(xbrl, ["원재료"], notes=chunks((41, prior_only, "연결", CONSOLIDATED)))
    raw = next(f for f in out.facts if f.label == "유동원재료")
    assert not raw.citation.mapped and raw.citation.reason == "no_match"


def test_the_basis_asked_filters_facts(xbrl):
    out = run(xbrl, ["리스부채 유동"], basis="별도", notes=chunks((9, INVENTORY, "별도", SEPARATE)))
    assert [f.label for f in out.facts] == ["유동 리스부채"]
    assert "원재료" not in " ".join(f.label for f in out.facts)


def test_a_fact_no_query_word_touches_is_not_returned(xbrl):
    out = run(xbrl, ["배당금 지급"])
    assert out.facts == ()
    assert [m.reason for m in out.missing] == ["no_match"]


def test_at_most_k_facts_best_first(xbrl):
    out = run(xbrl, ["원재료 리스부채 유효세율 매출액"], basis=None, k=2)
    assert len(out.facts) == 2


def test_a_breakdown_label_is_searched_too(xbrl):
    out = run(xbrl, ["매출액 북미"], notes=chunks((70, SEGMENTS, "연결", CONSOLIDATED)))
    na = out.facts[0]
    assert na.members == ("북미",) and na.kind == "ytd"
    assert na.citation.mapped and na.citation.table_unit == "백만원"


def test_ratios_show_as_percent_and_need_label_agreement(xbrl):
    out = run(xbrl, ["유효세율"], notes=chunks((226, TAX, "연결", CONSOLIDATED)))
    tax = out.facts[0]
    assert (tax.value, tax.unit) == (Decimal("24.57"), "%")
    assert tax.citation.mapped and tax.citation.row_label == "평균유효세율"


def test_a_small_value_whose_labels_disagree_is_cited_loosely(xbrl):
    other = table("기타 비율 당기", ["| 부채비율 | 부채비율 | 0.2457 |"])
    out = run(xbrl, ["유효세율"], notes=chunks((5, other, "연결", CONSOLIDATED)))
    tax = out.facts[0]
    assert not tax.citation.mapped and tax.citation.reason == "small_value_unconfirmed"


def test_two_tables_showing_a_value_are_told_apart_by_labels(xbrl):
    twin = table("담보 제공 자산 당기", ["| 토지 | 토지 | 41,234,567 |"])
    out = run(
        xbrl, ["원재료"], notes=chunks((5, twin, "연결", CONSOLIDATED), (40, INVENTORY, "연결", CONSOLIDATED))
    )
    assert out.facts[0].citation.source_id == f"{R}#40:r0c1"


def test_two_cells_no_label_tells_apart_fall_back(xbrl):
    a = table("내역 당기", ["| 가 | 가 | 41,234,567 |"])
    b = table("명세 당기", ["| 나 | 나 | 41,234,567 |"])
    out = run(xbrl, ["원재료"], notes=chunks((5, a, "연결", CONSOLIDATED), (6, b, "연결", CONSOLIDATED)))
    c = out.facts[0].citation
    assert not c.mapped and c.reason == "no_clear_winner"


def test_a_loose_citation_names_the_notes_section_for_its_basis_and_an_id_of_its_own(xbrl):
    out = run(xbrl, ["원재료"], notes=chunks((40, INVENTORY_PRIOR, "연결", CONSOLIDATED)))
    c = out.facts[0].citation
    assert not c.mapped
    assert c.section_path == CONSOLIDATED
    assert c.source_id.startswith(f"{R}#xbrl")


def test_notes_section_falls_back_to_the_standard_numbering():
    assert notes_section([], "별도") == SEPARATE
    assert notes_section([], "연결") == CONSOLIDATED


def test_a_lone_large_match_whose_labels_share_nothing_is_cited_loosely(xbrl):
    loan = table("대출약정 당기", ["| 일반대출 | 약정 금액 | 41,234,567 |"])
    out = run(xbrl, ["원재료"], notes=chunks((5, loan, "연결", CONSOLIDATED)))
    c = out.facts[0].citation
    assert not c.mapped and c.reason == "labels_disagree"


def test_a_table_with_no_unit_needs_its_labels_to_agree(xbrl):
    bare = "재고자산 당기\n\n|  |  | 공시금액 |\n| --- | --- | --- |\n| 원재료 | 원재료 | 41,234,567 |"
    out = run(xbrl, ["원재료"], notes=chunks((7, bare, "연결", CONSOLIDATED)))
    c = out.facts[0].citation
    assert c.mapped and c.table_unit == "천원"
    other = "담보 당기\n\n|  |  | 공시금액 |\n| --- | --- | --- |\n| 토지 | 토지 | 41,234,567 |"
    out = run(xbrl, ["원재료"], notes=chunks((7, other, "연결", CONSOLIDATED)))
    assert out.facts[0].citation.reason == "small_value_unconfirmed"


def test_a_prior_period_column_never_cites_a_current_fact(xbrl):
    both = (
        "재고자산 (단위 : 천원)\n\n| 구분 | 당기 | 전기 |\n| --- | --- | --- |\n| 원재료 | 1 | 41,234,567 |"
    )
    out = run(xbrl, ["원재료"], notes=chunks((8, both, "연결", CONSOLIDATED)))
    assert out.facts[0].citation.reason == "no_match"
    now = "재고자산 (단위 : 천원)\n\n| 구분 | 당기 | 전기 |\n| --- | --- | --- |\n| 원재료 | 41,234,567 | 1 |"
    c = run(xbrl, ["원재료"], notes=chunks((8, now, "연결", CONSOLIDATED))).facts[0].citation
    assert c.source_id == f"{R}#8:r0c0" and c.column_label == "당기"


def test_cell_ids_count_rows_as_the_figure_map_does():
    from backend.agent.figure_map import parse_table

    content = (
        "손익 (단위 : 천원)\n\n| 구분 | 당기 | 당기 |\n| --- | --- | --- |\n"
        "| | 3개월 | 누적 |\n| 매출 | 5,000 | 41,234,567 |"
    )
    from backend.agent.facts import _cells

    _, cells = _cells(NoteChunk(3, CONSOLIDATED, "천원", "연결", content))
    cell = next(c for c in cells if c.number == 41234567)
    table = parse_table(content)
    assert table.rows[cell.row_index].values[cell.column_index] == cell.number
    assert (cell.row_index, cell.column_index, cell.column_label) == (0, 1, "당기 누적")


def test_shares_are_never_matched_in_a_table_scaled_to_thousands(xbrl):
    money = table("자본금 당기", ["| 자기주식수 | 자기주식수 | 1,200,000 |"])
    out = run(xbrl, ["자기주식수"], notes=chunks((9, money, "연결", CONSOLIDATED)))
    shares = next(f for f in out.facts if f.unit == "주")
    assert shares.citation.reason == "no_match"
    counted = table("자기주식 당기", ["| 자기주식수 | 자기주식수 | 1,200,000 |"], unit_line="(단위 : 주)")
    out = run(xbrl, ["자기주식수"], notes=chunks((9, counted, "연결", CONSOLIDATED)))
    assert next(f for f in out.facts if f.unit == "주").citation.mapped


def test_a_prior_column_named_by_its_ordinal_or_a_prior_row_never_cites(xbrl):
    head = "재고자산 (단위 : 천원)\n\n"
    by_ordinal = head + "| 구분 | 제 57 기 | 제 56 기 |\n| --- | --- | --- |\n| 원재료 | 1 | 41,234,567 |"
    out = run(xbrl, ["원재료"], notes=chunks((8, by_ordinal, "연결", CONSOLIDATED)))
    assert out.facts[0].citation.reason == "no_match"
    by_row = head + "| 구분 | 원재료 |\n| --- | --- |\n| 전기말 | 41,234,567 |\n| 당기말 | 1 |"
    out = run(xbrl, ["원재료"], notes=chunks((8, by_row, "연결", CONSOLIDATED)))
    assert out.facts[0].citation.reason == "no_match"


def test_pure_facts_are_ratios_stored_as_fractions_only():
    from backend.agent.facts import _is_fraction_ratio

    assert _is_fraction_ratio("평균유효세율", Decimal("0.2457"))
    assert not _is_fraction_ratio("계약환율", Decimal("0.9"))  # a rate of exchange
    assert not _is_fraction_ratio("이자율", Decimal("7.7"))  # stored as a percent: can't be told apart
    assert _is_fraction_ratio("배당성장률", Decimal("0.05"))


# ---- what can't be answered --------------------------------------------------------


def test_a_period_without_its_own_report_is_missing(xbrl):
    out = run(xbrl, ["원재료"], period="2025Q4")
    assert [m.reason for m in out.missing] == ["not_reported"]


def test_no_filing_and_no_cached_xbrl_are_missing(xbrl, tmp_path):
    assert [m.reason for m in run(xbrl, ["원재료"], filing=False).missing] == ["no_filing"]
    empty = tmp_path / "empty"
    empty.mkdir()
    assert [m.reason for m in run(empty, ["원재료"]).missing] == ["no_xbrl"]


def test_bad_arguments_are_refused(xbrl):
    with pytest.raises(ValueError):
        run(xbrl, [])
    with pytest.raises(ValueError):
        run(xbrl, ["원재료"], basis="합산")
    with pytest.raises(ValueError):
        run(xbrl, ["원재료"], period="2025")


# ---- the local stack ----------------------------------------------------------------


@pytest.mark.integration
def test_a_stored_filings_facts_are_found_and_cited_through_its_note_tables():
    from backend.ingest import store

    parse_filing.cache_clear()
    with store.connect() as conn:
        corp = conn.execute(
            "select corp_code from public.filings where rcept_no = '20240320001078'"
        ).fetchone()[0]
        out = get_facts(conn, corp, "2023FY", ["유형자산 감가상각비"], "연결")
    assert out.missing == ()
    top = out.facts[0]
    assert top.rcept_no == "20240320001078" and "감가상각비" in top.label
    assert top.citation.mapped and "주석" in top.citation.section_path[1]

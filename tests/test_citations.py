"""Citations (task 6a.8, ADR 0021, 0042): source ids repaired to known ones, then rendered in code."""

from __future__ import annotations

import re
from dataclasses import fields, replace

import pytest

from backend.agent.citations import Registry, Source, dart_url, render_citations

R = "20260310002820"
R2 = "20251114000123"


def registry() -> Registry:
    reg = Registry()
    for i in (12, 13, 14, 20):
        reg.add(Source(f"{R}#{i}", "passage", R, "삼성전자", "사업보고서 (2025.12)", ("II. 사업의 내용",)))
    reg.add(
        Source(
            f"{R}#40:r3c0",
            "cell",
            R,
            "삼성전자",
            None,
            ("III. 재무에 관한 사항", "1. 요약재무정보"),
            detail="매출액 / 제 57 기",
        )
    )
    reg.add(Source(f"{R2}#fin5:ytd", "dart_data", R2, "NAVER", None, ("III. 재무에 관한 사항",)))
    reg.add(
        Source(
            "calc:1",
            "calculation",
            None,
            None,
            None,
            (),
            detail="영업이익 / 매출액 × 100 = 13.33%",
            inputs=(f"{R}#40:r3c0", f"{R2}#fin5:ytd"),
        )
    )
    return reg


# ---------- repair ----------


@pytest.mark.parametrize(
    "raw",
    [
        f"{R}#12",
        f"[{R}#12]",
        f"({R}#12)",
        f"【{R}#12】",
        f" {R} # 12 ",
        f"ID: {R}#12",
        f"ref={R}#12",
        f"[source:{R}#12]",
        f"출처: {R}#12",
        f"{R}＃12",  # full-width hash
        f"［{R}＃１２］",  # full-width brackets and digits
        f'"{R}#12"',
    ],
)
def test_near_miss_formats_repair_to_the_known_id(raw):
    r = registry().resolve(raw)
    assert r.ids == (f"{R}#12",)
    assert r.repaired == (raw != f"{R}#12")


@pytest.mark.parametrize("raw", [f"{R}#12-14", f"{R}#12~14", f"{R}#12 – 14", f"{R}#12-{R}#14"])
def test_a_range_expands_to_the_known_ids_in_it(raw):
    assert registry().resolve(raw).ids == (f"{R}#12", f"{R}#13", f"{R}#14")


def test_a_range_keeps_only_known_ids_and_is_capped():
    assert registry().resolve(f"{R}#13-17").ids == (f"{R}#13", f"{R}#14")
    assert registry().resolve(f"{R}#1-99").ids == ()  # too wide to be a citation


def test_a_list_in_one_string_splits():
    assert registry().resolve(f"{R}#12, {R}#20; calc:1").ids == (f"{R}#12", f"{R}#20", "calc:1")


@pytest.mark.parametrize("raw", ["calc:1", "CALC:1", "calc 1", "calc-1", "calc_1", "[calc:1]", "calc1"])
def test_calculation_ids_repair(raw):
    assert registry().resolve(raw).ids == ("calc:1",)


@pytest.mark.parametrize("raw", [f"{R}#40:R3C0", f"{R}#40 : r3 c0"])
def test_cell_ids_repair(raw):
    assert registry().resolve(raw).ids == (f"{R}#40:r3c0",)


@pytest.mark.parametrize(
    "raw", [f"{R}#99", "#12", "12", "", "   ", f"{R}", "calc:9", "https://example.com", f"{R}#12" + "x" * 300]
)
def test_an_unknown_id_resolves_to_nothing(raw):
    assert registry().resolve(raw).ids == ()


def test_resolve_all_counts_repaired_and_dropped():
    out = registry().resolve_all([f"{R}#12", f"[{R}#13]", f"{R}#99", f"{R}#12"])
    assert out.ids == (f"{R}#12", f"{R}#13")
    assert (out.repaired, out.dropped) == (1, (f"{R}#99",))


def test_registry_refuses_one_id_for_two_sources():
    reg = registry()
    reg.add(Source(f"{R}#12", "passage", R, "삼성전자", "사업보고서 (2025.12)", ("II. 사업의 내용",)))
    with pytest.raises(ValueError, match="already"):
        reg.add(Source(f"{R}#12", "passage", R, "삼성전자", "반기보고서", ("I.",)))


# ---------- render ----------


def test_dart_url_builds_from_the_receipt_number():
    assert dart_url(R) == f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={R}"
    with pytest.raises(ValueError):
        dart_url("../x")


def test_citations_are_numbered_in_order_of_first_use_with_section_path_and_link():
    numbers, lines = render_citations(registry(), [f"{R}#20", f"{R}#12", f"{R}#20"])
    assert numbers == {f"{R}#20": 1, f"{R}#12": 2}
    assert lines[0] == f"[1] 삼성전자 사업보고서 (2025.12) · II. 사업의 내용 · {dart_url(R)}"


def test_a_cell_citation_names_its_row_and_column():
    _, lines = render_citations(registry(), [f"{R}#40:r3c0"])
    section = "III. 재무에 관한 사항 > 1. 요약재무정보"
    assert lines == [f"[1] 삼성전자 · {section} · 표: 매출액 / 제 57 기 · {dart_url(R)}"]


def test_dart_data_is_marked_as_such():
    _, ko = render_citations(registry(), [f"{R2}#fin5:ytd"])
    _, en = render_citations(registry(), [f"{R2}#fin5:ytd"], english=True)
    assert "DART 구조화 재무데이터" in ko[0] and "DART structured financial data" in en[0]


def test_a_report_fact_is_dart_data_with_a_label_of_its_own():
    """ADR 0068: a DS002/DS005 fact is `dart_data`, labelled as DART data with its row, not as
    structured financial data; section path and viewer link as for any source."""
    reg = Registry()
    section = ("VIII. 임원 및 직원 등에 관한 사항", "1. 임원 및 직원 등의 현황")
    fact_id = f"{R2}#empt:sm"
    reg.add(
        Source(
            fact_id,
            "dart_data",
            R2,
            "NAVER",
            "사업보고서 (2025.12)",
            section,
            detail="직원 현황 · 회사 전체 · 합계",
            dataset="report_facts",
        )
    )
    _, ko = render_citations(reg, [fact_id])
    _, en = render_citations(reg, [fact_id], english=True)
    path, row = " > ".join(section), "직원 현황 · 회사 전체 · 합계"
    assert ko == [f"[1] NAVER 사업보고서 (2025.12) · {path} · DART 데이터: {row} · {dart_url(R2)}"]
    assert en == [f"[1] NAVER 사업보고서 (2025.12) · {path} · DART data: {row} · {dart_url(R2)}"]
    assert reg.resolve(f"[{fact_id}]").ids == (fact_id,)


def test_a_calculation_lists_its_inputs_as_citations_of_their_own():
    numbers, lines = render_citations(registry(), ["calc:1"])
    assert numbers == {"calc:1": 1, f"{R}#40:r3c0": 2, f"{R2}#fin5:ytd": 3}
    assert lines[0] == "[1] 계산: 영업이익 / 매출액 × 100 = 13.33% (입력 [2] [3])"


def test_a_calculation_writes_each_input_amount_beside_its_citation():
    reg = registry()
    calc = reg["calc:1"]
    reg.add(replace(calc, id="calc:2", input_values=("4조원", "30조원")))

    _, ko = render_citations(reg, ["calc:2"])
    _, en = render_citations(reg, ["calc:2"], english=True)

    assert ko[0] == "[1] 계산: 영업이익 / 매출액 × 100 = 13.33% (입력 [2] 4조원, [3] 30조원)"
    assert en[0] == "[1] Calculation: 영업이익 / 매출액 × 100 = 13.33% (inputs [2] 4조원, [3] 30조원)"


def test_rendering_an_unknown_id_is_an_error():
    with pytest.raises(KeyError):
        render_citations(registry(), [f"{R}#99"])


def test_a_citation_never_carries_a_page():
    """ADR 0052: no filing's page breaks match a page a reader can open, so citations show none."""
    assert not any("page" in f.name for f in fields(Source))
    reg = registry()
    _, lines = render_citations(reg, [f"{R}#12", f"{R}#40:r3c0", f"{R2}#fin5:ytd"])
    assert len(lines) == 3
    assert not re.search(r"\bp\.\s*\d|page|쪽", " ".join(lines), re.IGNORECASE)


def test_stored_text_in_a_citation_line_cannot_form_markup():
    # company, section and cell text come from filings (review, checkpoint 6a)
    reg = Registry()
    reg.add(
        Source(
            f"{R}#40:r3c0",
            "cell",
            R,
            "삼성전자",
            None,
            ("III. 재무\n\n## 제목", "<script>x</script>"),
            detail="[매출액](https://evil.example) / ![a](b)",
        )
    )
    _, (line,) = render_citations(reg, [f"{R}#40:r3c0"])
    assert "\n" not in line and "<" not in line and ">" not in line.replace(" > ", "")
    assert "](" not in line and "![" not in line and "[매출액" not in line
    assert line.startswith("[1] 삼성전자 · III. 재무 ## 제목")

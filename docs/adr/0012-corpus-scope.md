# ADR 0012: Corpus of 10 large KOSPI companies, FY2023–FY2025

Date: 2026-11-23 · Status: accepted (owner) · Scope extended by ADR 0013 (current-year quarterly and half-year reports) and ADR 0018 (30 companies)

## Context
The spec didn't say how many filings to index. Comparison questions need at least two companies, multi-year questions need three fiscal years, and the eval test set (~80 questions) should cover several industries without making ingestion slow or expensive.

## Decision
Index the 사업보고서 for fiscal years 2023, 2024 and 2025 (30 filings) of these companies, looked up by stock code:

| Stock code | Company | Industry |
|---|---|---|
| 005930 | 삼성전자 | Semiconductors / electronics |
| 000660 | SK하이닉스 | Semiconductors |
| 005380 | 현대자동차 | Automobiles |
| 373220 | LG에너지솔루션 | Batteries |
| 051910 | LG화학 | Chemicals |
| 005490 | POSCO홀딩스 | Steel / holding company |
| 035420 | NAVER | Internet |
| 035720 | 카카오 | Internet |
| 068270 | 셀트리온 | Biotech |
| 105560 | KB금융 | Financial holding company |

The list lives in one config file in code, so it can change without code edits.

## Alternatives
- Samsung only: no comparison questions possible.
- 30+ companies: more embedding cost and slower evals, without testing anything new.

## Consequences
- About 90 DART calls for a cold ingest, well under the 20,000/day limit; cached afterwards.
- Pairs within an industry (Samsung/SK hynix, NAVER/Kakao, LG Chem/LG Energy Solution) give natural comparison questions.
- KB금융 has bank-style financial statements, which will stress table parsing and the numbers tool differently.

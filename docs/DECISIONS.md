# Decisions log

Record each meaningful technology or design choice: what was chosen, alternatives considered, and why.

---

## 2026-11-23 — Python tooling: uv
- **Chosen:** uv for the Python version, virtual environment and dependencies (`pyproject.toml` + `uv.lock`).
- **Alternatives:** pip + venv + requirements.txt; Poetry.
- **Why:** one fast tool does all three jobs, and the lockfile makes installs reproducible on any machine, including CI and Docker.

## 2026-11-23 — Python version: 3.13
- **Chosen:** Python 3.13 (pinned in `.python-version`).
- **Alternatives:** 3.14/3.15 (newer), 3.12 (older).
- **Why:** recent, but old enough that the ML libraries we'll need later (embedding and reranker models, LangGraph, Ragas) ship ready-made builds for it. The newest versions sometimes lag on those.

## 2026-11-23 — Repo layout: one Python project at the root, `backend/` as the package
- **Chosen:** `pyproject.toml` at the repo root; code in `backend/` (ingest, search, agent, memory, api); `evals/` beside it; `frontend/` kept separate for Next.js.
- **Alternatives:** a separate `pyproject.toml` inside `backend/`.
- **Why:** the eval scripts and tests import backend code directly with no extra setup. Run modules with `uv run python -m backend.<module>`.

## 2026-11-23 — Step 1 libraries: httpx, python-dotenv, lxml
- **httpx** (calls the DART API). *Alternatives:* requests, urllib (built in). *Why:* simple like requests, and it also supports async, which the FastAPI backend will want later.
- **python-dotenv** (reads keys from `.env`). *Alternatives:* exporting shell variables by hand. *Why:* keeps secrets out of code and out of git, as the project rules require.
- **lxml** (reads DART's XML). *Alternatives:* Python's built-in `xml.etree`, BeautifulSoup. *Why:* DART XML is often slightly malformed, and lxml's "recover" mode keeps going where the built-in parser stops. It's also fast on very large reports. BeautifulSoup would add a second layer without much benefit.

## 2026-11-23 — DART XML handling rules
- **Company lookup by stock code, never by name:** unlisted companies can share a listed company's name.
- **Fiscal year and filing date stored separately:** the fiscal year comes from the report name, e.g. "(2024.12)"; the filing date comes from DART's receipt date.
- **Only final versions:** the filing search asks for the final version (`last_reprt_at=Y`), so a corrected report (기재정정) replaces the original.
- **Main report = `<rcept_no>.xml`** inside the ZIP; attachments such as the audit report are skipped for now. Fallback: the largest XML file.
- **Escape stray `&` before parsing:** in recover mode lxml silently drops a bare `&`, which would turn "R&D" into "RD".
- **Pages come from `<PGBRK>` tags** when present. Whether real reports carry enough page breaks to support page citations is the main open question from step 1.

## 2026-11-23 — Step 1 findings from the first real run (Samsung Electronics, FY2025 사업보고서)
- **DART's "annual report only" filter is ignored.** `list.json` with `pblntf_detail_ty=A001` still returned quarterly and half-year reports, and the first run picked up the Q3 2026 분기보고서. *Fix:* we filter by report name ("사업보고서") in our own code and no longer trust the API filter.
- **Merged table cells.** DART tables use `ROWSPAN`/`COLSPAN`; ignoring them shifted numbers into the wrong year columns (e.g. the revenue total landed two columns left). *Chosen:* place cells on a grid and repeat a merged cell's text in each position it covers. *Alternative:* leave merged positions blank. *Why:* repeating keeps every number next to its row and column labels, which keyword search, chunking and the LLM all rely on. *Cost:* very wide tables (one header spans 40 columns) get a lot of repeated header text; to tidy in step 2.
- **Unit lines are separate one-cell tables** ("(단위 : 억원)") placed just before the data table. Step 2 should attach the unit to the table that follows, or numbers lose their scale.
- **Page breaks:** the report has 189 `<PGBRK>` markers. They're the authoring tool's page breaks, not necessarily the page numbers printed in DART's viewer or PDF. See the citation decision below.
- Size check: main report ≈1.5 MB of markdown, 59 sections, ~1,960 tables; 2 attachments (audit reports) skipped.

## 2026-11-23 — Citation format: section path + page marker
- **Chosen:** cite the section path plus a page number counted from `<PGBRK>` markers, e.g. `II. 사업의 내용 › 4. 매출 및 수주상황, p.47`. Every chunk stores both as metadata.
- **Alternatives:** section path only (always accurate, but no page); real PDF page numbers (exact, but needs a PDF download per filing that DART's API doesn't offer, and fragile text matching).
- **Why:** free, works with the XML we already have, and the source viewer shows the exact passage, so a reader can always verify. *Known limitation:* the page number may not match the official PDF; we'll say so in the README and UI (e.g. "page in DART XML").

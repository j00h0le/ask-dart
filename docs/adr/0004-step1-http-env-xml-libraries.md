# ADR 0004: httpx, python-dotenv and lxml for the DART client

Date: 2026-11-23 · Status: accepted (build step 1)

## Context
Step 1 calls the DART OpenAPI, reads the API key from `.env`, and parses DART's report XML, which is often slightly malformed and can be very large (Samsung's main report is ~1.5 MB of markdown after conversion).

## Decision
- **httpx** for HTTP calls.
- **python-dotenv** to load `.env`.
- **lxml** for XML, in `recover` mode.

## Alternatives
- requests or urllib instead of httpx: fine for scripts, but httpx also supports async, which FastAPI will want.
- Exporting shell variables by hand instead of python-dotenv: easy to forget, and tempting to hardcode.
- `xml.etree` (built in) or BeautifulSoup instead of lxml: etree stops at the first malformed tag; BeautifulSoup adds a layer with little benefit.

## Consequences
- Recover mode silently drops some invalid input, so the parser has to pre-clean what we can't lose (see ADR 0005).

"""Spike (task 3.1): compare Korean keyword search options on the ingested corpus.

Not part of the app. Run against the local stack (it builds a throwaway `spike` schema):

    uv run --with kiwipiepy --with bm25s python -m research.spikes.korean_keyword_search build
    uv run python -m research.spikes.korean_keyword_search stats    # BM25 stats for option D
    uv run --with kiwipiepy --with bm25s python -m research.spikes.korean_keyword_search search
    uv run python -m research.spikes.korean_keyword_search drop

Options, each searching header + content (ADR 0017), within the question's company
(the metadata filter runs first, SPEC §10.2), so the comparison is about ranking:
  A  kiwi_pg      Kiwi morphemes stored as a Postgres `simple` tsvector, ts_rank_cd
  B1 pgroonga     PGroonga with its default TokenBigram, the question's words OR'd
  B2 pgroonga_k   PGroonga, Kiwi morphemes of the question OR'd
  C  kiwi_bm25    Kiwi morphemes, BM25 (bm25s, Lucene variant) in Python
  D  kiwi_pg_bm25 Kiwi morphemes in a tsvector (GIN finds candidates), BM25 scored in SQL from a
                  document-frequency table: the same formula as C, with stats over the whole corpus

Docs checked 2026-11-25:
  Kiwi: https://github.com/bab2min/kiwipiepy (tokenize takes an iterable for multi-threading)
  PGroonga: https://pgroonga.github.io/reference/operators/query-v2.html (&@~, "OR"),
    https://pgroonga.github.io/reference/functions/pgroonga-score.html (score = term frequency,
    0 on a sequential scan)
  Postgres: https://www.postgresql.org/docs/17/textsearch-controls.html (ts_rank_cd, websearch_to_tsquery)
  bm25s: https://github.com/xhluca/bm25s (index lists of string tokens, retrieve)
"""

from __future__ import annotations

import json
import re
import resource
import sys
import time
from collections import defaultdict
from pathlib import Path

import psycopg

from backend.ingest.store import get_db_url

OUT = Path(__file__).with_name("korean_keyword_search_results.json")
# Content morphemes: nouns, proper nouns, numbers, foreign words, hanja, roots, verb/adjective stems.
KEEP_TAGS = {"NNG", "NNP", "NR", "SN", "SL", "SH", "XR", "VV", "VA"}

# ~10 questions in the shape the test set will have (SPEC §11): numbers, narrative, events.
QUESTIONS = [
    ("00126380", "삼성전자", "연구개발비용은 매출액 대비 얼마나 되나요?"),
    ("00164779", "SK하이닉스", "HBM 생산능력이나 판매 확대에 대해 어떻게 설명하고 있나요?"),
    ("00258801", "카카오", "보유한 관계기업 투자의 장부금액은 얼마인가요?"),
    ("00106623", "현대위아", "공작기계 사업부문을 분할한 목적은 무엇인가요?"),
    ("00688996", "KB금융", "보통주 1주당 배당금은 얼마였나요?"),
    ("00555874", "제주항공", "운용 중인 항공기는 몇 대이고 리스로 들여온 것은 몇 대인가요?"),
    ("00413046", "셀트리온", "자기주식을 취득하기로 한 금액과 취득 목적은?"),
    ("00126955", "삼양식품", "해외 수출 매출 비중은 얼마나 되나요?"),
    ("01515323", "LG에너지솔루션", "주요 원재료의 가격 변동 추이는 어떻게 되나요?"),
    ("01204056", "하이브", "진행 중인 소송 등 우발부채는 무엇이 있나요?"),
]


def morphemes(tokens) -> list[str]:
    return [t.form.lower() for t in tokens if t.tag in KEEP_TAGS]


def build() -> None:
    from kiwipiepy import Kiwi

    kiwi = Kiwi(num_workers=-1)
    with psycopg.connect(get_db_url(), autocommit=True) as conn:
        rows = conn.execute("select id, corp_code, header || E'\\n' || content from public.chunks").fetchall()
        t0 = time.time()
        tokens = [" ".join(morphemes(ts)) for ts in kiwi.tokenize(r[2] for r in rows)]
        print(f"kiwi: {len(rows):,} chunks in {time.time() - t0:.0f} s")
        conn.execute("drop schema if exists spike cascade")
        conn.execute("create schema spike")
        conn.execute("create extension if not exists pgroonga with schema extensions")
        conn.execute(
            "create table spike.docs (id bigint primary key, corp_code text, doc text, tokens text,"
            " dl integer,"
            " tsv tsvector generated always as (to_tsvector('simple', tokens)) stored)"
        )
        t0 = time.time()
        with conn.cursor().copy("copy spike.docs (id, corp_code, doc, tokens, dl) from stdin") as copy:
            for (cid, corp, doc), tok in zip(rows, tokens, strict=True):
                copy.write_row((cid, corp, doc, tok, len(tok.split())))
        print(f"load: {time.time() - t0:.0f} s")
        for name, ddl in [
            ("gin", "create index docs_tsv_idx on spike.docs using gin (tsv)"),
            ("pgroonga", "create index docs_pgroonga_idx on spike.docs using pgroonga (doc)"),
        ]:
            t0 = time.time()
            conn.execute(ddl)
            print(f"index {name}: {time.time() - t0:.0f} s")
        for rel in ("spike.docs_tsv_idx", "spike.docs_pgroonga_idx", "public.chunks"):
            size = conn.execute("select pg_size_pretty(pg_total_relation_size(%s::regclass))", (rel,))
            print(f"size {rel}: {size.fetchone()[0]}")


def stats() -> None:
    """Document frequency per term, for BM25 in SQL (option D). Chunk lengths (`dl`) are written by
    `build`: a bulk UPDATE here would rewrite every row and leave PGroonga scoring on stale rows."""
    with psycopg.connect(get_db_url(), autocommit=True) as conn:
        t0 = time.time()
        conn.execute("drop table if exists spike.terms")
        conn.execute(
            "create table spike.terms as"
            " select word as term, ndoc as df from ts_stat('select tsv from spike.docs')"
        )
        conn.execute("alter table spike.terms add primary key (term)")
        n = conn.execute("select count(*) from spike.terms").fetchone()[0]
        size = conn.execute("select pg_size_pretty(pg_total_relation_size('spike.terms'))").fetchone()[0]
        print(f"stats: {n:,} terms ({size}) in {time.time() - t0:.0f} s")


# BM25 (Lucene variant, k1 = 1.5, b = 0.75, as bm25s) over the candidates the GIN index finds.
# Term frequency comes from the tsvector's positions (Postgres keeps up to 256 per lexeme).
BM25_SQL = """
with q as (select distinct lexeme as term from unnest(to_tsvector('simple', %(tokens)s))),
corpus as (select count(*)::float8 as n, avg(dl)::float8 as avgdl from spike.docs),
cand as (
  select id, tsv, dl from spike.docs
  where corp_code = %(corp)s and tsv @@ websearch_to_tsquery('simple', %(query)s)
)
select c.id,
       sum(ln(1 + (corpus.n - t.df + 0.5) / (t.df + 0.5))
           * array_length(u.positions, 1) * 2.5
           / (array_length(u.positions, 1) + 1.5 * (0.25 + 0.75 * c.dl / corpus.avgdl))) as score
from cand c
cross join corpus
cross join lateral unnest(c.tsv) u
join q on q.term = u.lexeme
join spike.terms t on t.term = u.lexeme
group by c.id
order by score desc
limit 5
"""


def _snippet(doc: str) -> str:
    body = doc.split("\n", 1)[1] if "\n" in doc else doc
    return re.sub(r"\s+", " ", body)[:140]


def search() -> None:
    import bm25s
    from kiwipiepy import Kiwi

    kiwi = Kiwi()
    results: dict = {}
    with psycopg.connect(get_db_url()) as conn:
        conn.execute("set enable_seqscan = off")  # pgroonga_score is 0 on a sequential scan
        docs = conn.execute("select id, corp_code, doc, tokens from spike.docs").fetchall()
        by_corp = defaultdict(list)
        for d in docs:
            by_corp[d[1]].append(d)
        doc_of = {d[0]: d[2] for d in docs}
        t0 = time.time()
        indexes = {}
        for corp, items in by_corp.items():
            bm = bm25s.BM25()  # Lucene variant, k1=1.5, b=0.75
            bm.index([d[3].split() or ["∅"] for d in items], show_progress=False)
            indexes[corp] = (bm, [d[0] for d in items])
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9  # bytes on macOS
        print(f"bm25 indexes: {time.time() - t0:.0f} s, process peak RSS {rss:.1f} GB (incl. docs)")

        for corp, company, question in QUESTIONS:
            q_tokens = morphemes(kiwi.tokenize(question))
            words = [w for w in re.findall(r"[\w%]+", question)]
            hits: dict[str, list] = {}
            sql = {
                "kiwi_pg": (
                    "select id, ts_rank_cd(tsv, q) from spike.docs, websearch_to_tsquery('simple', %s) q"
                    " where corp_code = %s and tsv @@ q order by 2 desc limit 5",
                    " or ".join(q_tokens),
                ),
                "pgroonga": (
                    "select id, pgroonga_score(tableoid, ctid) s from spike.docs"
                    " where doc &@~ %s and corp_code = %s order by s desc limit 5",
                    " OR ".join(f'"{w}"' for w in words),
                ),
                "pgroonga_k": (
                    "select id, pgroonga_score(tableoid, ctid) s from spike.docs"
                    " where doc &@~ %s and corp_code = %s order by s desc limit 5",
                    " OR ".join(f'"{w}"' for w in q_tokens),
                ),
            }
            timings = {}
            for name, (query, arg) in sql.items():
                t0 = time.time()
                hits[name] = conn.execute(query, (arg, corp)).fetchall()
                timings[name] = round((time.time() - t0) * 1000)
            t0 = time.time()
            hits["kiwi_pg_bm25"] = conn.execute(
                BM25_SQL, {"tokens": " ".join(q_tokens), "corp": corp, "query": " or ".join(q_tokens)}
            ).fetchall()
            timings["kiwi_pg_bm25"] = round((time.time() - t0) * 1000)
            bm, ids = indexes[corp]
            t0 = time.time()
            found, scores = bm.retrieve([q_tokens], k=5, show_progress=False)
            timings["kiwi_bm25"] = round((time.time() - t0) * 1000)
            hits["kiwi_bm25"] = [(ids[i], float(s)) for i, s in zip(found[0], scores[0], strict=True)]
            results[f"{company}: {question}"] = {
                "query_morphemes": q_tokens,
                "ms": timings,
                "hits": {
                    name: [
                        {"id": cid, "score": round(float(score), 3), "text": _snippet(doc_of[cid])}
                        for cid, score in rows
                    ]
                    for name, rows in hits.items()
                },
            }
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=1))
    print(f"wrote {OUT}")


def drop() -> None:
    with psycopg.connect(get_db_url(), autocommit=True) as conn:
        conn.execute("drop schema if exists spike cascade")


if __name__ == "__main__":
    {"build": build, "stats": stats, "search": search, "drop": drop}[sys.argv[1]]()

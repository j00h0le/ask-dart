# ADR 0081: Hosting on Vercel, with Neon for the database and BGE-M3 in the API's image

Date: 2026-12-16 · Status: accepted (owner, 2026-12-16) · Amends ADR 0018 (Supabase Pro for the hosted database), 0036 (where questions are embedded) · Amended by ADR 0082 (the API listens before the model has loaded)

## Context
- The owner has a Vercel Pro team and wants one place and one bill for the hosted version.
- Each question needs BGE-M3, the model the stored vectors were made with. Vercel's AI Gateway doesn't offer it.
- Vercel stops the API after 5 idle minutes and can run several copies at once. The rate limit and the daily cost cap were counted in one process.

## Decision
1. **One Vercel project, two services** (`vercel.json`; Services and container images are in beta): the Next.js app, and the API from our `Dockerfile` at `/api`.
2. **BGE-M3 is in the image, at half precision** (`BGE_M3_HALF`). Local runs, ingestion and the evals keep the full weights.
3. **The hosted database is Neon,** from Vercel's Marketplace, in Washington, D.C. beside the API. It bills by use and sleeps when idle. Development stays on local Supabase, and `scripts/copy_database.sh` copies it over.
4. **Limits are counted in the database** (`public.api_usage`), a visitor as a keyed hash, rows kept a day. Several copies can start many questions before any cost is known, so all visitors together also get 10 questions a minute.
5. **A saved conversation is deleted 30 days after its last question** (owner, 2026-12-16; settles ADR 0078's open retention), when the API next starts. The page says so. Questions and answers are also traced to Langfuse (owner, 2026-12-16), whose free plan shows 30 days but deletes nothing by itself; the page says they may stay longer.
6. **Visits are counted with Vercel Web Analytics** (owner, 2026-12-16): anonymous page views without cookies, under the project's Analytics tab. Questions are not sent to it. It is billed per page view.

## Measured (2026-12-16)
- Half against full precision, the 103 development questions over the whole corpus: the same first passage for all, 99.9% of the top 10 shared. Peak memory 2.2 GB in a 4 GB container; full precision took 3.9 GB.
- On Vercel (2 vCPU, 4 GB), the model alone: about 0.7 s a question and 12–13 s to wake from idle.
- The copy on plain Postgres 17 with pgvector, 1 GB of memory: 1.3 GB on disk, 99.8% of the top 50 shared with the local database, the same speed.
- The copy on Neon (Launch, Postgres 18.7, limits that match a 1 CU ceiling), 103 questions each way: the same first passage for all 206 searches, 99.9% of the top 50 shared. Searches timed from the owner's Mac, less 5 round trips of about 0.2 s, so estimates: one company about 0.1 s median; the whole corpus about 0.6 s warm against 0.4 s on the Mac, and 1.0 s median, 5.7 s p95 just after a wake-up. S5 is read once the API runs beside it.
- Neon slept within 7 idle minutes; the first connection afterwards took about 1 s longer.
- The locked first deployment, one run each, timed from Korea: after 7 minutes asleep the page came at once and the filings list after 19.8 s (the API and the database waking). Awake: a figure in 8.5 s (v1) and 3.3 s (v2), questions across all companies in 24 and 32 s, v2's first step in 2.2–2.6 s, a three-company report in 60 s. A faked `X-Forwarded-For` got no new rate. The time limit is 800 s.

## Consequences
- The first visitor after a quiet spell waits for the API to start. The page asks for the filings list on opening, so it starts then.
- Vector search needs `extensions` on the search path. Supabase sets it itself; the copy script sets it elsewhere. Without it, search falls back to keywords and only logs a warning.
- The thread-busy check stays in each process: two copies could run one conversation at once.

## Alternatives
- **Supabase Pro:** $25 a month whatever the traffic; Neon comes to a few dollars at demo traffic.
- **A hosted BGE-M3 endpoint:** no wake-up for the model, but one more account and company seeing questions.
- **Upstash Redis for the counts:** its free databases are deleted after about 30 idle days.

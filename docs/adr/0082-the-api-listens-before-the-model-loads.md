# ADR 0082: The API listens before the search model has loaded

Date: 2026-12-28 · Status: accepted (owner, 2026-12-28) · Amends ADR 0081 (what the API does as it wakes)

## Context
- Vercel stops a container that isn't listening on its port within about 28 seconds, counted from the start of the container.
- The API loaded BGE-M3 before it listened. A redeploy of unchanged code on 2026-12-26, only to change a key, took longer than that at every start seen, on that day and two days later; the version before it still loaded in 10–14 seconds. Why the new one is slower isn't known.

## Decision
- The API starts loading BGE-M3 in a background thread and listens as soon as it has reached the database.
- A question gets its first event at once, then waits for the model before its pipeline starts, so the wait is outside the pipeline's time limit. The filings list and the health check don't wait.
- The command line and the evals still load the model first.

## Consequences
- A question that comes in early waits instead of failing.
- `/health` says the API takes requests, not that the model is loaded.
- Known limit: if the model can't load, that copy of the API answers every question with an error until it stops; before, it never started.

## Alternatives
- **Deploy again and hope for a faster start:** any later wake-up could fail the same way.
- **A smaller image or a hosted embedding endpoint:** more work, or one more company seeing questions (ADR 0081).

# ADR 0028: Every vector records the model that made it; the active model is a setting

Date: 2026-11-25 · Status: accepted (owner, before step 4) · Amends ADR 0016 ("the embedding column"). The model itself is chosen in step 4's embedding ADR, and the exact schema is set in step 4's migration.

## Context
Step 4 adds vector search: every chunk gets an embedding from one model (Solar or BGE-M3, SPEC §3). A vector only makes sense next to other vectors from the same model, and the question has to be embedded by that model too. Models get retired or replaced. Upstage's Solar Embedding 1 ends service on 2026-12-31, and Solar Embedding 2 is a different model with different vectors. If the schema holds one unlabeled embedding column, a model change means emptying it, re-embedding all ~175k chunks, and running with no vector search in between. There's also no record of which model an eval score came from.

## Decision
- **Each stored vector records its model**: name and version (e.g. `solar-embedding-2`, `bge-m3`), plus the date it was made.
- **The active model is one setting** read by both sides: ingestion embeds new chunks with it, and search embeds the question with it and only compares vectors from it.
- **A model change is done side by side.** Embed the corpus with the new model while the old one keeps serving. Run the eval on the new one, then switch the setting. Delete the old vectors only after the switch.
- **Eval results and traces name the embedding model** (with the other versions, SPEC §10.4).
- **Exact schema is step 4's call**, with the owner's OK on the migration. One option is a separate embeddings table keyed by chunk and model, with one vector index per model. pgvector's documented way to index vectors of different lengths in one column is checked then (`source-driven-development`), not assumed now.

## Alternatives
- **One `embedding` column on `chunks`:** simplest, but a model change empties it, and nothing records which model filled it.
- **A new column per model, added when needed:** works, but every switch is a schema change on the biggest table, and old columns pile up.

## Consequences
- A few more columns or a join in the vector search query, and a setting for the active model.
- Switching models (or comparing two in step 4) needs no downtime and no eval guesswork.
- Storage briefly doubles during a switch (~0.4–0.7 GB per model for 175k × 1,024 dimensions), well inside Supabase Pro's disk.

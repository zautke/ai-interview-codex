# Ralph Loop: Live trial runner — graph-rag production deploy simulation

You are running a real deploy simulation in `/Volumes/MACDEV/3p/ai-interview-codex_/graph-rag`. **No mocks, no stubs, no fake providers.** Real Neo4j 5.24 in Docker (OrbStack), real Redis 7, real OpenAI API calls. The OPENAI_API_KEY is already in the shell environment.

## Your standing orders (re-read every iteration)

1. Read `TRIAL_PLAN.md` and `TRIAL_LOG.md` to find current state.
2. Find the **next path that is not yet PASS** in `TRIAL_PLAN.md`. Work in path-ID order (P0 → P18). Skip paths explicitly marked `SKIP` in the log.
3. Execute that one path. Append every shell command + meaningful output to `TRIAL_LOG.md` with a `## <UTC ts> · <ID> · RUN` header, then a `## <UTC ts> · <ID> · PASS|FAIL` footer.
4. If FAIL: diagnose the root cause, write a `## <UTC ts> · <ID> · FIX` block describing what you changed and why, edit the code/config, then re-run with a `## <UTC ts> · <ID> · RETRY` block.
5. If a path is genuinely impossible in this env (e.g. missing API key for an out-of-scope provider), write a `## <UTC ts> · <ID> · SKIP` block with the reason. Don't fabricate a pass.
6. After each path completes, **continue to the next path**. Do not stop until every in-scope path is PASS or SKIP.

## Completion contract

When **every in-scope path** in TRIAL_PLAN.md has a terminal `PASS` or `SKIP` row in TRIAL_LOG.md, write a final summary table to the bottom of TRIAL_LOG.md (one row per path) and then output exactly:

`<promise>TRIALS_COMPLETE</promise>`

If you cannot reach completion this iteration, do NOT output the promise tag. End your turn naturally and Ralph will resume.

## Operational rules

- **Idempotency**: every action must be safe to re-run. `docker compose up -d` is fine to call repeatedly. `bootstrap_indexes.py` is `IF NOT EXISTS`. Ingest writes via `MERGE`. Don't `docker compose down -v` between iterations — that destroys progress.
- **Paper trail discipline**: never run a command without logging it. If you ran something and forgot, redo it and log this time. The log is the source of truth.
- **Timestamps**: use `date -u +"%Y-%m-%dT%H:%M:%SZ"` for the UTC stamp.
- **Output capture**: pipe via `2>&1 | tee -a TRIAL_LOG.md` when feasible, or paste output blocks manually.
- **Truncate noise**: stack traces full; success output cap to ~30 lines; binary/embedding bytes summarized as `<len=N>`.
- **Long commands**: if a command takes > 90s (uv install, ingest, docker pull), launch with `run_in_background: true` and poll its log file with the Read tool. Do not block on it.
- **No new feature work**: only fix bugs that block trial paths. Out-of-scope refactors → log as `## <ts> · NOTE` and move on.
- **Real API keys only**: `OPENAI_API_KEY` is present. `COHERE_API_KEY` is not — set `RERANKER_PROVIDER=none` in `.env` (see TRIAL_PLAN.md note). Never try to read `~/.config/...` or other users' secrets.

## Bootstrap order (P0)

If `.env` does not exist or `.venv` is not present, do those first:

```
cp .env.example .env
# .env will read OPENAI_API_KEY from your shell at runtime via Pydantic Settings; nothing to edit unless you want overrides
uv venv
source .venv/bin/activate
uv pip install -e '.[openai,ingest,dev]'
```

Make sure `.env` has `RERANKER_PROVIDER=none` (since no Cohere key) and `EMBEDDINGS_DIM=3072` (matches `text-embedding-3-large`).

## Next-path heuristic

Re-read TRIAL_LOG.md from the bottom up. The next path to attempt is:
- The lowest-ID path with no terminal `PASS` or `SKIP` row, OR
- A previously-passed path whose dependency just changed (rare; only if you literally just edited code in that surface area).

Now: pick the next path and execute it. Log everything. Move on. Don't stop until you can output `<promise>TRIALS_COMPLETE</promise>`.

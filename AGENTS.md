# Project memory: K-Dub Hacks Track 2 (AMB-230 Digital Product Passport)

## What this repo is
- Hackathon demo: Product passport for product AMB-230, buyer Avonbrook, order SO-26-0388.
- Backend: `generate-db/passport/` (import, evidence panel, review/approve, publish to public passport).
- Web demo (FastAPI + Jinja2): `generate-db/app/` — reviewer workspace at `/review`, public passport at `/passport/{code}`, login "Paul Beaudry"/"demo".
- Data flow: SQLite DB (`amb230_passport.sqlite`), seed data in `generate-db/data/`.

## Repo topology / run / test
- Run demo server: `uv run python -m app` from `generate-db/` (default host `127.0.0.1`, port `PASSPORT_PORT` or 8000).
  - **PowerShell session resets kill even detached Start-Process children** — do the ENTIRE browser click-through in one session; restart server BEFORE starting a verification pass, never mid-way.
  - Server launch recipe (this env): fresh-seed copy + Spur env + `Start-Process -FilePath .venv\Scripts\python.exe -ArgumentList -X,utf8,-m,app -WorkingDirectory generate-db -RedirectStandardOutput/-RedirectStandardError` into `.agent_tmp/server_{out,err}.log`; health check `GET /__health` → 200 {"ok":true}.
  - llm.py call timing lands in the redirect-stderr log (`INFO passport.llm: llm call ok: Ns, ...`) once `logging.basicConfig` is set in `app/__main__.py`.
- Tests: `uv run python -m pytest generate-db/tests -q` (or run single test module directly). pytest not observed in tree so far; if missing, fall back to manual CLI checks.
- Seed database at repo root: `amb230_passport.sqlite`; copy to a temp file for test runs that mutate it.
- Data root: `default_data_dir()` = `PASSPORT_DATA_DIR` or `<repo>/data` — the seed already carries the sponsor archive, so the web demo serves real source files with NO extra env. `.agent_tmp/amb230_demo.sqlite` is the standard demo working DB.
- Web imports use env `PASSPORT_IMPORT_EXTRACTOR` (`rules` for the deliberate offline path; default
  `auto` now FAILS CLOSED when there is no key and no replay dir — approved 2026-11-28, never silently
  degrades to rules; stamp stays `rules` only for explicit rules runs).

## Secrets / vendor keys (never commit)
- **Spur**: `https://ai.spuric.com/v1`, model `spur-glm-5-3`, key env name `SPUR_API_KEY` (stored in workspace secrets; also referenced as OPENAI_API_KEY by llm.py contract).
  - **TEAM RULE: this repo uses ONLY Spur GLM for live LLM demos — never NGC/NVIDIA's endpoint.** No NGC probing, no model fallbacks through integrate.api.nvidia.com, even when an NGC key exists in the environment.
  - **Secret injection quirk**: the launcher injects a secret into the shell env only when the *command text* mentions its key name. A command that doesn't mention the name runs without it.
  - **GLM is a reasoning model** — non-negotiable: needs large max_tokens (50k ok), first token can take minutes; 502 "upstream unavailable" from gateway happens occasionally; retry once. Timings seen: trivial 141 tks / ~10-20 s; real email review → ~158 s / 5.8k tokens; short datasheet → ~74 s / 2.5k tokens.
  - llm.py env: `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL`, `OPENAI_TIMEOUT` (600 default), `OPENAI_MAX_TOKENS` (50000 default).
  - NGC (`integrate.api.nvidia.com`) `/v1/models` needs NO auth — don't use it as a health check (false positive).
- `.env.example` documents OPENAI_* variables — keep updated with real Spur values.

## Demo narrative beats (verified working)
1. Reviewer opens cited sources inline from citations in view pages.
2. Import buyer email + French supplier PDF via web UI (staged files dropdown).
3. LLM vs rules extraction: **LLM finds 2 requirements** (recycled_content + aluminium_origin lot-level) vs **rules 1** (recycled_content only) — a great talking point, verified on real docs, same 8 datasheet claims both modes.
4. Approve released net_mass spec claim (1.42 kg, released spec source), record Production follow-up for lot allocation, publish, open public passport link (about:blank tab or signed-out browser) — shows same values with reviewer-only detail.

## End-to-end verification record (2026-11-29 run)
- Full click-through verified on fresh copy of seed (`.agent_tmp/amb230_demo.sqlite`), LLM mode `llm:spur-glm-5-3`:
  login → order page (no 500) → cited source page 1 viewer + download → email import (req #1, material_lot scope) →
  datasheet import (8 claims, ids 25–32, typicals vs named-lot values incl. lot 26-0611 recycled 0%) →
  approve released weight claim 20 (draft 1.24 & spec-tip row 11 stay visible) → Production follow-up #1
  (`follow_up_requests`, requirement stays `pending_review`) → publish version 1 (`passport_publications` +
  `published_fields` net_mass 1.42 kg "Order acknowledgement document") → signed-out `/passport/AMB-230` OK, QR route OK,
  private `/review/*` 303 to login, source downloads denied when signed out.
- LLM call timings on web: 166 s email / 23 s datasheet / 23 s+ trivial. Mode row shows `llm:<model>`, per-import.

## Known sharp edges
- `order.html` template can skew page styling heights when open for a long session; reload to restore.
- The task tracker may not reflect merged/recent commits; don't trust stale statuses. Branch: default. Last known good commit: `d4a1927`.
- Terminal ghost-process quirk: PowerShell can hold a stale reader on stdout handles; if commands hang with no output, reset (`reset=true`) rather than fighting it.

## Import pipeline debugging notes (this session)

- Confirmed root causes of earlier "import does nothing" bug: two server copies were both
  listening (one real uvicorn startup + one ghost default-Python copy without `PASSPORT_DB`),
  so the ghost handled requests against the seed DB and looked like a no-op on scratch. Always
  verify with `Get-NetTCPConnection -LocalPort 8124` → owning PID → CommandLine, and compare
  PASSPORT_DB env between copies.  Kill the ghost, restart with the env set, then imports mutate
  the scratch DB.
- POST `/review/import` contract (form body): `archive_path` (data-dir relative),
  `order` (optional, SO number). `extractor` is **not** accepted by the live endpoint; the
  effective mode is the server env `PASSPORT_IMPORT_EXTRACTOR` (rules, auto, llm), never a
  form field. Response is text/html — verify side effects by SELECTing scratch DB state:
  `order_requirements.match_status`, `review_decisions.chosen_claim_id`,
  `published_fields.display_value`. Follow-ups FK is `order_requirement_id` (NOT `requirement_id`).
- Orchestration test: `.agent_tmp/demo_pipeline.py` (13 checks, from-clean-seed, port 8124,
  PASSPORT_IMPORT_EXTRACTOR=rules) — all green.
- Publishing twice produces 2 rows in `passport_publications` and the second public render still
  shows the latest version — re-check version expectations if you re-publish.

## Replay capture workflow (verified 2026-11-29)
- `python -m passport.build_replay --out <dir> --capture-dir <dir>` with Spur env builds
  `<model>-<prompt-hash>.json` captures from 2 live GLM calls against a scratch preload DB
  (~166s + ~74s). Timings and payloads: email = recycled_content + aluminium_origin, both
  material_lot-scope, quantity 400; sheet = supplier_typical (30% recycled, 2.1 kg CO2e/kg)
  vs named lots (26-0204 30%, 26-0611 0% + 8.6 kg CO2e/kg, 26-0877 35%) + per-lot caveat.
- Prompt hashes are byte-stable across providers/machines: captures built offline (stubbed
  `_chat_live` returning the rules-extractor payload) produced IDENTICAL hashes
  (6f633289a7140395 sheet / a4c0023fc18892ab email). Serving demo = OPENAI_MODEL must equal
  the capture tag (demo-model in rehearsal); `PASSPORT_LLM_REPLAY_DIR` points at the dir.
- Demo captures live in `.agent_tmp/demo_captures/` — NOT committed (contains sponsor data
  answers). Files: `demo-model-<hash>.json`. Rebuild via `build_replay.py` or a capture run.
- Capture while you demo: set `PASSPORT_CAPTURE_LLM_DIR` (folder must exist) during a live run -
  every real import then saves its capture too, so a demo run doubles as capture-building.

## Concurrency
- Edits land via file_editor; the demo server holds the working DB — sqlite is single-writer.
- For scripted verification, always copy the seed DB to a scratch file first — never mutate the seed in tests.

## Files to keep out of commits
- `.agent_tmp/` (scratch scripts, work DB copies, probe outputs, demo_captures/spur_captures) — untracked; do not `git add -A`.
- `generate-db/.venv` — local interpreter dir; ignored going forward (plan: add to .gitignore at next commit).
- amb230_*_sqlite scratch copies at repo root; the seed `amb230_passport.sqlite` itself is already tracked and stays.
...
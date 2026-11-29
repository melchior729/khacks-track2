# khacks-track2 — AMB-230 Product Passport database

SQLite database for the AMB-230 Digital Product Passport demo (K-Dub Hacks 2026), built from the
Avonbrook Precision Works (Example) Inc. dataset. All companies, people and documents in the dataset are fictitious.

```
amb230_passport.sqlite   ready-to-use database (preloaded state, before the live demo imports)
data/Avonbrook/      original event files; every DB row cites one of them
generate-db/         schema + importer that builds the DB from data/
```

## Every value cites its source

Each business or evidence row has a `source_file_id` (→ `source_files`, with `archive_path` relative to `data/`)
and a `source_locator` such as `page 1`, `DPP fields!B13:G13` or `Receiving 2026!A36:O36`.
`claims` holds one row per value per source (e.g. draft `1.24 kg` and spec `1.42 kg` are separate rows);
reviewer choices go in `review_decisions` and never edit the claims. Percentages are fractions (`0.30` = 30%).

Useful views: `evidence_panel` (claims with a "file — locator" label) and `claim_conflicts` (sources that disagree).

## Regenerate the DB (~10 s)

```
cd generate-db
pip install -r requirements.txt
python -m passport preload          # writes ../amb230_passport.sqlite from ../data
```

## Demo flow

```
python -m passport order SO-26-0388
python -m passport import Avonbrook/02_Sales/LindqvistHaag/RE_DPP_data_lot_level_followup.eml
python -m passport import Avonbrook/03_Purchasing/Alumarel_FR/Fiche_technique_6061-T6_rev2026-05.pdf
python -m passport evidence AMB-230 --field net_mass
python -m passport approve <spec-sheet claim id> --reviewer "Name"
python -m passport request-allocation <requirement id> --by "Name"
python -m passport publish AMB-230 --by "Name"
python -m passport passport AMB-230      # public payload: approved values + permitted source labels only
```

Other commands: `evidence <subject>`, `conflicts`, `source <claim id> [--open]`, `search <text>`, `findings`, `--help`.

Live imports run through the model path when configured — the deterministic checks (ID matching,
units, validation, publication) always run in code, and the review flow keeps a human approval step.
Set `OPENAI_API_KEY` (plus `OPENAI_BASE_URL`/`OPENAI_MODEL`; see `generate-db/.env.example`) for the
OpenAI-compatible endpoint. Build an offline replay capture for rehearsal with
`python -m passport.build_replay --out <dir> --capture-dir <dir>` while the key is set, then serve
repeat demos without a key by pointing `PASSPORT_LLM_REPLAY_DIR` at that directory (each stamped
import then shows `replay of llm:<model>`). Shortcut: copy `generate-db/.env.example` to
`generate-db/.env` (pre-filled with the Spur endpoint and `spur-glm-5-3`), paste your key as
`OPENAI_API_KEY`, and set `PASSPORT_CAPTURE_LLM_DIR` (folder must exist) - every real import then
also saves its capture (keyed by prompt hash, so re-runs do not duplicate), and the same dir works
as replay later.
With neither a key nor a replay dir the web import
fails closed with an error instead of silently degrading provenance; the rules extractor is an
explicit offline choice via `PASSPORT_IMPORT_EXTRACTOR=rules` and is stamped `rules`.
Re-importing an identical file is a no-op; a changed file gets its own source row for comparison.
Capture files contain model answers derived from the sponsor dataset - keep them out of commits
(`.agent_tmp/` is git-ignored on purpose; a teammate rebuilds captures with their own key pass).

## Web demo (reviewer workspace + public passport)

The judge-facing demo is the FastAPI app in `generate-db/app/` (server-rendered, no build step).

```powershell
# 0. one-time: create the virtualenv used by the app
cd generate-db
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt

# 1. start from a fresh seed copy so the live imports demo cleanly
Copy-Item ..\amb230_passport.sqlite ..\.agent_tmp\amb230_demo.sqlite
$env:PASSPORT_DB   = "<absolute path>\.agent_tmp\amb230_demo.sqlite"
$env:PASSPORT_HOST = "127.0.0.1"          # keep private during rehearsal
$env:PASSPORT_PORT = "8123"
# optional offline mode: force the deterministic rules extractor for every import
# $env:PASSPORT_IMPORT_EXTRACTOR = "rules"
.venv\Scripts\python -m app               # app/__main__.py bootstraps uvicorn

# 2. open http://127.0.0.1:8123/ and use the login buttons
#    reviewer:  Paul Beaudry / demo      (want a real password? set PASSPORT_REVIEWER_PASSWORD)
#    buyer:     Amelie Gagnon / demo     (sign-out flips to buyer persistent view)
# 3. follow the persisted on-page demo step list:
#    open order → cited sources (originals open from the repo's data/ dir; no extra env)
#    → import email + French datasheet (mode label per import; with the replay dir set the
#      import page shows `extraction mode: model (demo-model)` and rows stamped `replay of llm:demo-model`)
#    → approve released weight (spec-sheet claim, locator "page 1") → record Production
#      follow-up (req #1) → publish
#    → open /passport/AMB-230 signed out (or scan the QR svg at /passport/AMB-230/qr.svg)
#    every /review/* route 303s to the login page when signed out, including source files.
```

Mode label on the import page: `model (<model>)` when the live key is set, `replay of model`
(`replay of llm:demo-model` rows) when only the replay dir is configured, `rules (offline fallback)`
with `PASSPORT_IMPORT_EXTRACTOR=rules`, and a closed failure with no key or replay. The extraction
mode used is stamped on each imported requirement/claim so the judge can see which path ran.

## Verified end-to-end pipeline (automated)

`.agent_tmp/demo_pipeline.py` (not committed; run locally) rebuilds a scratch DB from the seed,
starts the app fresh on port 8124 with `PASSPORT_IMPORT_EXTRACTOR=rules`, and drives the whole
judge scenario through HTTP. Last clean-seed run: **13/13 PASS**, covering:

`0` order page renders with cited sources · `1a` buyer email imports (rules-stamped,
`needs_confirmation`) · `1b` requirement row exists · `1c` reviewer confirms on the PO page ·
`2a` French datasheet imports · `2b` per-lot claims 26-0204 / 26-0611 / 26-0877 land from table
rows · `2c` order page distinguishes supplier-typical vs lot-specific wording · `2d/2e` approve
draft recycled-content claim 13 + publish · `2f` signed-out `/passport/AMB-230` shows the approved
field · `2g` all `/review/*` pages and source files gate with 303 when signed out ·
`3a/3b` Production follow-up row recorded, order-to-lot requirement stays `pending_review`.

```powershell
cd generate-db
.venv\Scripts\python -X utf8 ..\.agent_tmp\demo_pipeline.py
```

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

Live imports use an OpenAI-compatible endpoint when `OPENAI_API_KEY` is set (see `generate-db/.env.example`;
values are checked against the document text before they are saved) and fall back to rule-based extraction otherwise.
Re-importing an identical file is a no-op; a changed file gets its own source row for comparison.

## Web demo (reviewer workspace + public passport)

The judge-facing demo is the FastAPI app in `generate-db/app/` (server-rendered, no build step).

```powershell
# 1. start from a fresh seed copy so the live imports demo cleanly
Copy-Item amb230_passport.sqlite .agent_tmp\amb230_demo.sqlite
cd generate-db
$env:PASSPORT_DB   = "D:\hackathon\track2\.agent_tmp\amb230_demo.sqlite"
$env:PASSPORT_HOST = "127.0.0.1"
$env:PASSPORT_PORT = "8123"
python -m app            # app/__main__.py bootstraps PASSPORT_HOST/PORT for uvicorn

# 2. open http://127.0.0.1:8123/ and use the login buttons
#    reviewer:  Paul Beaudry / demo      (Sign out button is highlighted)
#    buyer:     Amelie Gagnon / demo     (sign-out flips to buyer persistent view)
# 3. follow the persisted on-page demo step list:
#    open order → cited sources → import email + French datasheet (shows rules vs LLM mode)
#    → approve released weight (claim 20) → record Production follow-up (req #1) → publish
#    → open /passport/AMB-230 signed out (or scan the QR svg at /passport/AMB-230/qr.svg)
#    private pages (/review/*) 303 to login when signed out; source files are not downloadable publicly —
#    the citation page says "source file not deployed with this demo".
```

When `OPENAI_API_KEY` is present, the import page header shows `extraction mode: model (<model>)` and
imports run through the LLM extractor; without a key the UI shows `rules (offline fallback)`. The
extraction mode used is stamped on each imported requirement/claim so the judge can see which path ran.

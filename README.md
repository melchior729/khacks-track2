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

"""Build a replay directory: fresh seed -> two live LLM imports -> captured responses.

Run from generate-db/ with a key configured:
    .venv\\Scripts\\python -X utf8 -m passport.build_replay --out <dir> [--capture-dir D]

Produces <out>/<model>-<prompthash>.json capture files (the PASSPORT_LLM_REPLAY_DIR input).
Everything runs against a scratch DB under .agent_tmp; the seeded store is never touched.
"""
from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path

from . import live_import
from .db import REPO_ROOT, connect
from .preload import preload

STAGED = ("Avonbrook/02_Sales/LindqvistHaag/RE_DPP_data_lot_level_followup.eml",
          "Avonbrook/03_Purchasing/Alumarel_FR/Fiche_technique_6061-T6_rev2026-05.pdf")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--capture-dir", dest="capture_dir", required=True)
    ap.add_argument("--work", default=REPO_ROOT / ".agent_tmp" / "build_replay_work")
    args = ap.parse_args()

    work = Path(args.work)
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    db = work / "build.sqlite"
    capdir = Path(args.capture_dir)
    capdir.mkdir(parents=True, exist_ok=True)
    os.environ["PASSPORT_CAPTURE_LLM_DIR"] = str(capdir)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    conn = connect(db)
    preload(conn, REPO_ROOT / "data")
    for staged in STAGED:
        live_import.import_file(conn, REPO_ROOT / "data", staged)
    conn.close()
    files = sorted(out.glob("*.json"))
    print(f"captured {len(files)} response(s) -> {out}")
    for f in files:
        print("  ", f.name)


if __name__ == "__main__":
    main()

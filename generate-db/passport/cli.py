"""Command line: python -m passport <command> ...  (run with --help for the list)."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from . import review
from .db import connect, default_data_dir, default_db_path
from .live_import import import_file
from .preload import preload


def _print(obj):
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def _evidence_table(rows):
    print(f"{'id':>4}  {'field':<26} {'scope':<16} {'value':<16} {'status':<15} {'as_of':<10}  source file")
    for r in rows:
        mark = "*" if r["is_approved"] else " "
        print(f"{r['claim_id']:>4}{mark} {r['field']:<26} {r['scope']:<16} {r['display'][:16]:<16} "
              f"{r['review_status']:<15} {(r['as_of'] or ''):<10}  {r['source_label']}")
    print("(* = approved)")


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    p = argparse.ArgumentParser(prog="passport", description="AMB-230 product passport database")
    p.add_argument("--data-dir", type=Path, default=default_data_dir(),
                   help="dir containing Avonbrook/ (env PASSPORT_DATA_DIR; default <repo>/data)")
    p.add_argument("--db", type=Path, help="SQLite file (env PASSPORT_DB; default <repo>/amb230_passport.sqlite)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create the schema")
    sp = sub.add_parser("preload", help="load the preloaded AMB-230 records")
    sp.add_argument("--main-lot-only", action="store_true", help="skip the two comparison lots")
    sp.add_argument("--no-track3", action="store_true", help="skip the FAI/calibration audit entry")
    sp = sub.add_parser("import", help="live-import a document (path relative to the data dir)")
    sp.add_argument("archive_path")
    sp.add_argument("--extractor", choices=["auto", "llm", "rules"], default="auto")
    sp = sub.add_parser("order", help="show a sales order by SO number or customer PO")
    sp.add_argument("ref")
    sp = sub.add_parser("evidence", help="evidence panel for a subject (AMB-230, ALU, 26-0611, ...)")
    sp.add_argument("subject")
    sp.add_argument("--field")
    sub.add_parser("conflicts", help="fields where sources disagree")
    sub.add_parser("unmatched", help="requirements waiting for an order to be confirmed")
    sp = sub.add_parser("approve", help="approve a claim")
    sp.add_argument("claim_id", type=int)
    sp.add_argument("--reviewer", required=True)
    sp.add_argument("--note")
    sp = sub.add_parser("confirm-order", help="attach a requirement to a sales order")
    sp.add_argument("requirement_id", type=int)
    sp.add_argument("so_number")
    sp.add_argument("--reviewer", required=True)
    sp = sub.add_parser("request-allocation", help="ask Production for the material allocation record")
    sp.add_argument("requirement_id", type=int)
    sp.add_argument("--by", required=True)
    sp.add_argument("--note")
    sp = sub.add_parser("publish", help="snapshot approved fields to the public passport")
    sp.add_argument("product")
    sp.add_argument("--by", required=True)
    sp = sub.add_parser("passport", help="print the public payload for a product")
    sp.add_argument("product")
    sp = sub.add_parser("source", help="resolve a claim's source (reviewer only)")
    sp.add_argument("claim_id", type=int)
    sp.add_argument("--open", action="store_true", help="open the original file")
    sp = sub.add_parser("search", help="full-text search over imported sources")
    sp.add_argument("query")
    sub.add_parser("findings", help="audit findings with their evidence")

    a = p.parse_args(argv)
    conn = connect(a.db or default_db_path(a.data_dir))

    if a.cmd == "init":
        print("schema ready")
    elif a.cmd == "preload":
        preload(conn, a.data_dir, extra_lots=not a.main_lot_only, track3=not a.no_track3)
        _print({t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                for t in ("source_files", "claims", "products", "sales_orders", "material_lots", "receipts")})
    elif a.cmd == "import":
        _print(import_file(conn, a.data_dir, a.archive_path, a.extractor))
    elif a.cmd == "order":
        _print(review.order_view(conn, a.ref))
    elif a.cmd == "evidence":
        _evidence_table(review.evidence(conn, a.subject, a.field))
    elif a.cmd == "conflicts":
        _print([dict(r) for r in conn.execute("SELECT * FROM claim_conflicts")])
    elif a.cmd == "unmatched":
        _print(review.unmatched_requirements(conn))
    elif a.cmd == "approve":
        _print({"decision_id": review.approve(conn, a.claim_id, a.reviewer, a.note)})
    elif a.cmd == "confirm-order":
        review.confirm_requirement_order(conn, a.requirement_id, a.so_number, a.reviewer)
        print("confirmed")
    elif a.cmd == "request-allocation":
        _print({"follow_up_id": review.request_allocation(conn, a.requirement_id, a.by, a.note)})
    elif a.cmd == "publish":
        _print(review.publish(conn, a.product, a.by))
    elif a.cmd == "passport":
        _print(review.public_passport(conn, a.product))
    elif a.cmd == "source":
        c = conn.execute("SELECT source_file_id, source_locator FROM claims WHERE id = ?", (a.claim_id,)).fetchone()
        ref = review.source_ref(conn, a.data_dir, c["source_file_id"], c["source_locator"])
        _print(ref)
        if a.open:
            os.startfile(ref["path"])  # type: ignore[attr-defined]  # Windows
    elif a.cmd == "search":
        _print([dict(r) for r in conn.execute(
            """SELECT f.file_name, t.source_locator, snippet(source_text, 0, '[', ']', '…', 12) AS snippet
               FROM source_text t JOIN source_files f ON f.id = t.source_file_id
               WHERE source_text MATCH ? ORDER BY rank LIMIT 20""", (a.query,))])
    elif a.cmd == "findings":
        _print([dict(f, evidence=[dict(e) for e in conn.execute(
            """SELECT s.file_name, e.source_locator, e.note FROM finding_evidence e
               JOIN source_files s ON s.id = e.source_file_id WHERE e.finding_id = ?""", (f["id"],))])
            for f in conn.execute("SELECT * FROM findings")])


if __name__ == "__main__":
    main()

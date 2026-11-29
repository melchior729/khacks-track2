"""Reviewer actions, order/evidence views, source resolution and publishing."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .db import ensure
from .extract import format_value, fraction, norm, number

FIELD_LABELS = {
    "net_mass": "Net mass", "recycled_content": "Recycled content",
    "material_carbon_intensity": "Material carbon intensity", "part_carbon_footprint": "Carbon footprint per part",
    "aluminium_origin": "Origin of aluminium", "country_of_manufacture": "Country of manufacture",
    "material_lot_reference": "Material lot", "iso9001_status": "ISO 9001 status",
}


# --- sources ---------------------------------------------------------------------------

def source_ref(conn, data_dir: Path, source_file_id: int, locator: str) -> dict:
    """Where to open a cited source: absolute path plus page or sheet/range. Reviewer-only."""
    s = conn.execute("SELECT file_name, archive_path FROM source_files WHERE id = ?", (source_file_id,)).fetchone()
    ref = dict(source_file_id=source_file_id, file_name=s["file_name"], archive_path=s["archive_path"],
               path=str(Path(data_dir) / s["archive_path"]), locator=locator,
               label=f"{s['file_name']} — {locator}", page=None, sheet=None, cell_range=None)
    if m := re.match(r"page (\d+)", locator):
        ref["page"] = int(m[1])
    elif m := re.match(r"(.+)!([A-Z]+\d+(?::[A-Z]+\d+)?)$", locator):
        ref["sheet"], ref["cell_range"] = m[1], m[2]
    return ref


def _src(row) -> dict:
    return dict(source_file_id=row["source_file_id"], source_locator=row["source_locator"])


# --- views -----------------------------------------------------------------------------

def evidence(conn, subject_key: str, field: str | None = None) -> list[dict]:
    sql = "SELECT * FROM evidence_panel WHERE subject_key = ?" + (" AND field = ?" if field else "")
    rows = conn.execute(sql + " ORDER BY field, scope, claim_id", (subject_key, field) if field else (subject_key,))
    return [dict(r, display=format_value(r["value_num"], r["value_text"], r["unit"])) for r in rows]


def order_view(conn, ref: str) -> dict:
    """Sales order by SO number or customer PO, with lines, linked documents, requirements and allocations."""
    so = conn.execute("""SELECT so.*, f.file_name FROM sales_orders so JOIN source_files f ON f.id = so.source_file_id
                         WHERE so.so_number = ? OR so.customer_po = ?""", (ref, ref)).fetchone()
    if not so:
        raise LookupError(f"no sales order {ref}")
    co = conn.execute("""SELECT co.*, f.file_name FROM customer_orders co JOIN source_files f ON f.id = co.source_file_id
                         WHERE co.id = ?""", (so["customer_order_id"],)).fetchone()
    lines = conn.execute("""
        SELECT sol.id, sol.product_code, sol.quantity, sol.uom, sol.source_file_id, sol.source_locator,
               col.quantity AS po_quantity, col.buyer_part_no, col.source_file_id AS po_source_file_id,
               col.source_locator AS po_source_locator
        FROM sales_order_lines sol LEFT JOIN customer_order_lines col ON col.id = sol.customer_order_line_id
        WHERE sol.sales_order_id = ?""", (so["id"],)).fetchall()
    reqs = conn.execute("""SELECT * FROM order_requirements
                           WHERE sales_order_id = ? OR sales_order_id IS NULL
                           ORDER BY id""", (so["id"],)).fetchall()
    return dict(
        so_number=so["so_number"], ack_date=so["ack_date"], acknowledgement=dict(file_name=so["file_name"], **_src(so)),
        customer_order=dict(customer_po=co["customer_po"], customer=co["customer_name"], po_date=co["po_date"],
                            requested_delivery=co["requested_delivery"],
                            passport_data_requested=bool(co["passport_data_requested"]),
                            passport_request_text=co["passport_request_text"], file_name=co["file_name"], **_src(co))
        if co else None,
        lines=[dict(l) for l in lines],
        requirements=[dict(r, follow_ups=[dict(f) for f in conn.execute(
            "SELECT * FROM follow_up_requests WHERE order_requirement_id = ?", (r["id"],))]) for r in reqs],
        lot_allocations=[dict(a) for a in conn.execute(
            """SELECT a.*, ml.lot_no FROM order_lot_allocations a JOIN material_lots ml ON ml.id = a.material_lot_id
               JOIN sales_order_lines sol ON sol.id = a.sales_order_line_id WHERE sol.sales_order_id = ?""", (so["id"],))],
    )


def unmatched_requirements(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM order_requirements WHERE sales_order_id IS NULL")]


# --- reviewer actions --------------------------------------------------------------------

def correct(conn, claim_id: int, corrected: str, reviewer: str, decision_id: int) -> int:
    """Record a reviewer-corrected value for an already-created decision.

    Adds a 'reviewer_corrected' claim beside the original (original claim and its citation
    stay untouched), re-points the decision at the correction, and keeps the corrected
    value out of the public passport until the reviewer publishes.
    Returns the new claim id.
    """
    with conn:
        c = conn.execute("SELECT * FROM claims WHERE id = ?", (claim_id,)).fetchone()
        if not c:
            raise LookupError(f"no claim {claim_id}")
        raw = norm(corrected)
        if c["value_num"] is not None:
            if raw.endswith("%"):
                num, unit = fraction(raw), "fraction"
            else:
                num = number(raw)
                if num is None:
                    raise ValueError(f"cannot read a number out of {corrected!r} for a numeric field")
                unit = c["unit"]
            txt = None
            if num == c["value_num"]:
                return c["id"]  # numerically the same value; nothing to correct
        else:
            num, unit, txt = None, None, raw  # text fields keep the correction as text
            if raw == c["value_text"]:
                return c["id"]
        new_id = conn.execute("""INSERT INTO claims (subject_type, subject_key, field, scope, value_num,
                                 value_text, unit, as_of, raw_value, source_status, source_note, review_status,
                                 extracted_by, source_file_id, source_locator)
                                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                              (c["subject_type"], c["subject_key"], c["field"], c["scope"], num, txt, unit,
                               c["as_of"], norm(corrected), "reviewer corrected value", None, "accepted",
                               "manual_transcription", c["source_file_id"],
                               f"{c['source_locator']} (corrected by {reviewer}, decision #{decision_id})")).lastrowid
        conn.execute("UPDATE review_decisions SET chosen_claim_id = ?, note = COALESCE(note, '') || ? WHERE id = ?",
                     (new_id, f" [corrected from claim {claim_id}: {norm(corrected)}]", decision_id))
        # keep exactly one accepted value on the board for this field: the correction wins,
        # every competing claim (original included) stays visible but marked rejected
        for t in conn.execute("SELECT id FROM claims WHERE subject_type = ? AND subject_key = ? AND field = ?",
                              (c["subject_type"], c["subject_key"], c["field"])):
            conn.execute("UPDATE claims SET review_status = 'rejected' WHERE id = ?", (t["id"],))
        conn.execute("UPDATE claims SET review_status = 'accepted' WHERE id = ?", (new_id,))
        conn.execute("UPDATE claims SET review_status = 'accepted' WHERE id = ?", (claim_id,))
        return new_id


def approve(conn, claim_id: int, reviewer: str, note: str | None = None) -> int:
    """Record the reviewer's choice of one claim for its subject/field/scope. Claims are not edited."""
    with conn:
        c = conn.execute("SELECT * FROM claims WHERE id = ?", (claim_id,)).fetchone()
        if not c:
            raise LookupError(f"no claim {claim_id}")
        if c["value_num"] is None and c["value_text"] is None:
            raise ValueError("cannot approve a claim with no value; record a follow-up instead")
        prev = conn.execute("""SELECT id, chosen_claim_id FROM review_decisions WHERE subject_type = ? AND subject_key = ?
                               AND field = ? AND scope = ? AND superseded_by IS NULL""",
                            (c["subject_type"], c["subject_key"], c["field"], c["scope"])).fetchall()
        did = conn.execute("""INSERT INTO review_decisions (subject_type, subject_key, field, scope, chosen_claim_id,
                              reviewer, note) VALUES (?,?,?,?,?,?,?)""",
                           (c["subject_type"], c["subject_key"], c["field"], c["scope"], claim_id, reviewer, note)).lastrowid
        for p in prev:
            conn.execute("UPDATE review_decisions SET superseded_by = ? WHERE id = ?", (did, p["id"]))
            if p["chosen_claim_id"] != claim_id:
                conn.execute("UPDATE claims SET review_status = 'pending_review' WHERE id = ?", (p["chosen_claim_id"],))
        conn.execute("UPDATE claims SET review_status = 'accepted' WHERE id = ?", (claim_id,))
        return did


def confirm_requirement_order(conn, requirement_id: int, so_number: str, reviewer: str) -> None:
    with conn:
        so = conn.execute("SELECT id FROM sales_orders WHERE so_number = ?", (so_number,)).fetchone()
        if not so:
            raise LookupError(f"no sales order {so_number}")
        conn.execute("""UPDATE order_requirements SET sales_order_id = ?, match_status = 'confirmed',
                        confirmed_by = ? WHERE id = ?""", (so["id"], reviewer, requirement_id))


def request_allocation(conn, requirement_id: int, requested_by: str, note: str | None = None) -> int:
    """Ask Production for the material allocation record behind a lot-level requirement.

    The requirement stays pending_review and no allocation row is created.
    """
    with conn:
        r = conn.execute("""SELECT r.*, so.so_number FROM order_requirements r
                            LEFT JOIN sales_orders so ON so.id = r.sales_order_id WHERE r.id = ?""",
                         (requirement_id,)).fetchone()
        if not r:
            raise LookupError(f"no requirement {requirement_id}")
        if r["sales_order_id"] is None:
            raise ValueError("confirm which order this requirement belongs to first")
        qty = f"{r['quantity']:g} units of " if r["quantity"] else ""
        note = note or (f"Please provide the material allocation record: which aluminium lots go into "
                        f"{qty}{r['so_number']}, so lot-level {r['field'].replace('_', ' ')} can be reported.")
        return ensure(conn, "follow_up_requests",
                      dict(order_requirement_id=requirement_id, request_type="material_allocation_record"),
                      dict(to_department="Production", note=note, requested_by=requested_by,
                           source_file_id=r["source_file_id"], source_locator=r["source_locator"]))


# --- publishing ----------------------------------------------------------------------------
# Public-face labels by document type: the passport only names *what* backs a value
# (never file paths, locators or reviewer detail, which stay behind reviewer login).
PUBLIC_LABELS = {
    "product_spec_sheet": "Avonbrook released product specification",
    "order_acknowledgement": "Order acknowledgement document",
    "supplier_datasheet": "Supplier technical data sheet",
    "passport_draft": "Internal draft workbook",
}
DEFAULT_PUBLIC_LABEL = "Company source document"

def publish(conn, product_code: str, published_by: str) -> dict:
    """Snapshot the approved product fields under the product's public path."""
    with conn:
        product = conn.execute("SELECT code, description FROM products WHERE code = ?", (product_code,)).fetchone()
        if not product:
            raise LookupError(f"no product {product_code}")
        approved = conn.execute("""
            SELECT d.id AS decision_id, c.*, s.document_type AS doc_type
            FROM review_decisions d JOIN claims c ON c.id = d.chosen_claim_id
            JOIN source_files s ON s.id = c.source_file_id
            WHERE d.subject_type = 'product' AND d.subject_key = ? AND d.superseded_by IS NULL
            ORDER BY c.field""", (product_code,)).fetchall()
        version = conn.execute("SELECT COALESCE(MAX(version), 0) + 1 FROM passport_publications WHERE product_code = ?",
                               (product_code,)).fetchone()[0]
        path = f"/passport/{product_code}"
        fields = [dict(field=a["field"], label=FIELD_LABELS.get(a["field"], a["field"]),
                       value=a["value_num"] if a["value_num"] is not None else a["value_text"], unit=a["unit"],
                       display=format_value(a["value_num"], a["value_text"], a["unit"]),
                       source=PUBLIC_LABELS.get(a["doc_type"], DEFAULT_PUBLIC_LABEL))
                  for a in approved]
        pub_id = conn.execute("""INSERT INTO passport_publications (product_code, public_path, version, published_by,
                                 payload_json) VALUES (?,?,?,?,'{}')""",
                              (product_code, path, version, published_by)).lastrowid
        published_at = conn.execute("SELECT published_at FROM passport_publications WHERE id = ?", (pub_id,)).fetchone()[0]
        payload = dict(product=dict(code=product["code"], description=product["description"]), public_path=path,
                       version=version, published_at=published_at, fields=fields)
        conn.execute("UPDATE passport_publications SET payload_json = ? WHERE id = ?",
                     (json.dumps(payload, ensure_ascii=False), pub_id))
        for a, f in zip(approved, fields):
            conn.execute("""INSERT INTO published_fields (publication_id, field, value_num, value_text, unit,
                            display_value, public_source_label, claim_id, decision_id) VALUES (?,?,?,?,?,?,?,?,?)""",
                         (pub_id, a["field"], a["value_num"], a["value_text"], a["unit"], f["display"],
                          f["source"], a["id"], a["decision_id"]))
        return dict(publication_id=pub_id, **payload)


def public_passport(conn, product_code: str) -> dict | None:
    """What the public route serves: the latest snapshot's payload, nothing else."""
    row = conn.execute("""SELECT payload_json FROM passport_publications WHERE product_code = ?
                          ORDER BY version DESC LIMIT 1""", (product_code,)).fetchone()
    return json.loads(row[0]) if row else None

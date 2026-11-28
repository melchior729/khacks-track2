"""Preload the AMB-230 records from the event download.

Values are read from the files themselves; only the two scanned pages (no text layer)
use a manual transcription, marked extracted_by='manual_transcription'.
"""
from __future__ import annotations

import re
from pathlib import Path

from .db import add_claim, ensure, index_text, register_source
from .extract import (PdfPage, country_en, fraction, is_missing, iso_date, key, norm, number,
                      row_locator, xlsx_rows)

A = "Avonbrook/"
SPEC = A + "04_Engineering/Specs/AMB-230_Product_Spec_Sheet.pdf"
DPP_DRAFT = A + "05_Trade/EU_DPP/DPP_Data_Draft_AMB-230_Paul.xlsx"
CUSTOMER_PO = A + "02_Sales/LindqvistHaag/LH-BE-2026-0311.pdf"
ORDER_ACK = A + "02_Sales/LindqvistHaag/SO-26-0388_Ack_LH.pdf"
ASL = A + "03_Purchasing/AP/Approved_Supplier_List_2025-11.xlsx"
RECEIVING_LOG = A + "06_Quality/Records/Inspection/receiving_log_2026.xlsx"
INVOICE = A + "03_Purchasing/Alumarel_FR/Facture_FA-26-0418.pdf"
DELIVERY_SLIP = A + "03_Purchasing/Alumarel_FR/Bon_de_livraison_BL-26-0611.jpg"
MILL_CERT = A + "03_Purchasing/Alumarel_FR/Certificat_usine_CU-26-0611.pdf"
ISO_CERT = A + "03_Purchasing/Alumarel_FR/Certificat_ISO9001_Alumarel.pdf"
ISO_LETTER = A + "03_Purchasing/Alumarel_FR/Lettre_renouvellement_ISO_reporte.pdf"
FAI_REPORT = A + "06_Quality/Records/Inspection/FAI_AMB-230_CMM_printout.pdf"
CAL_REGISTER = A + "06_Quality/Records/Calibration/Calibration_Register_2026.xlsx"

MAIN_RECEIPTS = ("RCV-26-032",)
EXTRA_RECEIPTS = ("RCV-26-017", "RCV-26-056")  # three-lot comparison

# Scanned pages have no text layer. Transcribed by the team from the page image.
ISO_CERT_TRANSCRIPTION = dict(
    cert_no="QC-EX-5521", standard="ISO 9001:2015", registrar="Registraire Exemple inc.",
    valid_from="2023-07-01", valid_to="2026-06-30", certified_org="Alumarel inc.",
    site_name="Saint-Hyacinthe", address="3880, rue des Tôliers, Saint-Hyacinthe (Québec) J2R 9Z9",
    scope_text="Extrusion, découpe et distribution de profilés d'aluminium")
FAI_TRANSCRIPTION = dict(
    job_no="J-26-0611", part="AMB-230 Rev A", inspection_date="2026-09-24", operator="C. Ferreira",
    machine_label="CMM-01", calibration_reference=None,
    remark="First-article inspection printout from the shop CMM. No calibration reference noted.")


class Ctx:
    def __init__(self, conn, data_dir: Path, mode: str = "preload"):
        self.conn, self.data_dir, self.mode = conn, Path(data_dir), mode

    def path(self, archive_path: str) -> Path:
        return self.data_dir / archive_path

    def source(self, archive_path: str, document_type: str, public_label: str | None = None) -> int:
        return register_source(self.conn, self.data_dir, archive_path, document_type,
                               self.mode, public_label)[0]

    def supplier_code(self, text: str) -> str:
        """Match a supplier by the first word of its name ('Alumarel inc.' -> 'alumarel')."""
        k = key(text)
        for row in self.conn.execute("SELECT code, name FROM suppliers"):
            if key(row["name"]).split()[0] in k:
                return row["code"]
        raise LookupError(f"no supplier matches {text!r}; load the approved supplier list first")

    def lot_id(self, supplier_code: str, lot_no: str, material_code=None, source_id=None, locator=None):
        row = self.conn.execute("SELECT id FROM material_lots WHERE supplier_code = ? AND lot_no = ?",
                                (supplier_code, lot_no)).fetchone()
        if row or source_id is None:
            return row["id"] if row else None
        return ensure(self.conn, "material_lots", dict(supplier_code=supplier_code, lot_no=lot_no),
                      dict(material_code=material_code, source_file_id=source_id, source_locator=locator))


def _header_index(values) -> dict[str, int]:
    return {key(v): i for i, v in enumerate(values) if v is not None}


def _status_word(v) -> str | None:
    if is_missing(v):
        return None
    m = re.search(r"\b(valid|expired|in progress|pending|suspended|withdrawn)\b", str(v), re.I)
    return m.group(1).lower() if m else norm(v)


# --- loaders ------------------------------------------------------------------------------

def load_supplier_list(ctx: Ctx):
    sid = ctx.source(ASL, "approved_supplier_list")
    rows = list(xlsx_rows(ctx.path(ASL), "ASL"))
    as_of = next((m[1] for _, v, _ in rows[:4] for c in v if c and (m := re.search(r"Rev (\d{4}-\d{2})", str(c)))), None)
    hdr_row = next(r for r, v, _ in rows if key(v[0]) == "code")
    h = _header_index(rows[hdr_row - 1][1])
    for r, v, _ in rows[hdr_row:]:
        if is_missing(v[0]) or is_missing(v[h["supplier"]]):
            continue  # blank rows and footnotes
        loc = row_locator("ASL", r, "A", "M")
        code = norm(v[0])
        ensure(ctx.conn, "suppliers", dict(code=code),
               dict(name=norm(v[h["supplier"]]), location=norm(v[h["location"]]),
                    commodity=norm(v[h["commodity"]]), asl_cert_no=norm(v[h["cert no."]]) or None,
                    source_file_id=sid, source_locator=loc), id_col="code")
        index_text(ctx.conn, sid, loc, " | ".join(norm(c) for c in v if c is not None))
        common = dict(subject_type="supplier", subject_key=code, scope="supplier", source_file_id=sid,
                      source_locator=loc, extracted_by="rules", as_of=as_of)
        add_claim(ctx.conn, field="asl_status", value_text=norm(v[h["status"]]) or None,
                  raw_value=norm(v[h["status"]]), source_note=f"Approved supplier list rev {as_of} (historical)",
                  **common)
        iso = v[h["iso 9001 status"]]
        add_claim(ctx.conn, field="iso9001_status", value_text=_status_word(iso), raw_value=norm(iso),
                  source_note=f"Approved supplier list rev {as_of}", **common)


def load_spec_sheet(ctx: Ctx):
    sid = ctx.source(SPEC, "product_spec_sheet", "Avonbrook product specification sheet")
    pg = PdfPage(ctx.path(SPEC))
    index_text(ctx.conn, sid, "page 1", pg.text)
    f, txt = pg.fields(), pg.flat_text
    grab = lambda pat: (m.group(1).strip() if (m := re.search(pat, txt)) else None)  # noqa: E731
    code = f["part number"]
    drawing = f.get("drawing", "")
    dm = re.match(r"(.+?)\s+Rev\s+(\S+)", drawing)
    ensure(ctx.conn, "products", dict(code=code), dict(
        description=f.get("description"), buyer_part_no=f.get("customer p/n"),
        drawing_no=dm[1] if dm else drawing, drawing_rev=dm[2] if dm else None,
        material=grab(r"Material:\s*(.*?)\s*Fasteners:"), fasteners=grab(r"Fasteners:\s*(.*?)\s*Filler:"),
        filler_metal=grab(r"Filler:\s*(\S+)"), finish=grab(r"Finish:\s*(.*?)\s*Mass:"),
        hs_code_suggested=grab(r"HS Code\s*([\d.]+)") or f.get("hs code"),
        source_file_id=sid, source_locator="page 1"), id_col="code")
    if m := re.search(r"Mass:\s*([\d.,]+)\s*(kg)", txt):
        add_claim(ctx.conn, subject_type="product", subject_key=code, field="net_mass", scope="product",
                  value_num=number(m[1]), unit="kg", raw_value=m.group(0), source_file_id=sid,
                  source_locator="page 1", extracted_by="rules", as_of=iso_date(f.get("date")))


# Draft workbook rows -> (field, kind). Matched on the row label, not the row number.
DRAFT_FIELDS = {
    "mass (net)": ("net_mass", "num"),
    "recycled content": ("recycled_content", "fraction"),
    "carbon footprint - aluminium": ("material_carbon_intensity", "num"),
    "carbon footprint - per part": ("part_carbon_footprint", "num"),
    "origin of aluminium": ("aluminium_origin", "text"),
    "country of manufacture": ("country_of_manufacture", "text"),
    "supplier certificates": ("iso9001_status", "supplier_status"),
    "lot / batch reference": ("material_lot_reference", "text"),
}


def load_passport_draft(ctx: Ctx):
    sid = ctx.source(DPP_DRAFT, "passport_draft")
    rows = list(xlsx_rows(ctx.path(DPP_DRAFT), "DPP fields"))
    product = re.search(r"\b([A-Z]{2,4}-\d{3})\b", str(rows[0][1][0]))[1]
    for r, v, _ in rows:
        label = key(v[1]) if len(v) > 1 else ""
        if label not in DRAFT_FIELDS:
            continue
        field, kind = DRAFT_FIELDS[label]
        value, unit, status, cited, comment = v[2], v[3], v[5], v[4], v[6]
        loc = row_locator("DPP fields", r, "B", "G")
        index_text(ctx.conn, sid, loc, " | ".join(norm(c) for c in v if c is not None))
        note = "; ".join(f"{k}: {norm(x)}" for k, x in (("cited source", cited), ("comment", comment)) if not is_missing(x))
        claim = dict(subject_type="product", subject_key=product, scope="product", field=field,
                     raw_value=norm(value), source_status=norm(status) or None, source_note=note or None,
                     source_file_id=sid, source_locator=loc, extracted_by="rules")
        if is_missing(value):
            claim.update(unit=norm(unit) or ("fraction" if kind == "fraction" else None))
        elif kind == "num":
            claim.update(value_num=number(value), unit=norm(unit) or None)
        elif kind == "fraction":
            claim.update(value_num=fraction(value), unit="fraction")
        elif kind == "supplier_status":
            claim.update(subject_type="supplier", subject_key=ctx.supplier_code(value), scope="supplier",
                         value_text=_status_word(re.search(r"\((.*?)\)", str(value))[1]))
        else:
            claim.update(value_text=norm(value))
        add_claim(ctx.conn, **claim)


def load_customer_po(ctx: Ctx):
    sid = ctx.source(CUSTOMER_PO, "customer_po")
    pg = PdfPage(ctx.path(CUSTOMER_PO))
    index_text(ctx.conn, sid, "page 1", pg.text)
    f = pg.fields()
    passport_line = next((norm(l) for l in pg.text.splitlines() if "passport" in l.lower()), None)
    co_id = ensure(ctx.conn, "customer_orders", dict(customer_po=f["po number"]), dict(
        customer_name=pg.issuer(), po_date=iso_date(f.get("date")),
        requested_delivery=iso_date(f.get("requested delivery")),
        passport_data_requested=int(passport_line is not None), passport_request_text=passport_line,
        source_file_id=sid, source_locator="page 1"))
    for line in pg.table("Item"):
        item = norm(line["item"])
        buyer_pn = line.get("description", "").splitlines()[0].strip() or None
        ensure(ctx.conn, "customer_order_lines", dict(customer_order_id=co_id, product_code=item), dict(
            buyer_part_no=buyer_pn, quantity=number(line["quantity"]), uom="pcs",
            source_file_id=sid, source_locator=f"page 1, Order Details, item {item}"))


def load_order_ack(ctx: Ctx):
    sid = ctx.source(ORDER_ACK, "order_acknowledgement")
    pg = PdfPage(ctx.path(ORDER_ACK))
    index_text(ctx.conn, sid, "page 1", pg.text)
    f = pg.fields()
    po = f.get("your reference")
    co = ctx.conn.execute("SELECT id FROM customer_orders WHERE customer_po = ?", (po,)).fetchone()
    so_id = ensure(ctx.conn, "sales_orders", dict(so_number=f["our reference"]), dict(
        customer_order_id=co["id"] if co else None, customer_po=po, ack_date=iso_date(f.get("date")),
        source_file_id=sid, source_locator="page 1"))
    for line in pg.table("Item"):
        item = norm(line["item"])
        col = co and ctx.conn.execute(
            "SELECT id FROM customer_order_lines WHERE customer_order_id = ? AND product_code = ?",
            (co["id"], item)).fetchone()
        loc = f"page 1, Order Details, item {item}"
        ensure(ctx.conn, "sales_order_lines", dict(sales_order_id=so_id, product_code=item), dict(
            customer_order_line_id=col["id"] if col else None, quantity=number(line["quantity"]),
            uom="pcs", source_file_id=sid, source_locator=loc))
        if mass := line.get("mass"):
            add_claim(ctx.conn, subject_type="product", subject_key=item, field="net_mass", scope="product",
                      value_num=number(mass), unit="kg", raw_value=norm(mass), source_file_id=sid,
                      source_locator=f"{loc}, Mass", extracted_by="rules", as_of=iso_date(f.get("date")))


def load_receipts(ctx: Ctx, receipt_nos=MAIN_RECEIPTS + EXTRA_RECEIPTS):
    sid = ctx.source(RECEIVING_LOG, "receiving_log")
    rows = list(xlsx_rows(ctx.path(RECEIVING_LOG), "Receiving 2026"))
    hdr_row = next(r for r, v, _ in rows if key(v[0]) == "rcv no.")
    h = _header_index(rows[hdr_row - 1][1])
    col = lambda v, name: v[h[name]]  # noqa: E731
    for r, v, _ in rows[hdr_row:]:
        if norm(v[0]) not in receipt_nos:
            continue
        loc = row_locator("Receiving 2026", r, "A", "O")
        index_text(ctx.conn, sid, loc, " | ".join(norm(c) for c in v if c is not None))
        supplier = ctx.supplier_code(col(v, "supplier"))
        material = norm(col(v, "item"))
        lot_id = ctx.lot_id(supplier, norm(col(v, "heat / lot")), material, sid, loc)
        notes = norm(col(v, "notes"))
        slip = re.search(r"BL-\d{2}-\d{4}", notes)
        ensure(ctx.conn, "receipts", dict(receipt_no=norm(v[0])), dict(
            receipt_date=iso_date(col(v, "date")), supplier_code=supplier, supplier_po=norm(col(v, "po")) or None,
            material_code=material, description=norm(col(v, "description")) or None, material_lot_id=lot_id,
            qty_received=number(col(v, "qty")), uom=norm(col(v, "uom")) or None,
            invoice_no=norm(col(v, "supplier doc")) or None, delivery_slip_no=slip[0] if slip else None,
            origin=None if is_missing(col(v, "origin")) else norm(col(v, "origin")),
            inspection=norm(col(v, "inspection")) or None, received_by=norm(col(v, "received by")) or None,
            source_file_id=sid, source_locator=loc))


def load_invoice(ctx: Ctx):
    sid = ctx.source(INVOICE, "supplier_invoice")
    pg = PdfPage(ctx.path(INVOICE))
    index_text(ctx.conn, sid, "page 1", pg.text)
    f = pg.fields()
    supplier = ctx.supplier_code(pg.issuer())
    inv_no = f["numero de facture"]
    inv_id = ensure(ctx.conn, "supplier_invoices", dict(supplier_code=supplier, invoice_no=inv_no), dict(
        invoice_date=iso_date(f.get("date de facturation")), supplier_po=f.get("bon de commande client"),
        currency=f.get("devise"), source_file_id=sid, source_locator="page 1"))
    for line in pg.table("Code article"):
        lot_no = norm(line.get("lot"))
        if is_missing(lot_no) or lot_no == "-":
            continue  # freight and other non-material lines
        material = re.sub(r"\s+", "", line["code article"])
        loc = f"page 1, Détail des articles facturés, {material} lot {lot_no}"
        lot_id = ctx.lot_id(supplier, lot_no, material, sid, loc)
        rcpt = ctx.conn.execute(
            "SELECT id, receipt_no FROM receipts WHERE invoice_no = ? AND supplier_code = ? AND material_lot_id = ?",
            (inv_no, supplier, lot_id)).fetchone()
        ensure(ctx.conn, "supplier_invoice_lines", dict(invoice_id=inv_id, material_code=material, material_lot_id=lot_id),
               dict(qty_billed=number(line.get("quantite")), uom=norm(line.get("unite")) or None,
                    receipt_id=rcpt["id"] if rcpt else None,
                    match_basis=f"invoice {inv_no} + supplier {supplier} + lot {lot_no} = {rcpt['receipt_no']}" if rcpt else None,
                    source_file_id=sid, source_locator=loc))


def load_delivery_slip(ctx: Ctx):
    sid = ctx.source(DELIVERY_SLIP, "delivery_slip")
    slip_no = re.search(r"BL-\d{2}-\d{4}", DELIVERY_SLIP)[0]
    rcpt = ctx.conn.execute("SELECT id, receipt_no, supplier_code, source_locator FROM receipts WHERE delivery_slip_no = ?",
                            (slip_no,)).fetchone()
    if not rcpt:
        raise LookupError(f"no receipt cites delivery slip {slip_no}; load the receiving log first")
    ensure(ctx.conn, "delivery_slips", dict(supplier_code=rcpt["supplier_code"], slip_no=slip_no), dict(
        receipt_id=rcpt["id"], match_basis=f"receiving log notes on {rcpt['receipt_no']} ({rcpt['source_locator']}) cite {slip_no}",
        source_file_id=sid, source_locator="image"))


def load_mill_certificate(ctx: Ctx):
    sid = ctx.source(MILL_CERT, "mill_certificate", "Supplier mill certificate")
    pg = PdfPage(ctx.path(MILL_CERT))
    index_text(ctx.conn, sid, "page 1", pg.text)
    f = pg.fields()
    supplier = ctx.supplier_code(pg.issuer())
    lot_no = f["numero de lot"]
    lot_id = ctx.lot_id(supplier, lot_no, None, sid, "page 1, Numéro de lot")
    ensure(ctx.conn, "mill_certificates", dict(supplier_code=supplier, cert_no=f["numero de certificat"]), dict(
        material_lot_id=lot_id, issue_date=iso_date(f.get("date d'emission")), grade=f.get("alliage / etat"),
        source_file_id=sid, source_locator="page 1"))
    common = dict(subject_type="material_lot", subject_key=lot_no, scope="material_lot", source_file_id=sid,
                  extracted_by="rules", as_of=iso_date(f.get("date d'emission")))
    if raw := f.get("contenu recycle"):
        add_claim(ctx.conn, field="recycled_content", value_num=fraction(raw), unit="fraction", raw_value=raw,
                  source_locator="page 1, Contenu recyclé", **common)
    if raw := f.get("billette"):
        m = re.search(r"Coulée\s+(?:aux|au|en|à)\s+(.+?)(?:\s*\(|$)", raw)
        add_claim(ctx.conn, field="casting_country", value_text=country_en(m[1]) if m else raw, raw_value=raw,
                  source_locator="page 1, Billette", **common)
    if raw := f.get("lieu d'extrusion"):
        add_claim(ctx.conn, field="extrusion_location", value_text=raw, raw_value=raw,
                  source_locator="page 1, Lieu d'extrusion", **common)


def load_iso_certificate(ctx: Ctx):
    sid = ctx.source(ISO_CERT, "supplier_iso_certificate", "Supplier ISO 9001 certificate")
    t = ISO_CERT_TRANSCRIPTION
    supplier = ctx.supplier_code(t["certified_org"])
    index_text(ctx.conn, sid, "page 1", "[transcribed scan] " + " | ".join(str(x) for x in t.values() if x))
    site_id = ensure(ctx.conn, "supplier_sites", dict(supplier_code=supplier, site_name=t["site_name"]),
                     dict(address=t["address"], source_file_id=sid, source_locator="page 1, Organisme certifié"))
    ensure(ctx.conn, "supplier_certifications", dict(cert_no=t["cert_no"]), dict(
        supplier_site_id=site_id, standard=t["standard"], registrar=t["registrar"], valid_from=t["valid_from"],
        valid_to=t["valid_to"], scope_text=t["scope_text"], extracted_by="manual_transcription",
        source_file_id=sid, source_locator="page 1"))


def load_iso_letter(ctx: Ctx):
    sid = ctx.source(ISO_LETTER, "supplier_letter")
    pg = PdfPage(ctx.path(ISO_LETTER))
    index_text(ctx.conn, sid, "page 1", pg.text)
    f = pg.fields()
    supplier = ctx.supplier_code(pg.issuer())
    cert_no = re.search(r"[A-Z]{2}-[A-Z]{2}-\d{4}", f.get("numero de certificat", ""))[0]
    expired = re.search(r"[^.]*\béchu\b[^.]*", pg.flat_text)
    expiry = f.get("echeance du certificat precedent")
    audit = f.get("nouvelle date d'audit prevue")
    add_claim(ctx.conn, subject_type="supplier", subject_key=supplier, field="iso9001_status", scope="supplier",
              value_text="expired" if expired else None, raw_value=norm(expired[0]) if expired else None,
              as_of=iso_date(f.get("date")), source_file_id=sid, source_locator="page 1", extracted_by="rules",
              source_note=f"Certificate {cert_no} expired {expiry}; renewal audit postponed to {audit}")


def load_track3(ctx: Ctx):
    """Audit-entry reuse: FAI printout vs calibration register -> proposed asset-match finding."""
    fai_sid = ctx.source(FAI_REPORT, "inspection_report")
    t = FAI_TRANSCRIPTION
    index_text(ctx.conn, fai_sid, "page 1", "[transcribed scan] " + " | ".join(str(x) for x in t.values() if x))
    ensure(ctx.conn, "inspection_records", dict(job_no=t["job_no"], source_file_id=fai_sid), dict(
        part=t["part"], inspection_date=t["inspection_date"], operator=t["operator"],
        machine_label=t["machine_label"], calibration_reference=t["calibration_reference"],
        extracted_by="manual_transcription", source_locator="page 1"))
    product = t["part"].split()[0]

    cal_sid = ctx.source(CAL_REGISTER, "calibration_register")
    rows = list(xlsx_rows(ctx.path(CAL_REGISTER), "Register"))
    hdr_row = next(r for r, v, _ in rows if key(v[0]) == "id")
    h = _header_index(rows[hdr_row - 1][1])
    for r, v, _ in rows[hdr_row:]:
        if is_missing(v[0]) or key(product) not in key(v[h["used for"]]):
            continue
        loc = row_locator("Register", r, "A", "J")
        index_text(ctx.conn, cal_sid, loc, " | ".join(norm(c) for c in v if c is not None))
        asset = norm(v[0])
        ensure(ctx.conn, "calibration_assets", dict(asset_id=asset), dict(
            instrument=norm(v[h["instrument"]]), used_for=norm(v[h["used for"]]), last_cal=norm(v[h["last cal"]]) or None,
            due=iso_date(v[h["due"]]), status=norm(v[h["status"]]) or None, certificate=norm(v[h["certificate"]]) or None,
            notes=norm(v[h["notes"]]) or None, source_file_id=cal_sid, source_locator=loc))
        fid = ensure(ctx.conn, "findings", dict(finding_type="asset_match_needs_review",
                                                 subject=f"{t['machine_label']} = {asset}?"), dict(
            detail=(f"FAI for job {t['job_no']} ({t['part']}) was measured on '{t['machine_label']}' with no calibration "
                    f"reference. Calibration register asset {asset} '{norm(v[h['instrument']])}' is used for "
                    f"'{norm(v[h['used for']])}', status {norm(v[h['status']])}. Confirm they are the same machine.")))
        ensure(ctx.conn, "finding_evidence", dict(finding_id=fid, source_file_id=fai_sid, source_locator="page 1"),
               dict(note=f"machine label {t['machine_label']}, no calibration reference"), id_col="finding_id")
        ensure(ctx.conn, "finding_evidence", dict(finding_id=fid, source_file_id=cal_sid, source_locator=loc),
               dict(note=f"asset {asset}, used for {norm(v[h['used for']])}"), id_col="finding_id")


def preload(conn, data_dir: Path, extra_lots: bool = True, track3: bool = True):
    ctx = Ctx(conn, data_dir)
    receipts = MAIN_RECEIPTS + (EXTRA_RECEIPTS if extra_lots else ())
    with conn:
        load_supplier_list(ctx)
        load_spec_sheet(ctx)
        load_passport_draft(ctx)
        load_customer_po(ctx)
        load_order_ack(ctx)
        load_receipts(ctx, receipts)
        load_invoice(ctx)
        load_delivery_slip(ctx)
        load_mill_certificate(ctx)
        load_iso_certificate(ctx)
        load_iso_letter(ctx)
        if track3:
            load_track3(ctx)

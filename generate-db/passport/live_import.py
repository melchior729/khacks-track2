"""Live import of documents during the demo: buyer follow-up email, supplier data sheet.

The LLM only locates values and quotes them. Every quote is checked against the source
text, numbers are parsed by code from the quoted text, and locators are built by code,
so a re-import produces the same rows.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from . import llm
from .db import add_claim, ensure, index_text, register_source
from .extract import PdfPage, eml, fraction, iso_date, key, norm, number
from .preload import Ctx

log = logging.getLogger(__name__)

FIELDS = {"recycled_content", "material_carbon_intensity", "part_carbon_footprint", "net_mass",
          "aluminium_origin", "substances_of_concern"}
SCOPES = {"product", "material_lot", "order", "supplier_typical"}
FIELD_LABELS = {"recycled_content": "Recycled content", "material_carbon_intensity": "Material carbon intensity",
                "part_carbon_footprint": "Finished-part carbon footprint", "net_mass": "Net mass",
                "aluminium_origin": "Aluminium origin", "substances_of_concern": "Substances of concern"}


class GroundingError(ValueError):
    pass


def grounded(quote, text) -> bool:
    return bool(quote) and key(quote) in key(text)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n{2,}", text) if s.strip()]


def run_extractor(mode: str, rules_fn, llm_fn) -> tuple[dict, str]:
    """Extract with the model, its replay, or the offline rules path.

    mode=rules: deterministic, no network, stamped 'rules'. mode=llm/auto: replay if a
    capture matches, else live; errors propagate — auto never falls back to rules, so a
    missing key or replay miss fails closed instead of silently degrading provenance.
    """
    if mode not in ("auto", "llm", "rules"):
        raise ValueError(f"extractor must be auto, llm or rules, not {mode!r}")
    if mode == "rules":
        return rules_fn(), "rules"
    try:
        data = llm_fn()
        stamp = (f"replay of llm:{llm.model_name()}" if llm.replay_active()
                 else f"llm:{llm.model_name()}")
        return data, stamp
    except (llm.LLMError, GroundingError):      # auto fail-closed == llm fail-closed
        raise


# --- buyer email -------------------------------------------------------------------------

EMAIL_SYSTEM = ("You extract data requirements from a customer email to a manufacturer preparing an EU "
                "Digital Product Passport. Reply with JSON only. Copy quotes exactly from the email.")
EMAIL_PROMPT = """Email subject: {subject}
From: {sender}

Body:
<<<
{body}
>>>

Return JSON:
{{"requirements": [{{
    "field": one of {fields},
    "required_scope": one of {scopes}  (material_lot = values per actual material lot used),
    "quantity": number of units the requirement covers, or null,
    "requires_supplier_document": true if the buyer wants supporting documents from the material supplier,
    "evidence_quote": the exact sentence from the body that states the requirement
  }}],
 "order_references": [order or PO numbers copied exactly from the email; [] if none]}}"""


def email_rules(subject: str, body: str) -> dict:
    qty = re.search(r"(\d[\d,]*)\s*(?:pcs|pieces|units|brackets)\b", body, re.I)
    reqs = []
    for s in sentences(body):
        if re.search(r"recycled content", s, re.I) and re.search(r"\b(need|require|request)", s, re.I):
            reqs.append(dict(field="recycled_content",
                             required_scope="material_lot" if re.search(r"\blots?\b", s, re.I) else "product",
                             quantity=number(qty[1].replace(",", "")) if qty else None,
                             requires_supplier_document=bool(re.search(r"source document|documentation|certificate", s, re.I)),
                             evidence_quote=s))
    refs = re.findall(r"\b(?:SO-\d{2}-\d{4}|[A-Z]{2}-[A-Z]{2}-\d{4}-\d{4})\b", f"{subject}\n{body}")
    return {"requirements": reqs, "order_references": refs}


def email_llm(subject: str, sender: str, body: str) -> dict:
    out = llm.chat_json(EMAIL_SYSTEM, EMAIL_PROMPT.format(
        subject=subject, sender=sender, body=body, fields=sorted(FIELDS), scopes=sorted(SCOPES)))
    reqs = []
    for r in out.get("requirements") or []:
        if r.get("field") not in FIELDS or r.get("required_scope") not in SCOPES:
            log.warning("dropping LLM requirement with unknown field/scope: %s", r)
            continue
        if not grounded(r.get("evidence_quote"), body):
            log.warning("dropping ungrounded LLM requirement: %s", r)
            continue
        q = r.get("quantity")
        if q is not None and not re.search(rf"\b{int(float(q))}\b", body):
            r["quantity"] = None  # a quantity the email does not state is not kept
        reqs.append(r)
    if not reqs:
        raise GroundingError("LLM returned no requirement grounded in the email body")
    refs = [x for x in out.get("order_references") or [] if grounded(x, f"{subject}\n{body}")]
    return {"requirements": reqs, "order_references": refs}


def candidate_orders(conn, sender: str, body: str, quantity, refs) -> list[str]:
    rows = conn.execute("""
        SELECT so.so_number, co.customer_po, co.customer_name, sol.quantity
        FROM sales_orders so
        JOIN customer_orders co ON co.id = so.customer_order_id
        JOIN sales_order_lines sol ON sol.sales_order_id = so.id""").fetchall()
    hay = key(f"{sender} {body}")
    cust = [r for r in rows if key(r["customer_name"]).split()[0] in hay]
    for subset in ([r for r in cust or rows if r["so_number"] in refs or r["customer_po"] in refs],
                   [r for r in cust if quantity is not None and r["quantity"] == quantity],
                   cust):
        if subset:
            return sorted({r["so_number"] for r in subset})
    return []


def import_buyer_email(ctx: Ctx, archive_path: str, extractor: str) -> dict:
    sid, new = register_source(ctx.conn, ctx.data_dir, archive_path, "email", "live")
    if not new:
        return dict(source_file_id=sid, new_source=False, skipped="identical file already imported")
    headers, body = eml(ctx.path(archive_path))
    subject, sender = headers.get("subject", ""), headers.get("from", "")
    index_text(ctx.conn, sid, "email body", f"Subject: {subject}\nFrom: {sender}\n\n{body}")
    data, by = run_extractor(extractor, lambda: email_rules(subject, body),
                             lambda: email_llm(subject, sender, body))
    created = []
    for r in data["requirements"]:
        qty = r.get("quantity")
        cands = candidate_orders(ctx.conn, sender, body, qty, data["order_references"])
        so = ctx.conn.execute("SELECT id FROM sales_orders WHERE so_number = ?", (cands[0],)).fetchone() \
            if len(cands) == 1 else None
        scope_txt = {"material_lot": "per material lot used", "product": "for the product",
                     "order": "for the order", "supplier_typical": "as supplier typical values"}[r["required_scope"]]
        desc = (f"{FIELD_LABELS[r['field']]} {scope_txt}"
                + (f" in the {qty:g} units" if qty else "")
                + (", backed by supplier documentation" if r.get("requires_supplier_document") else "")
                + f'. Buyer: "{norm(r["evidence_quote"])}"')
        rid = ensure(ctx.conn, "order_requirements", dict(source_file_id=sid, field=r["field"]), dict(
            sales_order_id=so["id"] if so else None, match_status="matched" if so else "needs_confirmation",
            match_candidates=json.dumps(cands), required_scope=r["required_scope"], quantity=qty,
            requires_supplier_document=int(bool(r.get("requires_supplier_document"))), description=desc,
            status="pending_review", extracted_by=by, source_locator="email body"))
        created.append(dict(requirement_id=rid, field=r["field"], scope=r["required_scope"],
                            sales_order=cands[0] if so else None, candidates=cands))
    return dict(source_file_id=sid, new_source=True, extracted_by=by, requirements=created)


# --- supplier data sheet ------------------------------------------------------------------

TYPICAL = {"contenu recycle typique": ("recycled_content", "Contenu recyclé typique"),
           "empreinte carbone typique": ("material_carbon_intensity", "Empreinte carbone typique")}
LOT_COLUMNS = {"contenu recycle": ("recycled_content", "Contenu recyclé"),
               "empreinte carbone": ("material_carbon_intensity", "Empreinte carbone")}
SHEET_SYSTEM = ("You read French supplier technical data sheets for aluminium. Reply with JSON only. "
                "Copy every raw_value and lot number exactly as printed; do not convert or translate them.")
SHEET_PROMPT = """Page text:
<<<
{text}
>>>

Tables detected on the page (rows of cells):
{tables}

Return JSON:
{{"supplier_typical": [{{"field": "recycled_content" | "material_carbon_intensity", "raw_value": exact text}}],
 "material_lot": [{{"lot_no": exact lot number, "field": "recycled_content" | "material_carbon_intensity", "raw_value": exact text}}],
 "caveats": [exact sentences that limit where typical values apply]}}
Typical values are the sheet's general/typical figures. material_lot values come from any per-lot table."""


def sheet_rules(pg: PdfPage) -> dict:
    f = pg.fields()
    typical = [dict(field=fld, raw_value=f[k]) for k, (fld, _) in TYPICAL.items() if f.get(k)]
    lots = [dict(lot_no=norm(row["numero de lot"]), field=fld, raw_value=norm(row[col]))
            for row in pg.table("Numéro de lot") for col, (fld, _) in LOT_COLUMNS.items() if row.get(col)]
    caveats = [s for s in sentences(pg.flat_text) if "valeurs typiques" in key(s)]
    return dict(supplier_typical=typical, material_lot=lots, caveats=caveats)


def sheet_llm(pg: PdfPage) -> dict:
    out = llm.chat_json(SHEET_SYSTEM, SHEET_PROMPT.format(text=pg.text, tables=json.dumps(pg.tables, ensure_ascii=False)))
    ok_fields = {"recycled_content", "material_carbon_intensity"}
    typical = [t for t in out.get("supplier_typical") or []
               if t.get("field") in ok_fields and grounded(t.get("raw_value"), pg.text)]
    lots = []
    for item in out.get("material_lot") or []:
        lot, raw = norm(item.get("lot_no")), norm(item.get("raw_value"))
        # Lot number and value must sit in the same table row, so values cannot be paired with the wrong lot.
        same_row = any(lot in map(norm, row) and raw in map(norm, row) for t in pg.tables for row in t)
        if item.get("field") in ok_fields and same_row:
            lots.append(dict(lot_no=lot, field=item["field"], raw_value=raw))
        else:
            log.warning("dropping ungrounded LLM lot value: %s", item)
    if not typical and not lots:
        raise GroundingError("LLM returned no values grounded in the data sheet")
    caveats = [c for c in out.get("caveats") or [] if grounded(c, pg.text)]
    return dict(supplier_typical=typical, material_lot=lots, caveats=caveats)


def parse_env_value(field: str, raw: str) -> tuple[float | None, str]:
    if field == "recycled_content":
        return (fraction(raw) if "%" in raw else None), "fraction"
    return (number(raw) if re.search(r"CO2", raw, re.I) else None), "kg CO2e/kg"


def import_datasheet(ctx: Ctx, archive_path: str, extractor: str) -> dict:
    sid, new = register_source(ctx.conn, ctx.data_dir, archive_path, "supplier_datasheet", "live",
                               "Supplier technical data sheet")
    if not new:
        return dict(source_file_id=sid, new_source=False, skipped="identical file already imported")
    pg = PdfPage(ctx.path(archive_path))
    index_text(ctx.conn, sid, "page 1", pg.text)
    data, by = run_extractor(extractor, lambda: sheet_rules(pg), lambda: sheet_llm(pg))
    f = pg.fields()
    supplier = ctx.supplier_code(pg.issuer())
    as_of = iso_date(f.get("revision"))
    note = " ".join(filter(None, [f"Alloys covered: {f['alliages couverts']}." if f.get("alliages couverts") else None,
                                  *data["caveats"]])) or None
    claim_ids = []
    for t in data["supplier_typical"]:
        value, unit = parse_env_value(t["field"], t["raw_value"])
        label = next(lbl for fld, lbl in TYPICAL.values() if fld == t["field"])
        claim_ids.append(add_claim(
            ctx.conn, subject_type="supplier", subject_key=supplier, field=t["field"], scope="supplier_typical",
            value_num=value, unit=unit, raw_value=t["raw_value"], as_of=as_of, source_note=note,
            source_file_id=sid, source_locator=f"page 1, {label}", extracted_by=by))
    for lt in data["material_lot"]:
        value, unit = parse_env_value(lt["field"], lt["raw_value"])
        label = next(lbl for fld, lbl in LOT_COLUMNS.values() if fld == lt["field"])
        claim_ids.append(add_claim(
            ctx.conn, subject_type="material_lot", subject_key=lt["lot_no"], field=lt["field"], scope="material_lot",
            value_num=value, unit=unit, raw_value=lt["raw_value"], as_of=as_of,
            source_file_id=sid, source_locator=f"page 1, Valeurs environnementales par lot, lot {lt['lot_no']}, {label}",
            extracted_by=by))
    return dict(source_file_id=sid, new_source=True, extracted_by=by, claim_ids=claim_ids)


# --- dispatch ------------------------------------------------------------------------------

def import_file(conn, data_dir: Path, archive_path: str, extractor: str = "auto") -> dict:
    archive_path = archive_path.replace("\\", "/")
    name = key(Path(archive_path).name)
    if name.endswith(".eml"):
        fn = import_buyer_email
    elif "fiche_technique" in name:
        fn = import_datasheet
    else:
        raise ValueError(f"no live importer for {archive_path}")
    with conn:
        return fn(Ctx(conn, data_dir, mode="live"), archive_path, extractor)

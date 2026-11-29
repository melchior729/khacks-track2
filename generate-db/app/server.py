"""Reviewer workspace + buyer passport web app over the existing SQLite backend.

Run from generate-db/:   python -m app
Reviewer pages live under /review (session cookie); the buyer passport is /passport/{code}.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.staticfiles import StaticFiles

from passport import llm, live_import, review
from passport.db import connect, default_data_dir, default_db_path
from passport.extract import format_value
from . import auth
from .qr import passport_qr_svg, passport_url

log = logging.getLogger("app")

STAGED_FILES = [
    ("buyer-followup", "Avonbrook/02_Sales/LindqvistHaag/RE_DPP_data_lot_level_followup.eml",
     "Buyer follow-up email (.eml) — asks for lot-level recycled content"),
    ("supplier-datasheet", "Avonbrook/03_Purchasing/Alumarel_FR/Fiche_technique_6061-T6_rev2026-05.pdf",
     "French supplier technical sheet (.pdf) — typical values and per-lot values"),
]

FIELD_LABELS = dict(review.FIELD_LABELS)
FIELD_LABELS.update({"material_lot_reference": "Material lot reference",
                     "asl_status": "Approved supplier list status", "casting_country": "Casting country",
                     "extrusion_location": "Extrusion location"})

SCOPE_LABELS = {
    "product": "Product",
    "supplier": "Supplier record",
    "supplier_typical": "Supplier typical value (not this order's lots)",
    "material_lot": "For a specific material lot",
    "order": "Order",
}

app = FastAPI(title="AMB-230 Product Passport", docs_url=None, redoc_url=None, openapi_url=None)
templates = Jinja2Templates(directory=Path(__file__).with_name("templates"))
templates.env.globals["FIELD_LABELS"] = FIELD_LABELS
templates.env.globals["SCOPE_LABELS"] = SCOPE_LABELS
app.mount("/static", StaticFiles(directory=Path(__file__).with_name("static")), name="static")

# Demo replay: preload captured model responses for instant imports (no live wait).
if replay_dir := os.environ.get("PASSPORT_LLM_REPLAY_DIR"):
    n = llm.load_replay(replay_dir)
    log.info("replay mode: %d cached model response(s) loaded from %s", n, replay_dir)


# --- helpers ------------------------------------------------------------------------------

def db_conn():
    conn = connect(default_db_path(default_data_dir()))
    try:
        yield conn
    finally:
        conn.close()


def data_dir() -> Path:
    return default_data_dir()


def extraction_mode() -> str:
    if llm.replay_active():
        return f"replay-ready (cached {llm.model_name()} responses; live key overrides on cache miss)"
    return f"model ({llm.model_name()})" if llm.configured() else "rules (offline fallback)"


def reviewer_name(request: Request) -> str:
    return auth.session_name(request.cookies.get(auth.COOKIE))


def _claims_table(conn, sql, params=()) -> list[dict]:
    out = []
    for r in conn.execute(sql, params):
        row = dict(r)
        row["display"] = format_value(row["value_num"], row["value_text"], row["unit"])
        out.append(row)
    return out


def claim_label(conn, claim_id: int) -> str:
    row = conn.execute("SELECT field, scope, value_num, value_text, unit, source_locator FROM claims WHERE id = ?",
                       (claim_id,)).fetchone()
    if not row:
        return f"claim {claim_id}"
    return (f"{FIELD_LABELS.get(row['field'], row['field'])} "
            f"{format_value(row['value_num'], row['value_text'], row['unit'])} ({row['source_locator']})")


def original_extract(conn, claim_id: int) -> str:
    """The value the reviewer sees in the pre-filled correction box — unchanged input means no correction."""
    row = conn.execute("SELECT value_num, value_text, unit FROM claims WHERE id = ?", (claim_id,)).fetchone()
    if not row:
        raise LookupError(f"no claim {claim_id}")
    return format_value(row["value_num"], row["value_text"], row["unit"])


def _redirect(where: str, **params: str) -> RedirectResponse:
    if params:
        where += "?" + "&".join(f"{k}={quote(v)}" for k, v in params.items() if v)
    return RedirectResponse(where, status_code=303)


# --- reviewer guard --------------------------------------------------------------------------

@app.middleware("http")
async def require_login(request: Request, call_next):
    path, token = request.url.path, request.cookies.get(auth.COOKIE)
    if (path.startswith("/review") and path != "/review/login"
            and not auth.is_valid(token)):
        return RedirectResponse("/review/login", status_code=303)
    return await call_next(request)


# --- public pages -----------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def index(request: Request, conn=Depends(db_conn)):
    pubs = [dict(r) for r in conn.execute(
        """SELECT p.product_code, p.version, p.published_at, pr.description FROM passport_publications p
           JOIN products pr ON pr.code = p.product_code
           WHERE p.id IN (SELECT MAX(id) FROM passport_publications GROUP BY product_code)""")]
    return templates.TemplateResponse(request, "index.html", dict(pubs=pubs))


@app.get("/passport/{product_code}", response_class=HTMLResponse)
def public_passport(request: Request, product_code: str, conn=Depends(db_conn)):
    payload = review.public_passport(conn, product_code)
    if not payload:
        return templates.TemplateResponse(request, "passport_missing.html", dict(product_code=product_code),
                                          status_code=404)
    return templates.TemplateResponse(request, "passport.html", dict(payload=payload))


@app.get("/passport/{product_code}/qr.svg")
def passport_qr(product_code: str):
    url = passport_url(os.environ.get("PASSPORT_PUBLIC_BASE_URL", ""), product_code)
    return Response(passport_qr_svg(url), media_type="image/svg+xml")


# --- auth ------------------------------------------------------------------------------------

@app.get("/review/login", response_class=HTMLResponse)
def login_form(request: Request):
    return templates.TemplateResponse(request, "login.html",
                                      dict(error=None, password_is_default=auth.password_is_default()))


@app.post("/review/login")
def login(request: Request, password: str = Form(...), name: str = Form(...)):
    if not auth.check_password(password):
        return templates.TemplateResponse(request, "login.html",
                                          dict(error="Wrong reviewer password.",
                                               password_is_default=auth.password_is_default()),
                                          status_code=401)
    token = auth.login(name)
    resp = RedirectResponse("/review", status_code=303)
    resp.set_cookie(auth.COOKIE, token, httponly=True, samesite="lax")
    return resp


@app.post("/review/logout")
def logout(request: Request):
    auth.logout(request.cookies.get(auth.COOKIE))
    resp = RedirectResponse("/", status_code=303)
    resp.delete_cookie(auth.COOKIE)
    return resp


# --- reviewer workspace ------------------------------------------------------------------------

@app.get("/review", response_class=HTMLResponse)
def dashboard(request: Request, conn=Depends(db_conn), msg: str = "", error: str = ""):
    orders = [dict(r) for r in conn.execute(
        """SELECT so.so_number, sol.product_code, sol.quantity, co.customer_name, co.customer_po
           FROM sales_orders so JOIN sales_order_lines sol ON sol.sales_order_id = so.id
           LEFT JOIN customer_orders co ON co.id = so.customer_order_id""")]
    unmatched = review.unmatched_requirements(conn)
    for r in unmatched:
        r["candidates"] = json.loads(r["match_candidates"] or "[]")
    pubs = [dict(r) for r in conn.execute(
        """SELECT product_code, version, published_at, public_path FROM passport_publications
           ORDER BY product_code, version DESC""")]
    product = conn.execute("SELECT code, description FROM products").fetchone()
    return templates.TemplateResponse(request, "dashboard.html", dict(
        name=reviewer_name(request), orders=orders, unmatched=unmatched, publications=pubs,
        product=dict(product) if product else None, mode=extraction_mode(), staged=STAGED_FILES,
        msg=msg, error=error))


@app.get("/review/orders/{ref}", response_class=HTMLResponse)
def order_page(request: Request, ref: str, conn=Depends(db_conn), msg: str = "", error: str = ""):
    try:
        v = review.order_view(conn, ref)
    except LookupError:
        raise HTTPException(404, f"no sales order {ref}")
    reqs = []
    for r in v["requirements"]:
        r = dict(r)
        r["candidates"] = json.loads(r["match_candidates"] or "[]")
        r["field_label"] = FIELD_LABELS.get(r["field"], r["field"])
        r["scope_label"] = SCOPE_LABELS.get(r["required_scope"], r["required_scope"])
        reqs.append(r)
    product_code = v["lines"][0]["product_code"] if v["lines"] else None
    claims = _claims_table(conn, """SELECT e.* FROM evidence_panel e WHERE e.subject_key = ?
                                    ORDER BY e.field, e.scope, e.claim_id""", (product_code,)) if product_code else []
    product = conn.execute("SELECT * FROM products WHERE code = ?", (product_code,)).fetchone()
    lots: dict[str, dict] = {}
    for lot in conn.execute("SELECT * FROM material_lots ORDER BY lot_no"):
        lot = dict(lot)
        lot["claims"] = _claims_table(conn, """SELECT e.* FROM evidence_panel e
                                               WHERE e.subject_type = 'material_lot' AND e.subject_key = ?
                                               ORDER BY e.field, e.claim_id""", (lot["lot_no"],))
        lots[lot["lot_no"]] = lot
    allocated = {a["lot_no"] for a in v["lot_allocations"]}
    return templates.TemplateResponse(request, "order.html", dict(
        v=v, reqs=reqs, claims=claims, product=dict(product) if product else None,
        lots=lots, allocated=allocated, msg=msg, error=error))


@app.get("/review/sources/{file_id}")
def source_file(file_id: int, request: Request, conn=Depends(db_conn)):
    row = conn.execute("SELECT file_name, archive_path FROM source_files WHERE id = ?", (file_id,)).fetchone()
    if not row:
        raise HTTPException(404, "no such source file")
    file_name = row["file_name"]
    root = data_dir().resolve()
    path = (root / row["archive_path"]).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise HTTPException(404, "source file not deployed with this demo")
    # cite-locator deep link: ?loc=<locator> jumps to the cited area of PDFs
    locator = request.query_params.get("loc")
    if locator and file_name.lower().endswith(".pdf"):
        try:
            import pymupdf
            with pymupdf.open(path) as doc:
                pages = len(doc)
                hits = []
                tokens = [t for t in locator.replace('"', " ").replace("'", "’").split(" ")
                          if len(t) >= 4][:24]
                for pno in range(pages):
                    text = doc[pno].get_text("text")
                    low = text.lower()
                    score = sum(1 for t in tokens if t.lower() in low)
                    if score:
                        hits.append((score, pno, text))
                if hits:
                    hits.sort(reverse=True)
                    score, pno, text = hits[0]
                    words = text.split()
                    size = 96
                    best = None
                    for i in range(0, max(1, len(words) - 5), 5):
                        snippet = " ".join(words[i:i + size])
                        s = sum(1 for t in tokens if t.lower() in snippet.lower())
                        if s > (best[0] if best else 0):
                            best = (s, snippet)
                    snippet = best[1] if best else " ".join(words[:size])
                    return HTMLResponse(_source_pdf_page(
                        row["file_name"], file_id, pno + 1, pages, score, snippet,
                        row["archive_path"]))
                else:
                    _log.warning("locator %r not matched in %s", locator, row["archive_path"])
        except (OSError, ValueError, RuntimeError, ImportError) as e:
            _log.warning("PDF locator render failed for %s: %s", row["archive_path"], e)
    return FileResponse(path, filename=row["file_name"])


def _source_pdf_page(file_name, file_id, page, pages, score, snippet, archive_path):
    import html as _html
    body = _html.escape(snippet)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>{_html.escape(file_name)} — citation</title>
<style>body{{font:15px/1.6 -apple-system,Segoe UI,sans-serif;margin:0;color:#1b2733;background:#f4f6fa}}
header{{background:#0d2137;color:#fff;padding:10px 18px;font-size:.9rem}}
header a{{color:#9ec5ee;margin-left:12px}}
main{{max-width:980px;margin:26px auto;padding:0 18px}}
.card{{background:#fff;border:1px solid #d6dee8;border-radius:10px;padding:20px 26px}}
pre{{white-space:pre-wrap;font:14px/1.55 ui-monospace,Consolas,monospace;color:#22313f}}
.stepbar{{height:5px;background:#dbe4ef;border-radius:3px;margin:14px 0;overflow:hidden}}
.stepbar i{{display:block;height:100%;background:#2f6fb1}}</style></head><body>
<header>{_html.escape(file_name)} <span style="opacity:.7">[file {file_id}]</span>
<a href="/review/sources/{file_id}">download original</a></header>
<main><div class="card">
<p class="muted">Cited on page <b>{page}</b> of {pages} — matched {score} citation keywords.</p>
<div class="stepbar"><i style="width:{max(6, round(100 * page / max(1, pages)))}%"></i></div>
<pre>{body}</pre>
</div></main></body></html>"""


@app.get("/review/suppliers/{code}", response_class=HTMLResponse)
def supplier_page(request: Request, code: str, conn=Depends(db_conn)):
    s = conn.execute("SELECT * FROM suppliers WHERE code = ?", (code,)).fetchone()
    if not s:
        raise HTTPException(404, "no such supplier")
    claims = _claims_table(conn, """SELECT e.* FROM evidence_panel e WHERE e.subject_type = 'supplier'
                                    AND e.subject_key = ? ORDER BY e.field, e.scope, e.claim_id""", (code,))
    lots = []
    for lot in conn.execute("SELECT * FROM material_lots WHERE supplier_code = ? ORDER BY lot_no", (code,)):
        lot = dict(lot)
        lot["claims"] = _claims_table(conn, """SELECT e.* FROM evidence_panel e
                                               WHERE e.subject_type = 'material_lot' AND e.subject_key = ?
                                               ORDER BY e.field, e.claim_id""", (lot["lot_no"],))
        lots.append(lot)
    return templates.TemplateResponse(request, "supplier.html", dict(supplier=dict(s), claims=claims, lots=lots))


@app.get("/review/products/{code}", response_class=HTMLResponse)
def product_page(request: Request, code: str, conn=Depends(db_conn), msg: str = "", error: str = ""):
    product = conn.execute("SELECT * FROM products WHERE code = ?", (code,)).fetchone()
    if not product:
        raise HTTPException(404, "no such product")
    claims = _claims_table(conn, """SELECT e.* FROM evidence_panel e WHERE e.subject_key = ?
                                    ORDER BY e.field, e.scope, e.claim_id""", (code,))
    decisions = []
    for d in conn.execute("""SELECT d.*, c.field, c.scope FROM review_decisions d
                             JOIN claims c ON c.id = d.chosen_claim_id
                             WHERE d.subject_key = ? AND d.superseded_by IS NULL
                             ORDER BY d.id DESC""", (code,)):
        d = dict(d)
        d["chosen_label"] = claim_label(conn, d["chosen_claim_id"])
        decisions.append(d)
    return templates.TemplateResponse(request, "product.html", dict(
        product=dict(product), claims=claims, decisions=decisions, msg=msg, error=error,
        name=reviewer_name(request)))


# --- import --------------------------------------------------------------------------------

@app.get("/review/import", response_class=HTMLResponse)
def import_form(request: Request):
    return templates.TemplateResponse(request, "import.html", dict(
        staged=STAGED_FILES, mode=extraction_mode(), llm_model=llm.model_name(),
        result=None, error=None, archive_path=None))


@app.post("/review/import", response_class=HTMLResponse)
def import_run(request: Request, archive_path: str = Form(...), conn=Depends(db_conn)):
    result, error = None, None
    if archive_path not in [p for _, p, _ in STAGED_FILES]:
        error = "Only the two staged demo documents can be imported in this demo."
    else:
        try:
            result = live_import.import_file(conn, data_dir(), archive_path,
                                             os.environ.get("PASSPORT_IMPORT_EXTRACTOR", "auto"))
        except Exception as e:
            log.exception("import failed")
            error = f"Import failed: {e.__class__.__name__}: {e}"
    return templates.TemplateResponse(request, "import.html", dict(
        staged=STAGED_FILES, mode=extraction_mode(), llm_model=llm.model_name(),
        result=result, error=error, archive_path=archive_path))


# --- actions ------------------------------------------------------------------------------------

@app.post("/review/decisions")
def decide(request: Request, conn=Depends(db_conn), claim_id: int = Form(...), note: str = Form(""),
           corrected_value: str = Form("")):
    name = reviewer_name(request) or "reviewer"
    try:
        original = claim_label(conn, claim_id)
        did = review.approve(conn, claim_id, name, note or None)
        if corrected_value.strip() and corrected_value.strip() != original_extract(conn, claim_id):
            new_id = review.correct(conn, claim_id, corrected_value.strip(), name, did)
            msg = f"Approved with correction → decision #{did} now records {claim_label(conn, new_id)}."
        else:
            msg = f"Approved: {original}."
    except (LookupError, ValueError) as e:
        msg = f"Could not approve: {e}"
    return _redirect("/review/products/AMB-230", msg=msg)


@app.post("/review/follow-ups")
def follow_up(request: Request, conn=Depends(db_conn), requirement_id: int = Form(...), note: str = Form("")):
    name = reviewer_name(request) or "reviewer"
    msg = error = ""
    so_ref = "SO-26-0388"
    try:
        fid = review.request_allocation(conn, requirement_id, name, note or None)
        msg = f"Follow-up #{fid} recorded for Production."
    except (LookupError, ValueError) as e:
        error = f"Could not record follow-up: {e}"
    row = conn.execute("SELECT so.so_number FROM order_requirements r JOIN sales_orders so ON so.id = r.sales_order_id"
                       " WHERE r.id = ?", (requirement_id,)).fetchone()
    if row:
        so_ref = row["so_number"]
    return _redirect(f"/review/orders/{so_ref}", msg=msg, error=error)


@app.post("/review/publish", response_class=HTMLResponse)
def publish(request: Request, conn=Depends(db_conn)):
    name = reviewer_name(request) or "reviewer"
    product = conn.execute("SELECT code FROM products LIMIT 1").fetchone()
    if not product:
        raise HTTPException(404, "no product in the seed")
    error, result = None, None
    try:
        result = review.publish(conn, product["code"], name)
    except Exception as e:
        log.exception("publish failed")
        error = f"Publish failed: {e}"
    base = os.environ.get("PASSPORT_PUBLIC_BASE_URL", "") or str(request.base_url).rstrip("/")
    share = passport_url(base, product["code"])
    return templates.TemplateResponse(request, "publish.html", dict(
        error=error, result=result, qr=passport_qr_svg(share) if result else None, share_url=share))


@app.get("/__health")
def health():
    return {"ok": True}

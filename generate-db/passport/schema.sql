-- AMB-230 Product Passport: source-linked evidence schema.
-- Every business or evidence row carries source_file_id + source_locator.

PRAGMA foreign_keys = ON;

-- One row per original file (per distinct content). archive_path starts with
-- 'Avonbrook/' and is relative to the private data directory.
CREATE TABLE IF NOT EXISTS source_files (
  id             INTEGER PRIMARY KEY,
  file_name      TEXT NOT NULL,
  archive_path   TEXT NOT NULL CHECK (archive_path LIKE 'Avonbrook/%'),
  document_type  TEXT NOT NULL,
  sha256         TEXT NOT NULL,
  size_bytes     INTEGER NOT NULL,
  public_label   TEXT,                 -- label allowed on the public passport; NULL = not shown
  supersedes_id  INTEGER REFERENCES source_files(id),  -- earlier content at the same archive_path
  import_mode    TEXT NOT NULL CHECK (import_mode IN ('preload', 'live')),
  imported_at    TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (archive_path, sha256)
);

-- Search index over the text of imported sources (private, like the DB itself).
CREATE VIRTUAL TABLE IF NOT EXISTS source_text USING fts5(
  text, source_file_id UNINDEXED, source_locator UNINDEXED
);

-- Evidence: one row per value per source. Never edited by review.
CREATE TABLE IF NOT EXISTS claims (
  id             INTEGER PRIMARY KEY,
  subject_type   TEXT NOT NULL CHECK (subject_type IN ('product', 'supplier', 'material_lot', 'sales_order')),
  subject_key    TEXT NOT NULL,        -- 'AMB-230', 'ALU', '26-0611', 'SO-26-0388'
  field          TEXT NOT NULL,        -- net_mass, recycled_content, material_carbon_intensity, ...
  scope          TEXT NOT NULL CHECK (scope IN ('product', 'supplier', 'supplier_typical', 'material_lot', 'order')),
  value_num      REAL,                 -- fractions for percentages (0.30 = 30%)
  value_text     TEXT,
  unit           TEXT,                 -- 'kg', 'fraction', 'kg CO2e/kg', 'kg CO2e'
  as_of          TEXT,                 -- date the source states the value for, if any
  raw_value      TEXT,                 -- value exactly as written in the source
  source_status  TEXT,                 -- status written in the source (e.g. workbook 'done')
  source_note    TEXT,
  review_status  TEXT NOT NULL DEFAULT 'pending_review'
                 CHECK (review_status IN ('pending_review', 'accepted', 'rejected')),
  extracted_by   TEXT NOT NULL,        -- 'rules', 'llm:<model>', 'manual_transcription'
  source_file_id INTEGER NOT NULL REFERENCES source_files(id),
  source_locator TEXT NOT NULL,
  created_at     TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (value_num IS NULL OR value_text IS NULL),
  UNIQUE (source_file_id, source_locator, subject_type, subject_key, field, scope)
);

-- Reviewer choices. The chosen claim stays the evidence; the decision points at it.
CREATE TABLE IF NOT EXISTS review_decisions (
  id              INTEGER PRIMARY KEY,
  subject_type    TEXT NOT NULL,
  subject_key     TEXT NOT NULL,
  field           TEXT NOT NULL,
  scope           TEXT NOT NULL,
  chosen_claim_id INTEGER NOT NULL REFERENCES claims(id),
  reviewer        TEXT NOT NULL,
  note            TEXT,
  decided_at      TEXT NOT NULL DEFAULT (datetime('now')),
  superseded_by   INTEGER REFERENCES review_decisions(id)
);

-- Products --------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS products (
  code           TEXT PRIMARY KEY,
  description    TEXT,
  buyer_part_no  TEXT,
  drawing_no     TEXT,
  drawing_rev    TEXT,
  material       TEXT,
  fasteners      TEXT,
  filler_metal   TEXT,
  finish         TEXT,
  hs_code_suggested TEXT,
  source_file_id INTEGER NOT NULL REFERENCES source_files(id),
  source_locator TEXT NOT NULL
);

-- Customer side -----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS customer_orders (
  id             INTEGER PRIMARY KEY,
  customer_name  TEXT NOT NULL,
  customer_po    TEXT NOT NULL UNIQUE,
  po_date        TEXT,
  requested_delivery TEXT,
  passport_data_requested INTEGER NOT NULL DEFAULT 0,
  passport_request_text TEXT,
  source_file_id INTEGER NOT NULL REFERENCES source_files(id),
  source_locator TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customer_order_lines (
  id                INTEGER PRIMARY KEY,
  customer_order_id INTEGER NOT NULL REFERENCES customer_orders(id),
  product_code      TEXT NOT NULL,
  buyer_part_no     TEXT,
  quantity          REAL NOT NULL,
  uom               TEXT NOT NULL DEFAULT 'pcs',
  source_file_id    INTEGER NOT NULL REFERENCES source_files(id),
  source_locator    TEXT NOT NULL,
  UNIQUE (customer_order_id, product_code)
);

-- Avonbrook sales order = order acknowledgement.
CREATE TABLE IF NOT EXISTS sales_orders (
  id                INTEGER PRIMARY KEY,
  so_number         TEXT NOT NULL UNIQUE,
  customer_order_id INTEGER REFERENCES customer_orders(id),
  customer_po       TEXT,
  ack_date          TEXT,
  source_file_id    INTEGER NOT NULL REFERENCES source_files(id),
  source_locator    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sales_order_lines (
  id                     INTEGER PRIMARY KEY,
  sales_order_id         INTEGER NOT NULL REFERENCES sales_orders(id),
  customer_order_line_id INTEGER REFERENCES customer_order_lines(id),  -- matched on PO + product
  product_code           TEXT NOT NULL,
  quantity               REAL NOT NULL,
  uom                    TEXT NOT NULL DEFAULT 'pcs',
  source_file_id         INTEGER NOT NULL REFERENCES source_files(id),
  source_locator         TEXT NOT NULL,
  UNIQUE (sales_order_id, product_code)
);

-- What the buyer asks for on an order (e.g. lot-level recycled content).
CREATE TABLE IF NOT EXISTS order_requirements (
  id               INTEGER PRIMARY KEY,
  sales_order_id   INTEGER REFERENCES sales_orders(id),  -- NULL until a reviewer confirms
  match_status     TEXT NOT NULL CHECK (match_status IN ('matched', 'needs_confirmation', 'confirmed')),
  match_candidates TEXT,               -- JSON list of candidate so_numbers
  confirmed_by     TEXT,
  field            TEXT NOT NULL,
  required_scope   TEXT NOT NULL,
  quantity         REAL,
  requires_supplier_document INTEGER NOT NULL DEFAULT 0,
  description      TEXT NOT NULL,
  status           TEXT NOT NULL DEFAULT 'pending_review',
  extracted_by     TEXT NOT NULL,
  source_file_id   INTEGER NOT NULL REFERENCES source_files(id),
  source_locator   TEXT NOT NULL,
  UNIQUE (source_file_id, field)
);

CREATE TABLE IF NOT EXISTS follow_up_requests (
  id                   INTEGER PRIMARY KEY,
  order_requirement_id INTEGER NOT NULL REFERENCES order_requirements(id),
  to_department        TEXT NOT NULL,
  request_type         TEXT NOT NULL,
  note                 TEXT,
  status               TEXT NOT NULL DEFAULT 'open',
  requested_by         TEXT NOT NULL,
  created_at           TEXT NOT NULL DEFAULT (datetime('now')),
  source_file_id       INTEGER NOT NULL REFERENCES source_files(id),  -- the request that prompted it
  source_locator       TEXT NOT NULL,
  UNIQUE (order_requirement_id, request_type)
);

-- Which material lots went into which order line. Empty until evidence exists.
CREATE TABLE IF NOT EXISTS order_lot_allocations (
  id                 INTEGER PRIMARY KEY,
  sales_order_line_id INTEGER NOT NULL REFERENCES sales_order_lines(id),
  material_lot_id    INTEGER NOT NULL REFERENCES material_lots(id),
  quantity           REAL,
  uom                TEXT,
  source_file_id     INTEGER NOT NULL REFERENCES source_files(id),
  source_locator     TEXT NOT NULL,
  UNIQUE (sales_order_line_id, material_lot_id)
);

-- Supply side --------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS suppliers (
  code           TEXT PRIMARY KEY,
  name           TEXT NOT NULL,
  location       TEXT,
  commodity      TEXT,
  asl_cert_no    TEXT,
  source_file_id INTEGER NOT NULL REFERENCES source_files(id),
  source_locator TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS supplier_sites (
  id             INTEGER PRIMARY KEY,
  supplier_code  TEXT NOT NULL REFERENCES suppliers(code),
  site_name      TEXT NOT NULL,
  address        TEXT,
  source_file_id INTEGER NOT NULL REFERENCES source_files(id),
  source_locator TEXT NOT NULL,
  UNIQUE (supplier_code, site_name)
);

CREATE TABLE IF NOT EXISTS supplier_certifications (
  id               INTEGER PRIMARY KEY,
  supplier_site_id INTEGER NOT NULL REFERENCES supplier_sites(id),
  cert_no          TEXT NOT NULL UNIQUE,
  standard         TEXT NOT NULL,
  registrar        TEXT,
  valid_from       TEXT,
  valid_to         TEXT,
  scope_text       TEXT,
  extracted_by     TEXT NOT NULL,
  source_file_id   INTEGER NOT NULL REFERENCES source_files(id),
  source_locator   TEXT NOT NULL
);

-- Material lot IDs (26-0611) are supplier lots, never Avonbrook job numbers (J-26-0611).
CREATE TABLE IF NOT EXISTS material_lots (
  id             INTEGER PRIMARY KEY,
  supplier_code  TEXT NOT NULL REFERENCES suppliers(code),
  lot_no         TEXT NOT NULL,
  material_code  TEXT,
  source_file_id INTEGER NOT NULL REFERENCES source_files(id),
  source_locator TEXT NOT NULL,
  UNIQUE (supplier_code, lot_no)
);

CREATE TABLE IF NOT EXISTS receipts (
  id               INTEGER PRIMARY KEY,
  receipt_no       TEXT NOT NULL UNIQUE,
  receipt_date     TEXT,
  supplier_code    TEXT NOT NULL REFERENCES suppliers(code),
  supplier_po      TEXT,
  material_code    TEXT,
  description      TEXT,
  material_lot_id  INTEGER REFERENCES material_lots(id),
  qty_received     REAL,
  uom              TEXT,
  invoice_no       TEXT,
  delivery_slip_no TEXT,
  origin           TEXT,               -- blank in the log stays NULL
  inspection       TEXT,
  received_by      TEXT,
  source_file_id   INTEGER NOT NULL REFERENCES source_files(id),
  source_locator   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS supplier_invoices (
  id             INTEGER PRIMARY KEY,
  invoice_no     TEXT NOT NULL,
  supplier_code  TEXT NOT NULL REFERENCES suppliers(code),
  invoice_date   TEXT,
  supplier_po    TEXT,
  currency       TEXT,
  source_file_id INTEGER NOT NULL REFERENCES source_files(id),
  source_locator TEXT NOT NULL,
  UNIQUE (supplier_code, invoice_no)
);

CREATE TABLE IF NOT EXISTS supplier_invoice_lines (
  id              INTEGER PRIMARY KEY,
  invoice_id      INTEGER NOT NULL REFERENCES supplier_invoices(id),
  material_code   TEXT NOT NULL,
  material_lot_id INTEGER REFERENCES material_lots(id),
  qty_billed      REAL,
  uom             TEXT,
  receipt_id      INTEGER REFERENCES receipts(id),
  match_basis     TEXT,                -- why receipt_id was linked
  source_file_id  INTEGER NOT NULL REFERENCES source_files(id),
  source_locator  TEXT NOT NULL,
  UNIQUE (invoice_id, material_code, material_lot_id)
);

CREATE TABLE IF NOT EXISTS delivery_slips (
  id             INTEGER PRIMARY KEY,
  slip_no        TEXT NOT NULL,
  supplier_code  TEXT NOT NULL REFERENCES suppliers(code),
  receipt_id     INTEGER REFERENCES receipts(id),
  match_basis    TEXT,
  source_file_id INTEGER NOT NULL REFERENCES source_files(id),
  source_locator TEXT NOT NULL,
  UNIQUE (supplier_code, slip_no)
);

CREATE TABLE IF NOT EXISTS mill_certificates (
  id              INTEGER PRIMARY KEY,
  cert_no         TEXT NOT NULL,
  supplier_code   TEXT NOT NULL REFERENCES suppliers(code),
  material_lot_id INTEGER REFERENCES material_lots(id),
  issue_date      TEXT,
  grade           TEXT,
  source_file_id  INTEGER NOT NULL REFERENCES source_files(id),
  source_locator  TEXT NOT NULL,
  UNIQUE (supplier_code, cert_no)
);

-- Publishing ------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS passport_publications (
  id           INTEGER PRIMARY KEY,
  product_code TEXT NOT NULL REFERENCES products(code),
  public_path  TEXT NOT NULL,          -- '/passport/AMB-230'
  version      INTEGER NOT NULL,
  published_by TEXT NOT NULL,
  published_at TEXT NOT NULL DEFAULT (datetime('now')),
  payload_json TEXT NOT NULL,          -- public payload: values + permitted labels only
  UNIQUE (product_code, version)
);

CREATE TABLE IF NOT EXISTS published_fields (
  id             INTEGER PRIMARY KEY,
  publication_id INTEGER NOT NULL REFERENCES passport_publications(id),
  field          TEXT NOT NULL,
  value_num      REAL,
  value_text     TEXT,
  unit           TEXT,
  display_value  TEXT,
  public_source_label TEXT,
  claim_id       INTEGER NOT NULL REFERENCES claims(id),            -- backend-only
  decision_id    INTEGER NOT NULL REFERENCES review_decisions(id),  -- backend-only
  UNIQUE (publication_id, field)
);

-- Track 3 reuse: audit findings with the same citation pattern ------------------------
CREATE TABLE IF NOT EXISTS inspection_records (
  id              INTEGER PRIMARY KEY,
  job_no          TEXT NOT NULL,       -- Avonbrook job, e.g. J-26-0611 (not a material lot)
  part            TEXT,
  inspection_date TEXT,
  operator        TEXT,
  machine_label   TEXT,
  calibration_reference TEXT,          -- NULL = none recorded on the report
  extracted_by    TEXT NOT NULL,
  source_file_id  INTEGER NOT NULL REFERENCES source_files(id),
  source_locator  TEXT NOT NULL,
  UNIQUE (job_no, source_file_id)
);

CREATE TABLE IF NOT EXISTS calibration_assets (
  id             INTEGER PRIMARY KEY,
  asset_id       TEXT NOT NULL UNIQUE,
  instrument     TEXT,
  used_for       TEXT,
  last_cal       TEXT,
  due            TEXT,
  status         TEXT,
  certificate    TEXT,
  notes          TEXT,
  source_file_id INTEGER NOT NULL REFERENCES source_files(id),
  source_locator TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS findings (
  id              INTEGER PRIMARY KEY,
  finding_type    TEXT NOT NULL,       -- 'asset_match_needs_review'
  subject         TEXT NOT NULL,
  detail          TEXT,
  status          TEXT NOT NULL DEFAULT 'proposed',
  created_at      TEXT NOT NULL DEFAULT (datetime('now')),
  resolved_by     TEXT,
  resolution_note TEXT,
  UNIQUE (finding_type, subject)
);

CREATE TABLE IF NOT EXISTS finding_evidence (
  finding_id     INTEGER NOT NULL REFERENCES findings(id),
  source_file_id INTEGER NOT NULL REFERENCES source_files(id),
  source_locator TEXT NOT NULL,
  note           TEXT,
  PRIMARY KEY (finding_id, source_file_id, source_locator)
);

-- Views ------------------------------------------------------------------------------
-- Evidence panel: each claim with its clickable "Source file" label.
CREATE VIEW IF NOT EXISTS evidence_panel AS
SELECT c.id AS claim_id, c.subject_type, c.subject_key, c.field, c.scope,
       c.value_num, c.value_text, c.unit, c.as_of, c.raw_value,
       c.source_status, c.source_note, c.review_status, c.extracted_by,
       c.source_file_id, c.source_locator,
       s.file_name || ' — ' || c.source_locator AS source_label,
       EXISTS (SELECT 1 FROM review_decisions d
               WHERE d.chosen_claim_id = c.id AND d.superseded_by IS NULL) AS is_approved
FROM claims c JOIN source_files s ON s.id = c.source_file_id;

-- Reviewer-asserted document lineage (Tier 1: asserted relations, never inferred).
-- src_id supersedes prev_id: same document family, later revision.
CREATE TABLE IF NOT EXISTS source_lineage (
  id        INTEGER PRIMARY KEY,
  src_id    INTEGER NOT NULL REFERENCES source_files(id),
  prev_id   INTEGER NOT NULL REFERENCES source_files(id),
  relation  TEXT NOT NULL DEFAULT 'supersedes',
  asserted_by TEXT NOT NULL,
  asserted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (src_id, prev_id, relation)
);

-- Same subject/field/scope, different known values across sources.
CREATE VIEW IF NOT EXISTS claim_conflicts AS
SELECT subject_type, subject_key, field, scope,
       COUNT(*) AS n_claims,
       group_concat(COALESCE(CAST(value_num AS TEXT), value_text), ' | ') AS values_seen
FROM claims
WHERE value_num IS NOT NULL OR value_text IS NOT NULL
GROUP BY subject_type, subject_key, field, scope
HAVING COUNT(DISTINCT COALESCE(CAST(value_num AS TEXT), value_text)) > 1;

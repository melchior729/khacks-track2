# Product Passport architecture

Ship one web app with a private reviewer workspace and a buyer-facing passport served from a publication snapshot. Reuse the [Python and SQLite backend](../generate-db/passport/) already in the repo. FastAPI with server-rendered templates is the suggested web layer. Keep the database on persistent local storage attached to a single app instance for the hackathon. Place the original source files in authorized private storage and preserve their layout under `PASSPORT_DATA_DIR`.

## Responsibilities and existing code

| Piece | Current code and behavior | Web work |
| --- | --- | --- |
| Seed and source index | [`preload.py`](../generate-db/passport/preload.py), [`db.py`](../generate-db/passport/db.py), and [`schema.sql`](../generate-db/passport/schema.sql) load records and index source text with SQLite FTS5. | Configure a data root and reset the demo to a fresh copy of the known seed. |
| Document import | [`extract.py`](../generate-db/passport/extract.py) reads spreadsheet rows, email bodies, and text PDFs. [`live_import.py`](../generate-db/passport/live_import.py) maps the supported inputs to requirements and claims. [`llm.py`](../generate-db/passport/llm.py) calls an OpenAI-compatible provider. | Give the reviewer a way to select the two privately staged originals, run the import, and see result, source, and extraction mode. Show ambiguous order candidates for confirmation. |
| Order and evidence review | [`review.py`](../generate-db/passport/review.py) reads orders and claims, records approvals, resolves sources, and records allocation follow-ups. | Add an authenticated review page with side-by-side claims, source links, and reviewer actions. |
| Passport publication | `publish()` in [`review.py`](../generate-db/passport/review.py) snapshots approved product claims. `public_passport()` reads the latest saved payload. | Enforce a public-field and source-label policy, serve the snapshot, and point the QR to its hosted URL. |

## Data and citation contract

- Imported business and evidence rows carry `source_file_id` and `source_locator`. `source_files.archive_path` is relative to `PASSPORT_DATA_DIR`, so the same citation works on another computer. Use file IDs as web route parameters. Resolve and validate the path under the configured data root on the server. Show the precise page, sheet and range, or email body section beside the link.
- `claims` preserves each source's value, scope, unit, and citation. `review_decisions` records which claim the reviewer selected and keeps the earlier decisions available. Normalized percentages are fractions. Keep `0` distinct from an unknown value, and compare figures at like scope and in like units.
- `order_requirements` records the buyer's requested evidence, `order_lot_allocations` records documented links from material lots to the order, and `follow_up_requests` records unresolved work for Production. A receipt, invoice or mill certificate can establish the identity of the same lot. Use the separate allocation relationship to decide if its properties apply to the order.
- `passport_publications` stores versioned JSON and `published_fields` keeps private links to approved claims and decisions. The current publisher gathers all active approved product fields. Add an explicit list of permitted fields and permitted source labels before giving anonymous users access. Use the saved snapshot for public output and allow a new version only through a new publication action.

## AI and deterministic checks

The model interprets the buyer's natural-language follow-up and the French technical sheet. The email extraction identifies what the buyer requests, its scope, and relevant order clues. The sheet extraction distinguishes supplier-typical figures from values for named material lots. Use the existing structured extraction and grounding checks. Keep prompts scoped to each input, and show the reviewer the original source and the extracted result.

The backend normalizes values and units, verifies source text, matches exact order, product, and lot identifiers, and detects conflicting evidence. If an order match is ambiguous, ask the reviewer to choose the order. Require documented allocation before applying a lot figure to the order. Approving evidence, deciding what goes into the public passport, and publishing are reviewer actions. Traceability comes from the cited records and saved decisions.

The live demo uses an `.eml` and a text-readable PDF that are already staged privately. Scanned evidence can be reviewed from the original alongside its seeded records. There is no OCR pipeline in the demo, including for supplier invoices or image delivery slips. See the [demo and data runbook](demo-and-data.md) for the precise input boundary.

## Proposed web routes

| Route | Behavior |
| --- | --- |
| `GET /review/orders/{ref}` | Show the order, product, requirements, conflicts, reviewed claims, and follow-ups. |
| `POST /review/import` | Import a supported staged document and show extracted values, source, mode, and any unresolved association. |
| `GET /review/sources/{id}` | Serve the original to an authenticated reviewer and show the selected locator. |
| `POST /review/decisions`, `POST /review/follow-ups` | Save the authenticated reviewer's decision or request for an allocation record. |
| `POST /review/publish` | Save a new publication snapshot and return the share URL and QR code. |
| `GET /passport/{product_code}` | Serve approved product fields from the latest snapshot, with version and publication date. Return a clear unpublished state before the first snapshot exists. |

Build the read-only order page and source opening first. Add import and review actions against a fresh copy of the seed, then wire up snapshot publication and the QR. Keep order details, private evidence, credentials, and internal asset paths behind reviewer access. Test the public page as a signed-out visitor and check that private routes reject anonymous access.

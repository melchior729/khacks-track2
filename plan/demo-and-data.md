# Demo and data runbook

## Setup on another computer

From the repo root, create and activate a Python virtual environment, then run the following from `generate-db/`. Use a Python installation whose SQLite supports FTS5. Use an authorized local copy of the Fabieworks archive and an absolute path to the directory that directly contains `Avonbrook/`. The SQLite seed is `amb230_passport.sqlite` in the repo root. Copy it to a private writable working path before running commands that mutate it.

```powershell
cd generate-db
python -m pip install -r requirements.txt
$env:PASSPORT_DATA_DIR = 'C:/private/fabieworks'
$env:PASSPORT_DB = 'C:/private/amb230-demo.sqlite'
Copy-Item ../amb230_passport.sqlite -Destination $env:PASSPORT_DB
python -m passport order SO-26-0388
python -m passport evidence AMB-230 --field net_mass
```

On macOS or Linux, use `export` and `cp` with paths for that machine. The database and data-root settings can also be supplied as `--db` and `--data-dir` before the CLI subcommand. To regenerate the seed from authorized source files, run `python -m passport --db /private/new-seed.sqlite preload --no-track3` against a fresh target. For repeated rehearsals, restore the private clean seed between runs while the app is stopped.

To use the model, set `OPENAI_API_KEY`, `OPENAI_BASE_URL`, and `OPENAI_MODEL` in the process environment or host secrets. [The sample configuration](../generate-db/.env.example) shows the Spur endpoint and example model ID. Verify the model against the provider before rehearsal. It can also point to a compatible authorized local endpoint. The CLI reads environment variables and does not automatically load `.env`. Set `--extractor llm` on `import` to test the model explicitly, `--extractor rules` for an offline rehearsal, or leave the default `auto` to allow fallback. The importer expects the selected file's path relative to the data root. The exact two relative paths are in the [repo's CLI walkthrough](../README.md#demo-flow).

## What is already in the database

| Original document | Seeded records and fields | Source shown during review |
| --- | --- | --- |
| Released product spec and draft DPP workbook | Product code and description, released net weight, and separately sourced draft values and their stated status. | Spec page or exact draft sheet and range. |
| Customer purchase order and internal order acknowledgment | Buyer PO and internal sales order, product line, quantity, date, and order acknowledgment evidence. | The original commercial PDFs. |
| Approved supplier list, supplier certificate, and renewal letter | Supplier and site, historical approved status, certificate number, scope, validity dates, and dated renewal evidence. | Exact list row and certificate or letter page. |
| Internal receiving log | Material, supplier, lot, physical receipt date and quantity, references to the supplier invoice and delivery slip when given, and receiving inspection result. | The receiving workbook row. |
| Supplier invoice and delivery slip | The supplier's billed quantity, product or material and lot identifiers, and commercial delivery evidence. | The invoice page or delivery slip image. |
| Mill certificate | Material grade, identified lot, documented process locations, and lot-scoped claims where available. | The relevant page in the mill certificate. |

The supplier invoice is a bill to Avonbrook for its material purchase. The receiving log is Avonbrook's separate record that the material physically arrived. The customer PO places an order for the finished product. Match each record using its own identifiers and keep each source attached. The seed supports the documented AMB-230 scenario and comparison lots. Full-archive coverage and live ingestion of arbitrary invoices have not been established.

## Reviewer walkthrough

1. **Open the sales order.** The reviewer sees the product, buyer PO, acknowledgment, draft passport evidence, and upstream material records. Open a cited source to show the original and its location. The two live files are staged privately and their incremental evidence has yet to be imported on the clean seed.
2. **Import the buyer follow-up `.eml`.** This saved email asks for documented recycled content for the actual material lots used for the order. The importer creates an `order_requirements` row linked to the email body. If there are several order candidates, the reviewer confirms the right one. The requirement stays open while the allocation is missing.
3. **Import the French supplier technical-sheet PDF.** The text-readable product data sheet includes both supplier-typical figures and evidence for named lots. The importer creates separate scoped `claims` rows linked to the original page and relevant heading or quoted evidence. Show how a legitimate zero for a specific lot differs from the supplier typical value, and from an unknown order-level value.
4. **Review the weight conflict.** Open the released spec and the draft workbook from their citations. Approve the released spec's net-mass claim. The app writes a `review_decisions` record and retains the conflicting draft as evidence.
5. **Request the missing allocation.** The reviewer sees that a material lot exists and has supporting documents. There is still no evidence that establishes which lots went into this order. Record a `follow_up_requests` entry for Production. In the current CLI this creates an internal record. The order requirement remains pending.
6. **Publish and open the QR.** Publish the approved product fields into a new row in `passport_publications` with its `published_fields`. Open the buyer-facing URL in a signed-out browser. The published page shows the corrected weight and its permitted source label. The reviewer can still see the open order requirement and its original citation privately.

Every step is live in the web demo (generate-db/app/): login → order → cited sources → two live imports (mode shown per import) → approve released weight → Production follow-up (requirement stays pending) → publish → signed-out /passport/AMB-230 with QR (/passport/AMB-230/qr.svg). The steps above remain the canonical scenario description; the web demo walkthrough in the root README documents the exact commands. The CLI path still works for scriptable rehearsals.

## Acceptance checks

- A fresh copy of the seed opens the real demo order, and each reviewed claim opens the correct original and locator.
- Both live imports create cited records. Repeat import of the identical file produces no duplicate. Model mode and fallback mode are distinguishable in the demo.
- The product weight conflict shows the draft and released values. Approval chooses the released spec and preserves the draft evidence.
- The order requirement remains pending and has a recorded Production follow-up. The lot value, including zero, is visible only in its correct scope.
- Publishing saves a separate version. A signed-out browser can open the QR URL and see approved product fields only. Snapshot reads leave published values stable until another publication, and anonymous requests to private source routes are denied.

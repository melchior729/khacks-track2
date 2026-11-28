# Track 2 handoff

**Goal.** Build an evidence-backed Digital Product Passport for K-Dub Hacks Track 2. The user is an Avonbrook product or quality reviewer responding to a buyer's request for substantiated product information. They need to reconcile conflicting documents, tell the buyer which fields are supported, and identify what Production still needs to supply. The buyer gets a QR-accessible passport for the approved product fields.

The demo follows one product, `AMB-230`, and one sales order, `SO-26-0388`. The proof point is a reviewer correcting a draft product weight from the released engineering spec while leaving order-specific recycled content pending until the relevant material lots are documented. A supplier's typical value, a measured value for a known lot, and the lots actually used in an order are three different facts.

## Where to start

| File | What it covers |
| --- | --- |
| [Architecture](architecture.md) | Application boundaries, reuse points, AI versus code, private source access, publication, and build order. |
| [Demo and data runbook](demo-and-data.md) | Setup, preloaded records, both live imports, reviewer actions, reset, and acceptance checks. |
| [Repository README](../README.md) | Existing CLI commands and exact archive paths for the two live inputs. |
| [SQLite schema](../generate-db/passport/schema.sql) | Tables, foreign keys, and evidence views used by the CLI. |

## Current state and next work

The repo already contains a seeded SQLite database, source-file citations, a Python importer with rules and model modes, SQLite full-text search, and CLI commands for approval, recording a follow-up, and publishing a versioned JSON payload. Reuse those functions. The first demo covers this seeded case and the supported document types. General invoice ingestion, OCR, and integrations with an ERP or email inbox are outside the planned demo.

The next deliverable is a hosted web workflow that wraps the existing backend. Build the authenticated order review and source-opening flow, expose the two existing import types, and connect approval and publication. Then add the public passport page and QR URL, smoke-test on a clean seed, and rehearse the recorded and live demos. Confirm the web source routes and public field policy before exposing the demo URL. Track 2 can ship independently of the other tracks.

For three teammates, one person can own the seed, source links, and reset procedure. One can own live imports, grounded extraction, and order matching. One can own the web review, publication, deployment, and demo. Agree first on the order view response, source references, and the publication payload. See the [acceptance checks](demo-and-data.md#acceptance-checks) before dividing the work.

## Event and submission links

- [K-Dub Hacks challenge briefs and FAQ](https://kdubhacks.com/portal/documents) provide the official Track 2 scope and rubric. The rubric weights innovation 30%, end-to-end execution 20%, usefulness 20%, trust and control 15%, and presentation 15%.
- [Event schedule](https://kdubhacks.com/schedule) lists the Sunday, November 29, 2026 submission deadline at **3:00 p.m. ET**. Use the [submission portal](https://kdubhacks.com/portal/submissions) and track brief for the final checklist. Prepare a judge-accessible demo URL, a two-minute walkthrough within the brief's video range, and a repository README with setup, architecture, models, and next steps.
- [Event rules](https://kdubhacks.com/rules) and the challenge brief govern sponsor-data use. Get the originals through the event portal and the [Fabieworks data room](https://fabieworks.com/) using authorized access. The original asset and seed are already tracked in this repository. Confirm the existing public exposure with the team and organizer before sharing the repo or deploying it. Keep working copies of the originals and populated SQLite on authorized private storage.
- [Spur AI credits](https://kdubhacks.com/spur-ai-credits) and [Spur API docs](https://ai.spuric.com/docs) cover the optional hosted model. Configure a secret locally or via the host's secret manager. Confirm any external model provider is permitted for the material, or use an authorized local endpoint.

Optimize judging time around the working workflow. Show the evidence behind a correction, an open requirement the system refuses to guess at, and the buyer-facing result on a separate page. If the hosted model fails, use the rules path and disclose the fallback.

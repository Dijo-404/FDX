# FDX validation and release evidence

Validation recorded on 11 September 2026. This document consolidates the application review and monorepo hardening results.

## Changes

Event photographs retain their detected-face embeddings, model versions, bounding boxes, landmarks, quality information, and event-scoped identity UUIDs. Later enrollment encodes the submitted selfie once, then compares database vectors. It does not read or reprocess event images. Gallery views reuse persisted matches.

Migration `20260911_12` records embedding provenance and backfills valid older detection vectors from JSON. Cluster accumulation uses stored sums; compatible reprocessing preserves an existing identity when its face is still present. Concurrent workers serialize index writes and discard obsolete job attempts. Model compatibility, enrollment expiry, quality, and runner-up checks control matching.

Photo reprocessing, deletion, participant deletion, and retention now revoke affected gallery exports and release their recorded storage usage. Retention removes remaining identity vectors. Pending selfie uploads are removed before their database cleanup records are deleted.

Repository cleanup removes unused frontend assets, duplicate delivery controls, unused session/upload helpers, obsolete matching configuration, unused Python helpers, and decorative comments. Generated screenshots were moved outside the repository. Duplicate spreadsheet exports and their export helpers were removed; one detailed [cost-estimate workbook](aws-cost-estimate.xlsx) remains. The historical architecture image was replaced by maintained Mermaid diagrams, and dated review reports were consolidated here. Existing secrets, model files, and application data were preserved. Root formatting and lint commands cover maintained source and configuration files; generated data and binaries are excluded.

Production changes include startup configuration validation, immutable AWS release manifests, image digests, model mount permissions, GPU selection and healthchecks, database TLS, bounded container logs, and explicit proxy trust. NGINX discards untrusted forwarding headers; the internal API receives a sanitized client address. The README documents setup, architecture, persisted face relationships, upgrades, backups, and operations with Mermaid diagrams.

## Application hardening

Migration `20260911_11` makes manual gallery-email approval the default. All uploads and photos must finish successfully before sending. New uploads or processing attempts clear approval, and the email worker rechecks readiness under the event lock. Repeated approval does not enqueue duplicate messages. Older enrollment links can use the current direct-upload form without extending their expiry.

Session validation checks JWT claims, session ownership, and revocation across both API versions. Invitation acceptance is single-use. Suspended or expired tenants and expired or revoked participant links lose access. Bounded image decoding, spreadsheet expansion, imports, uploads, and downloads limit memory and storage consumption. Validation errors and ordinary access logs omit passwords and private link tokens.

Statistics use batched queries and report real totals even when a feed is capped. Connection pools and inference threads are configurable. ZIP generation streams photo content through temporary files and bounded multipart uploads. The frontend deduplicates requests, rejects stale responses, pauses hidden-tab polling, preserves unsaved settings, and uses accessible dialogs and navigation. Browser verification also covered participant enrollment, approval, private galleries, and mobile staff restrictions.

## Validation

| Check                                                         | Result                                                                                                                   |
| ------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| `make check`                                                  | Passed: repository formatting, lint, tests, and frontend production build                                                |
| Backend tests on a newly created PostgreSQL/pgvector database | 101 passed                                                                                                               |
| Frontend tests                                                | 18 passed                                                                                                                |
| Offline AWS publication tests                                 | 3 passed                                                                                                                 |
| Alembic upgrade and schema comparison                         | Passed through `20260911_12`; no schema drift                                                                            |
| CPU inference smoke tests                                     | 5 passed with verified ONNX files and a real face image                                                                  |
| Proxy integration                                             | Passed trusted/untrusted client IP and protocol handling, header sanitization, and invalid configuration rejection       |
| `tools/verify_platform.mjs` with a real face                  | Passed uploads, thumbnails, gallery access, staff restrictions, deletion, and quota release                              |
| `tools/verify_v2.mjs` with a real face                        | Passed enrollment, 512-dimensional embedding, processing, tenant isolation, approval, ZIP export, and session revocation |
| Browser smoke                                                 | Login and Super Admin dashboard rendered without JavaScript errors                                                       |
| Dependency audits                                             | No known vulnerabilities reported for frontend, backend, CPU, or GPU requirements                                        |
| Container builds                                              | API, web, and CPU inference images built successfully                                                                    |
| Infrastructure                                                | Compose variants, CloudFormation, and shell validation passed                                                            |

Backend tests emit two deprecation warnings from the installed Starlette/AnyIO test-client dependencies. They do not fail the suite. Live checks used disposable local containers, generated credentials, local private storage, and the development email outbox.

The earlier application review also verified concurrent migrations against a fresh database and two healthy API replicas serving 80 dashboard requests at concurrency eight without errors. That small local smoke test is separate from a representative capacity benchmark.

## Deployment limits

No AWS deployment, real external email delivery, managed-service failover test, GPU execution, representative capacity benchmark, or backup restoration was performed. Container operating-system packages were not comprehensively scanned. Those checks require the target staging environment. Face clusters are similarity-based estimates; model accuracy and thresholds need validation against the intended event population. Stored-vector lookup currently performs exact comparisons within the event, so large-event latency must be measured before setting capacity commitments. Some legacy participant and delivery lists still need complete pagination for large tenants.

Email status records provider acceptance rather than inbox receipt. Resend deduplication has a finite window, and SES can duplicate mail if a worker crashes after provider acceptance but before committing. Provider webhooks need the application's authenticated HMAC forwarding contract; see [deployment guidance](../deploy/README.md).

Apply the migration before starting the new application version. A new selfie still requires its own inference pass. Changing embedding models requires deliberate reprocessing and re-enrollment; existing vectors from incompatible models are not silently compared.

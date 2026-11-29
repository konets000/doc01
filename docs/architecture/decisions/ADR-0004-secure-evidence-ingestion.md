# ADR-0004: Quarantine-first evidence ingestion and proof-linked verification

- **Status:** Accepted for the initial DOC01 evidence API
- **Date:** 2026-11-29
- **Scope:** Evidence upload, private storage, malware scanning, retrieval and assertion verification

## Context

DOC01 already represented evidence artifacts, immutable artifact versions and assertion/evidence links in PostgreSQL. It did not have an upload path, a private storage adapter, a malware-scanning lifecycle or access-controlled file retrieval. The assertion verification route could mark a claim verified using reviewer notes alone, without any evidence artifact attached to the claim.

That distinction is fundamental: an assertion records what a source claims; an evidence artifact preserves a supporting or contradicting record; a verification records a reviewer decision under a named procedure. None should silently substitute for another.

## Decision

### 1. Uploads are assertion-bound and quarantine-first

An upload is associated with one vehicle assertion and must belong to the same vehicle subject. The uploader must have a current vehicle-passport relationship. A contributor may attach evidence only to assertions they created.

The first release accepts only:
- PDF for documents and inspection reports;
- JPEG, PNG or WebP for images.

The application detects file type from the file signature, not the client-provided MIME header or filename. Filenames are retained only as sanitized display metadata. The private storage key is a server-generated random identifier.

A streamed upload is limited by `EVIDENCE_MAX_UPLOAD_BYTES` (25 MiB by default). The API records the actual byte count and SHA-256 digest.

### 2. Quarantine is a database and storage state

Objects are written with restrictive permissions to a private `quarantine/` directory. They are not served by static hosting, and no public object URL is created.

Each artifact begins with `lifecycle_status='quarantined'`. The database permits only one terminal transition from quarantine:
- `available` after a recorded clean malware scan;
- `rejected` after a recorded infected scan.

An inconclusive or unavailable scanner leaves the artifact quarantined. Quarantined and rejected objects cannot be downloaded. Clean objects are atomically moved to a distinct private `objects/` directory.

The initial storage adapter is a private local filesystem volume. Production must mount persistent encrypted storage, protect backups and restrict filesystem access to the API process. A distributed S3-compatible adapter and multi-region replication are follow-up infrastructure work; a local filesystem must not be shared across horizontally scaled API instances.

### 3. Malware scanning fails closed

The application supports ClamAV's clamd INSTREAM protocol. Production configuration refuses to start unless `EVIDENCE_SCAN_MODE=clamav`. A scanner timeout, unavailable daemon or malformed response produces an inconclusive result, never a clean result.

Development may disable scanning to exercise upload and quarantine behavior. This does not make those files downloadable or eligible to support verification. A platform reviewer can retry scanning a quarantined object after scanner availability is restored.

The automated test suite uses a deterministic scanner fixture. It does not claim to validate a production ClamAV daemon or its signature database; deployment acceptance must verify the real scanner service and update process.

### 4. File retrieval is authenticated and narrowly scoped

There are no public object URLs. The initial download endpoint permits only:
- the participant who uploaded the artifact, while they retain a current vehicle-passport relationship;
- an authenticated platform reviewer with `platform:verify`.

Files are returned as attachments with `application/octet-stream`, `X-Content-Type-Options: nosniff`, private no-store caching and a sandbox content policy. Raw storage keys and filesystem paths are not returned.

This first release intentionally does not infer evidence-download permission from ownership, organization membership, vehicle inventory or a selling mandate. Explicit grants for principals, owners, inspectors and other professionals require a separate resource-sharing contract and audit trail.

### 5. Verification requires clean attached evidence

For a `confirmed` verification, the API requires at least one assertion-evidence link whose relationship is `supports` or `derived_from`, whose artifact is `available`, and whose exact version has a recorded clean malware scan.

The verification stores immutable references to the artifact versions considered. A PostgreSQL trigger independently prevents an assertion from transitioning to `verified` unless such clean attached evidence exists. Reviewer notes alone are insufficient.

A `not_confirmed` or `inconclusive` review may still be recorded without clean evidence because those outcomes do not establish the claim as true. Any available supporting evidence is nevertheless linked to the verification record.

### 6. Audit without copying document contents

Upload, scan, download and verification actions create domain events. Events carry identifiers, hashes, file sizes, media type, lifecycle status and actor information as appropriate; they do not contain document bytes, raw file contents or extracted sensitive data.

Artifact versions, artifact scan reviews and verification-evidence links are immutable. The artifact's lifecycle status is allowed only the guarded quarantine-to-available/rejected transition.

## Consequences

Positive:
- Unscanned files are never downloadable and cannot support a verified claim.
- File type, byte count and content hash are recorded independently of user-supplied headers.
- Assertion, evidence and verification remain separate but explicitly linked.
- Access is private by default and auditable.

Costs and remaining work:
- ClamAV service health, signature updates, timeouts and capacity require production monitoring.
- The initial storage adapter is single-node local storage; multi-node object storage and disaster recovery are not implemented.
- Reverse proxies must enforce an appropriate request-body limit as multipart parsing may spool the request before the application-level byte counter runs.
- Quarantine retention, rejected-file deletion, malware incident response and legal retention rules need a dedicated operational policy.
- Current downloads are limited to the uploader and platform reviewers; fine-grained evidence-sharing grants and consent UX are follow-up work.
- PDFs and images are treated as untrusted attachments and are not transformed, previewed or OCR-processed by this API.
- Automated tests stub the ClamAV result. A production acceptance test must scan a benign file and an EICAR test file against the deployed ClamAV daemon.
- At-rest encryption, encrypted backups, rate limiting, tenant quotas and upload abuse monitoring are production release requirements.

## Required tests

- A normal, signature-valid file is stored privately with a generated object key and correct SHA-256 and byte count.
- Unsupported or spoofed file signatures are rejected.
- A disabled or inconclusive scanner leaves the artifact quarantined and unavailable.
- An infected scan rejects the artifact and prevents download.
- A clean scan promotes the object and permits only the uploader/platform reviewer to download it.
- A current contributor cannot attach evidence to another participant's assertion.
- A confirmed verification without a clean supporting artifact is rejected by the API and by PostgreSQL.
- A successful verification records the exact artifact version in `evidence.verification_evidence`.
- Upload, scan, download and verification events do not include file contents.

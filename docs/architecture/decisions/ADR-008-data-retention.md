# ADR-008: Data Retention and Archival Policy

- Status: Accepted
- Date: 2026-12-09

## Context

TechPulse must preserve useful research history while controlling storage
growth, respecting publisher restrictions, and cleaning up temporary
operational data.

Retaining all retrieved article content, logs, and temporary artifacts
indefinitely is not appropriate. Deleting all historical information
would undermine research traceability and evidence history.

## Decision

Adopt a hybrid retention policy. Preserve core research records
indefinitely by default and apply finite retention periods to original
content and operational data.

### Retention Defaults

| Data category | Default retention |
|---|---|
| Company and publisher records | Indefinite |
| Article metadata and URLs | Indefinite |
| Original article content | 90 days, configurable per source |
| Claims and structured evidence records | Indefinite |
| Events and event relationships | Indefinite |
| Verification decisions and history | Indefinite |
| Claim relationships | Indefinite |
| User corrections and audit history | Indefinite by default |
| Worker execution logs | 30 days |
| Notification delivery attempts | 90 days |
| Temporary files and extraction artifacts | 7 days |
| Database backups | 30-day rolling retention |

These periods are defaults. Retention configuration must be centralized
and must not be hardcoded into individual business operations.

### Publisher Restrictions and Legal Requirements

Publisher terms, licensing restrictions, applicable law, and valid
removal requirements take precedence over default retention periods.

Original article content and source excerpts may only be retained
to the extent permitted.

Where content must expire or be removed, preserve permissible article
metadata, provenance, content hashes, and historical references.
Record the content-retention or removal status. Do not silently erase
research history.

### Research History

Company and publisher identities, article metadata, claims, structured
evidence relationships, events, claim relationships, verification
decisions, and their histories must remain available indefinitely
by default.

A source becoming unavailable does not justify deleting its historical
reference. Record the source's availability or retrieval status.

Retention of source excerpts remains subject to publisher permissions
and applicable restrictions.

### Cleanup and Archival

Scheduled cleanup must run through the background worker.

Cleanup operations must:

- Support dry-run execution.
- Record execution results and failures.
- Be safe to retry.
- Avoid deleting records referenced by retained research history.
- Respect source-specific retention settings and legal restrictions.
- Preserve auditability of retention and removal actions.
- Avoid destructive cleanup when required safety checks fail.

Temporary artifacts must not be confused with retained research records.

### Backups

Maintain a configurable 30-day rolling backup window by default.

Backup cleanup must not remove the last known usable backup before
a replacement backup has been created and verified.

Backup and restore procedures must be tested. Backup retention
does not replace the retention policy for live application data.

## Consequences

### Positive

- Preserves long-term research traceability.
- Limits unnecessary storage growth.
- Supports different publisher content restrictions.
- Provides predictable operational cleanup.
- Makes retention behavior configurable and auditable.

### Trade-offs

- Source-specific policies increase configuration complexity.
- Cleanup requires careful handling of references and historical records.
- Backup verification adds operational work.
- Some historical research may retain metadata without retaining
  the original article content.

## Alternatives Considered

### Retain All Data Indefinitely

Rejected because operational logs, temporary artifacts, and original
publisher content should not all have permanent retention.

### Delete All Data After a Fixed Period

Rejected because it would damage historical research, evidence
traceability, and verification history.

### Apply One Retention Period to Every Data Type

Rejected because research records, publisher content, logs, and
temporary files have different retention requirements.

## Review Conditions

Reconsider this decision if publisher terms, applicable law, storage
requirements, deployment scale, or operational experience materially
change the retention requirements.
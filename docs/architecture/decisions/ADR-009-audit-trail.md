# ADR-009: Audit Trail and Activity Recording

- Status: Accepted
- Date: 2026-12-09

## Context

TechPulse performs automated ingestion, event grouping, evidence
assessment, notification delivery, and other background operations.
It also allows human corrections and configuration changes.

The system needs a reliable history of significant actions so that
changes can be investigated and explained.

Operational logs alone are insufficient because they are temporary
and contain a different category of information from permanent
business and research history.

## Decision

Maintain a dedicated AuditLog record for significant human and
automated application actions.

### Audit Record Contents

Each audit record must capture:

- Unique UUID.
- Actor type: Human or System.
- Actor identifier, where applicable.
- Action performed.
- Target entity type and entity UUID.
- UTC timestamp.
- Previous and resulting values, or a safe change summary.
- Reason or explanation, where applicable.
- Correlation identifier or background job identifier, where applicable.

Records must contain sufficient information to explain what changed,
who or what initiated it, when it happened, and the relevant context.

### Audited Activities

The audit trail should include significant actions such as:

- Company, publisher, and source creation or modification.
- Manual article corrections.
- Claim and evidence relationship changes.
- Verification assessment overrides.
- Event merge, split, and archival decisions.
- Configuration and retention policy changes.
- Notification configuration changes.
- Retention and content-removal operations.

Routine RSS polling, ordinary HTTP requests, and debug messages
must not generate permanent audit records. These belong in
operational logging.

### Integrity and Access

Audit records must be append-only from the application's perspective.

Existing records must not be silently modified or deleted.
Audit writes must go through controlled application services.

Database permissions and application access controls must restrict
audit-record modifications to authorized operations.

Application-level append-only behavior does not guarantee protection
against direct database modification or privileged administrators.
TechPulse must not claim cryptographic immutability unless a separate
tamper-evident mechanism is implemented and tested.

### Security and Data Minimization

Audit records must never contain passwords, API keys, access tokens,
or other secret values.

Avoid storing unnecessary personal information or duplicating
complete article content.

Previous and resulting values must be filtered before recording
sensitive configuration changes.

### Retention

Audit history is retained indefinitely by default, consistent with
ADR-008.

Applicable legal requirements and valid removal obligations take
precedence. Retention and removal operations must themselves
remain auditable where legally permitted.

### Relationship to Operational Logging

Audit records and operational logs serve different purposes:

- AuditLog records significant business, research, configuration,
  and security-relevant changes.
- Operational logs record runtime behavior, diagnostics,
  and execution details.
- Worker execution history records job attempts, outcomes,
  and recovery information.

These records must have separate retention and cleanup policies.

## Consequences

### Positive

- Significant changes remain explainable and traceable.
- Human corrections and automated actions have clear attribution.
- Research and verification history can be investigated.
- Operational logging remains separate from permanent audit history.
- Sensitive information is excluded through explicit data-minimization rules.

### Trade-offs

- Audit writes add database activity.
- Change summaries require careful design to avoid storing secrets.
- Append-only behavior requires controlled write paths.
- Database-level tampering remains possible without additional
  tamper-evident infrastructure.

## Alternatives Considered

### Operational Logs as the Only History

Rejected because operational logs are temporary and do not provide
a structured record of significant entity changes.

### Audit Every Runtime Operation

Rejected because routine polling, requests, and diagnostics would
create excessive permanent records without meaningful audit value.

### Claim Cryptographic Immutability Without Implementation

Rejected because application-level append-only behavior alone
does not provide cryptographic tamper resistance.

## Review Conditions

Reconsider this decision if authentication, multi-user access,
regulatory requirements, tamper-evident storage, or deployment
scale materially changes audit requirements.
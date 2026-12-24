# TechPulse - Requirements Traceability Matrix

- **Status:** Proposed for implementation tracking
- **Date:** 2026-12-09
- **Architecture:** Modular monolith
- **Scope:** Full product release

## 1. Purpose

This document maps approved product requirements to implementation
phases and verification activities.

Every requirement must be traceable to implementation work and
acceptance evidence. A feature is not considered complete merely
because its code exists.

## 2. Requirement Status Definitions

- **Not Started:** Implementation has not begun.
- **In Progress:** Implementation is underway.
- **Implemented:** Code is present, but acceptance checks may remain.
- **Verified:** Acceptance criteria and required tests have passed.
- **Deferred:** Explicitly postponed with a documented reason.

All requirements begin as Not Started.

## 3. Traceability Matrix

| ID | Requirement | Phase | Acceptance Criteria | Verification |
|---|---|---|---|---|
| REQ-001 | Company management | 2 | Create, edit, disable and identify companies using normalized unique identities, aliases, domains and keywords. Duplicate handling must be safe. | Unit, integration, workflow |
| REQ-002 | Publisher, source and origin management | 2 | Publishers, sources and origins are distinct records. Ownership, category, feed, discovery method, provenance and health are retained. Unknown provenance remains unknown. | Unit, integration |
| REQ-003 | Search provider evaluation | 0, 3 | Prepare the evaluation plan in Phase 0. Before Phase 3 integration or selection, compare candidates using public documentation and evidence for terms, pricing, coverage, metadata quality, rate limits, reliability, privacy and duplicate quality. Record the comparison, limitations and decision rationale. | Evaluation plan and comparison report, integration |
| REQ-004 | News ingestion | 2 | Ingest RSS/Atom, permitted public pages, official sources and manually submitted URLs. Preserve attribution, timestamps, metadata, content hashes and retrieval status. Routine ingestion must not depend on AI or search-provider availability. | Unit, integration, workflow |
| REQ-005 | Article normalization and deduplication | 2 | Normalize canonical URLs and tracking parameters. Detect duplicate articles without discarding distinct reporting or provenance. Ambiguous candidates remain separate until resolved; human review is optional. | Unit, integration |
| REQ-006 | Company relevance and automated event grouping | 3 | Match articles to companies using explainable rules. Automatically detect and group related coverage into events. Support high-confidence event creation, association, merging and splitting with preserved history and reversible decisions. Keep ambiguous relationships separate for optional review. Articles, events and claims remain distinct. | Unit, evaluation, workflow |
| REQ-007 | Claim extraction and attribution | 4 | Represent useful claims as atomic statements. Preserve source article, excerpt, attribution and statement classification. Keep company-reported, third-party reported, directly observed and unknown attribution distinct from evidence assessment. Claim extraction must not require independent verification of every article. | Unit, integration |
| REQ-008 | Evidence and provenance | 4 | When evidence assessment is performed, link evidence to individual claims with source URL, publisher, excerpt, relationship, known origin and assessment history. Preserve supporting, contradicting and contextual evidence. Unknown provenance remains unknown. | Unit, integration, workflow |
| REQ-009 | Optional evidence assessment and human review | 4 | Support Not assessed, Supporting evidence found, Independently corroborated, Contradictory evidence found, Mixed evidence and Insufficient evidence. Apply the configured independent-origin threshold only when assigning Independently corroborated. Keep attribution separate from evidence assessment. AI confidence alone cannot establish factual accuracy. Human review is optional and corrections are auditable. Neither corroboration nor human review may gate routine news delivery. | Unit, workflow, security |
| REQ-010 | Optional AI integration | 5 | AI providers are replaceable. AI-disabled operation remains functional. Outputs are schema-validated and reference source material. AI may assist extraction, event grouping, relationship detection and evidence assessment without making unsupported truth claims. | Unit, integration, evaluation |
| REQ-011 | Intelligence ranking and analysis | 5 | Ranking considers explainable company relevance, recency, event significance and source characteristics. Evidence status and assessment completeness may provide additional context but must remain separate from relevance. Lack of assessment must not automatically imply low credibility or irrelevance. | Unit, evaluation |
| REQ-012 | Event-based alerts and Telegram notifications | 6 | Send an initial notification for a new relevant event. Avoid repetitive notifications for routine additional coverage of the same event. Notify on meaningful developments, material corrections or significant contradictory evidence where configured. Keep every article accessible in the dashboard. Persist alert and delivery history; support retries, idempotency and uncertain delivery handling. Routine alerts must not wait for corroboration or human review. | Integration, workflow |
| REQ-013 | Streamlit dashboard | 6 | Provide company, news, event, research, evidence review, intelligence, alert, source and system-health interfaces. Show attribution and evidence assessment as separate information. | Integration, workflow, UI |
| REQ-014 | Independent background worker | 1, 2, 6 | Phase 1 establishes minimum durable job records and safe claim/lease execution primitives. Phase 2 uses them to run ingestion independently of the dashboard. Phase 6 completes worker lifecycle operations, monitoring, heartbeats, bounded retries, graceful shutdown, stale-job recovery and operator visibility. | Unit, integration, workflow |
| REQ-015 | Security and access boundaries | 7 | Default to loopback access. Protect secrets, validate external URLs and redirects, defend against SSRF and treat external content as untrusted. | Security, integration |
| REQ-016 | Backup, restore and operations | 7 | Provide documented backup and restore procedures. Verify restoration through repeatable tests. Document installation and operational recovery. | Integration, deployment |
| REQ-017 | Testing, release and documentation | 1-7 | Maintain automated tests, linting, type checks, migration checks, security tests and installation documentation. Release only after defined gates pass. | CI, integration, security, deployment |

## 4. Cross-Cutting Acceptance Requirements

The following rules apply across multiple requirements.

### 4.1 Attribution and Evidence Integrity

- Publisher count must not be treated as independent-origin count.
- Syndicated copies must not inflate independent corroboration.
- Official company announcements establish what the company announced,
  not independent proof of every associated claim.
- Company-reported attribution must remain distinct from evidence assessment.
- Relevant official announcements must be reported with clear attribution
  without waiting for independent corroboration.
- Supporting and contradicting evidence must be preserved.
- Insufficient evidence must not be treated as proof that a claim is false.
- Not assessed must remain distinct from Insufficient evidence.
- Evidence assessments must retain their history, source references and rationale.
- Independent corroboration requires the configured threshold of distinct,
  independently assessed information origins.
- Unknown provenance must not be counted as independent evidence.

### 4.2 AI Independence and Human Review

- The application must support core workflows with AI disabled.
- AI output must be validated before it is accepted.
- AI confidence is not evidence and cannot by itself establish factual accuracy.
- AI may assist with extraction, attribution, event grouping, relationship
  detection, evidence discovery and assessment.
- Automated conclusions must preserve source references, uncertainty and
  assessment methods.
- Human review is optional for routine news processing.
- Human corrections and overrides must be auditable.
- Neither AI assessment nor human approval is a prerequisite for routine
  news discovery, event grouping or delivery.
- Provider failures must not corrupt persisted records or duplicate side effects.

### 4.3 Event Integrity and Notification Policy

- Articles, events and claims remain distinct entities.
- High-confidence event grouping may run automatically.
- Ambiguous event relationships must not be forced into a single event.
- Event merges and splits must preserve lineage and decision history.
- Event decisions must be traceable and reversible.
- A new relevant event should produce one initial notification.
- Routine additional coverage should not generate repetitive notifications.
- Meaningful developments, material corrections and significant contradictions
  may generate subsequent notifications.
- Every discovered relevant article must remain accessible even when no
  notification is sent.

### 4.4 Operational Independence

- Dashboard activity must not control worker scheduling.
- Worker failures must not make the dashboard unusable.
- Job retries must be bounded and idempotent.
- Notification dispatch must use a transactional outbox so notification
  intent is persisted atomically with the corresponding business operation.
  External provider calls must occur outside database transactions.
- Operational failures must be visible and recoverable.

### 4.5 Data and Security

- SQLite is the default database; PostgreSQL is an optional target.
- PostgreSQL references to a supported deployment target in accepted ADRs
  describe the intended architecture. They do not claim validated
  compatibility until the required database tests pass.
- Alembic owns schema migrations.
- Application startup must not silently modify the schema.
- Secrets and local databases must not enter version control.
- External retrieval must respect publisher restrictions.
- Remote access must remain disabled unless explicitly configured
  with appropriate security controls.

## 5. Phase Completion Gates

| Phase | Completion Gate |
|---|---|
| 0 - Preparation | Repository audit and reuse report, requirements mapping, implementation blueprint and search-provider evaluation plan are documented. Provider candidates are compared using public evidence before Phase 3 selection; no provider is selected without a recorded comparison. |
| 1 - Foundation | Package, configuration, persistence foundation, migrations, CI, baseline tests and minimum durable job execution foundation work. |
| 2 - Ingestion | Company/source management and ingestion pass acceptance tests; ingestion can execute automatically using Phase 1 job primitives while independent of dashboard activity. |
| 3 - Discovery | Provider integration follows a documented comparison and decision. Company relevance matching and automated event grouping pass evaluation tests, including ambiguous and reversible event decisions. Full intelligence ranking is excluded. |
| 4 - Evidence | Claim attribution, optional evidence assessment, provenance tracking and optional human correction workflows pass tests. Routine ingestion, event processing and notifications do not wait for corroboration or human review. |
| 5 - Intelligence | Optional AI, structured outputs and explainable intelligence ranking work, including AI-disabled tests. |
| 6 - Application | Dashboard, worker operational visibility and monitoring, and event-based notification delivery through the transactional outbox work end to end. Phase 1/2 job and ingestion foundations are extended, not reimplemented. |
| 7 - Release | Security, backup/restore, deployment, documentation and release gates pass. PostgreSQL is not called validated until compatibility tests pass. |

A phase must not be marked complete solely because its implementation
has been merged. Its acceptance evidence must also be recorded.

## 6. Deferred or Conditional Capabilities

The following are not mandatory for the initial release:

- Docker-based deployment.
- Making PostgreSQL mandatory for local installations. SQLite remains the
  default local database; PostgreSQL is an intended first-release target
  and must pass compatibility tests before being called validated.
- Remote access and multi-user authentication.
- Additional notification providers.
- Automatic social media publishing.

Automatic social media publishing is outside the approved product scope.

## 7. Implementation Tracking

For each requirement, implementation tracking should record:

- Requirement ID.
- Implementation issue or task.
- Relevant source modules.
- Test files and test results.
- Known limitations.
- Review date.
- Final verification status.

Do not mark a requirement Verified without reproducible acceptance
evidence.

## 8. Change Control

Changes to approved requirements must record:

- The requirement being changed.
- Reason for the change.
- Impact on architecture and other requirements.
- Updated acceptance criteria.
- Required ADR or documentation changes.

Material architectural changes require review of the relevant ADRs.

## 9. Review Conditions

Review this matrix when product scope, architecture, security
requirements, provider capabilities or release criteria change.

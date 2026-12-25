# TechPulse - Conceptual Data Model

- **Status:** Proposed
- **Date:** 2026-12-09
- **Database strategy:** SQLite default; PostgreSQL intended first-release target, pending compatibility validation

## 1. Purpose

This document defines the conceptual data model for TechPulse.
It establishes entity responsibilities, relationships, cardinalities,
and data integrity requirements before ORM implementation.

The model must preserve source provenance, evidence history,
and the distinction between publishers, origins, articles, events,
claims, and evidence.

## 2. Core Design Principles

- Business entities remain independent of ORM implementation details.
- Publisher identity and information origin are separate concepts.
- Articles, events, claims, and evidence are separate entities.
- Original source material must remain distinguishable from generated content.
- Unknown provenance must remain explicitly unknown.
- Historical verification decisions must be preserved.
- Relationships must support the actual many-to-many cases described below.
- Database constraints must protect data integrity.
- Deletion must not silently destroy research history.

## 3. Entity Groups

### 3.1 Company Management

#### Company
Represents an organization monitored by TechPulse.

Expected attributes:
- Unique identifier.
- Canonical name.
- Description.
- Monitoring status.
- Created and updated timestamps.

#### CompanyAlias
Stores alternative names, abbreviations and known identifiers.

#### CompanyDomain
Stores official and associated domains with domain classification.

#### CompanyRelationship
Represents relationships such as parent company, subsidiary,
brand, or product.

Relationships:
- Company has many aliases.
- Company has many domains.
- Company can have many relationships with other companies.

### 3.2 Publisher and Source Management

#### Publisher

Represents the organization or publication responsible for publishing
an article.

Expected attributes:
- Unique identifier.
- Display name.
- Normalized identity.
- Publisher type.
- Known publishing domains.
- Review status.

Rules:
- Each publication retains its own Publisher identity.
- Common ownership does not merge distinct Publisher records.
- Parent and subsidiary relationships are represented separately through
  PublisherRelationship.
- Publisher identity alone does not establish information origin or
  reporting independence.

#### PublisherRelationship

Represents a documented organizational relationship between two publishers.

Expected attributes:
- Unique identifier.
- Subject publisher reference.
- Related publisher reference.
- Relationship type.
- Effective-from date, when known.
- Effective-to date, when known.
- Supporting evidence references.
- Review status.
- Recorded timestamp.

Rules:
- Relationship direction and type must be explicit.
- Supported relationship types include parent, subsidiary, owned-by,
  and acquired-by.
- A publisher must not have a relationship with itself.
- Historical relationships must remain distinguishable from current
  relationships.
- Supporting evidence and review status must be retained.
- Common ownership does not automatically establish shared reporting
  origin or reporting dependence.
- Publisher independence must be assessed separately using provenance
  evidence.
- Unverified relationships must remain marked as unverified or requiring review.

#### Origin

Represents the identifiable underlying source from which information
originated, such as an original company announcement, regulatory filing,
research report, interview, dataset, or original reporting.

Expected attributes:
- Unique identifier.
- Origin type.
- Origin title or description.
- Canonical reference URL or document identifier, when available.
- Originating organization or entity, when known.
- Original publication timestamp, when known.
- First-observed timestamp.
- Provenance status.
- Supporting provenance evidence references.

Origin type values should distinguish company announcements,
regulatory filings, research reports, interviews, datasets,
original reporting, and other identifiable origin types.

Rules:
- Origin identity must be supported by traceable provenance information.
- Origin identity must not be inferred solely from publisher identity,
  publisher ownership, or similar article wording.
- Publisher identity and origin identity must remain separate.
- Provenance status and independence assessment are separate concepts.
- An origin with unknown or disputed provenance must not be treated
  as an established independent origin.
- Unknown origin must remain explicitly unknown until supported by evidence.
- Historical origin and provenance information must remain traceable
  when new information changes an earlier assessment.

#### Source
Represents a configured collection or discovery endpoint, such as
an RSS feed, Atom feed, newsroom, website, or search integration.

Expected attributes include:
- Source type.
- URL or feed address.
- Publisher association when known.
- Discovery method.
- Reliability and review status.
- Health and retrieval information.

Relationships:
- Publisher can have many sources.
- Publisher can publish many articles.
- Source can be associated with many articles through ArticleSource.
- An article may be discovered through multiple sources.
- Origin can be associated with many articles.

#### ArticleSource

Associates an article with a source through which it was discovered.

Each record represents one unique article-source relationship.

Expected attributes:
- Unique identifier.
- Article reference.
- Source reference.
- First-seen timestamp.
- Last-seen timestamp.
- Discovery method.
- Latest retrieval status.
- Source-specific metadata where applicable.

Rules:
- One article may be associated with multiple sources.
- One source may be associated with multiple articles.
- Each article-source pair must be unique.
- Rediscovery updates the existing association rather than creating
  a duplicate relationship or article.
- First-seen and last-seen information must be preserved.
- Article identity remains independent of discovery-source identity.

### 3.3 News and Event Management

#### Article
Represents an individual published content item.

Expected attributes:
- Unique identifier.
- Normalized canonical URL used for article identity matching.
- Original discovered URL, preserved verbatim.
- Publisher-declared canonical URL, preserved verbatim when available.
- Final response URL when retrieval follows redirects, preserved separately
  when different.
- Title.
- Description.
- Original extracted content where permitted.
- Publication timestamp.
- Discovery timestamp.
- Retrieval timestamp.
- Content hash.
- Extraction status.
- Publisher reference when known.

Generated summaries must not overwrite original source content.

#### ArticleOrigin
Associates an article with one or more identified information origins.

An unknown origin must not be replaced with an assumed origin.

#### Event

Represents a distinct real-world development reported by one or more articles.

Expected attributes:
- Unique identifier.
- Title.
- Description.
- Event category.
- Event date when known.
- Lifecycle status.
- Created and updated timestamps.

Lifecycle statuses:
- Proposed.
- Active.
- Merged.
- Split.
- Archived.

Rules:
- Event identity is independent of article identity.
- Event creation and grouping must use traceable evidence, article relationships, and configured confidence criteria.
- High-confidence event creation, article association, merging, and splitting may be performed automatically by deterministic or AI-assisted workflows.
- Automated event decisions must retain their method, rationale, confidence information where applicable, and decision history.
- Automated event operations must be reversible without destroying original event or article records.
- Ambiguous event relationships must remain separate until resolved. Optional human review may resolve them.
- Merged and split events remain available for historical reference.
- Lifecycle changes must be auditable.

#### EventArticle

Associates articles with events.

**Cardinality: unrestricted many-to-many.**

Rules:
- One article may be associated with zero, one, or many events.
- One event may contain zero, one, or many articles.
- No fixed cardinality limit is imposed.
- Association records are independent of article and event records.
- Association changes must preserve an audit record of the previous
  and resulting relationships.
- Historical association changes must remain traceable.
- The model must not require every article to belong to an event.

#### EventRelationship

Records directional relationships between events created through
lifecycle operations.

Expected attributes:
- Unique identifier.
- Source event reference.
- Target event reference.
- Relationship type.
- Decision group identifier.
- Responsible actor or reviewer.
- Decision timestamp.
- Rationale.

Supported relationship types:
- Merged into: The source event was merged into the target event.
- Split into: The source event produced the target successor event.

Rules:
- A merge records each merged event's relationship to the selected
  surviving event.
- A split records each successor event's relationship to its original
  event.
- Relationships must not be deleted when event status changes.
- Decision group identifiers connect multiple relationships belonging
  to the same merge or split operation.
- Source and target events must be distinct.
- Event relationship history must remain auditable.

#### ArticleCompanyMatch
Records the relationship between an article and a monitored company.

It should preserve the matching method, relevance information,
and explanation where available.

### 3.4 Claims and Evidence

#### Claim

Represents one atomic statement extracted from or entered against
an article.

Expected attributes:
- Unique identifier.
- Claim text representing one atomic statement where practical.
- Claim attribution.
- Statement type classification.
- Source article.
- Original source excerpt.
- Extraction method and extraction metadata.
- Created and updated timestamps.

Claim attribution values:
- Company-reported.
- Third-party reported.
- Directly observed.
- Unknown or unclear.

Statement type values:
- Factual assertion.
- Opinion or interpretation.
- Prediction.
- Marketing or promotional claim.

Rules:
- Attribution and statement type are separate dimensions.
- A claim may be both company-reported and a marketing claim.
- Attribution and statement type do not establish whether a claim is true or false.
- Evidence assessment is stored separately through VerificationDecision history.
- The latest applicable VerificationDecision is the authoritative current evidence assessment for a claim. Do not maintain a competing independent assessment status on Claim.
- Claim extraction may be selective and should prioritize relevant or material statements rather than requiring every sentence in every article to become a claim.
- Original source excerpts must remain distinguishable from extracted or generated claim text.

Claims from different articles remain separate records even when
their wording is identical or substantially similar.

#### ClaimRelationship

Connects related claims without merging their identities or source records.

Supported relationship types:
- Equivalent: Claims express substantially the same statement.
- Supports: One claim provides support for another.
- Contradicts: Claims express incompatible statements.
- Qualifies: One claim adds a limitation or qualification to another.
- Contextualizes: One claim provides relevant context for another.

Expected attributes:
- Unique identifier.
- Source claim reference.
- Target claim reference.
- Relationship type.
- Detection method.
- Confidence information where applicable.
- Explanation or rationale.
- Relationship review status, independent of claim evidence assessment.
- Created and updated timestamps.

Rules:
- Claims must remain separate records tied to their original articles.
- AI and deterministic processes may identify relationships automatically.
- Automated relationships must retain their detection method and rationale.
- Human reviewers may confirm, correct, or reject relationships.
- Human review is not required for routine relationship detection.
- Equivalent relationships are logically symmetric.
- Supports, contradicts, qualifies, and contextualizes relationships
  retain source-to-target direction.
- Similar wording alone does not establish factual equivalence.

#### Evidence

Represents source material relevant to a specific claim.

Expected attributes:
- Unique identifier.
- Claim reference.
- Source article or permitted source reference.
- Exact source excerpt, subject to applicable retention and licensing restrictions.
- Source URL or permitted document reference.
- Publisher reference, when known.
- Source reference, when known.
- Origin reference, when established.
- Evidence relationship to the claim.
- Provenance assessment status.
- Independence assessment status.
- Evidence capture timestamp.
- Content hash or equivalent integrity reference, where applicable.

Evidence relationships:
- Supports.
- Contradicts.
- Contextualizes.

Rules:
- Each evidence record must be associated with the claim it is relevant to.
- Publisher, source, and origin are separate references and must not be treated as interchangeable.
- Origin reference may remain absent when the underlying origin is unknown.
- Provenance assessment and independence assessment must remain separate.
- An unknown, uncertain, or disputed origin must not be counted as an established independent origin.
- Evidence from publishers repeating the same underlying origin must not be counted as independent corroboration.
- Evidence excerpts must retain their source attribution and must not be replaced by AI-generated summaries.
- Evidence corrections and changes in provenance must preserve their historical assessment trail.
- Missing or expired source content must not silently erase permissible provenance metadata or historical evidence references.

#### EvidenceReview

Stores optional human assessments or corrections of evidence,
including reviewer, timestamp, rationale, and review outcome.

Evidence review is not a prerequisite for automated processing,
assessment, or news delivery.

#### VerificationDecision

Stores the historical evidence assessments and optional human
corrections associated with a claim. It represents the state of
available evidence, not an unconditional determination of truth or falsity.

Evidence assessment states:
- Not assessed.
- Supporting evidence found.
- Independently corroborated.
- Contradictory evidence found.
- Mixed evidence.
- Insufficient evidence.

Assessment rules:
- Not assessed means no evidence assessment has been performed.
- Supporting evidence found means relevant supporting evidence exists,
  but the independent corroboration threshold has not been met.
- Independently corroborated requires at least two distinct,
  independently assessed origins by default. This threshold is configurable.
- Syndicated copies or publishers repeating the same underlying origin
  do not count as independent origins.
- Unknown or unestablished provenance must not count as an independent origin.
- Contradictory evidence found means relevant evidence challenges the claim.
- Mixed evidence means both supporting and contradictory evidence exist.
- Insufficient evidence means an assessment was performed but available
  evidence is inadequate to support a stronger assessment.
- Company-reported, third-party reported, and other attribution categories
  belong to Claim attribution, not evidence assessment.

The system may assign or update assessments automatically using
available evidence, provenance information, deterministic rules,
and AI-assisted analysis. AI confidence alone is never evidence.

Decision history must retain the previous state, resulting state,
evidence considered, system actor or optional human reviewer, timestamp,
assessment method, rationale, confidence information where applicable,
and applicable policy version.

AI confidence must remain separate from evidence-based assessment status.

New evidence may trigger automatic reassessment. Previous decisions
must remain available in the history. Routine news ingestion, event
processing, summaries, and notifications must not wait for an assessment
or human review.

### 3.5 Intelligence and AI

#### AnalysisRun
Tracks an AI-assisted or deterministic analysis operation.

#### GeneratedSummary
Stores generated summaries separately from original article content.

#### ClaimExtraction
Records claim extraction results and their originating analysis.

#### RankingResult
Stores ranking values and explanations for relevance and significance.

AI-generated records must retain provider and model metadata where
applicable.

AI failures must not corrupt original source records.

### 3.6 Alerts and Notifications

#### Alert

Represents an application-generated notification event associated
with a monitored event.

Expected attributes:
- Unique identifier.
- Optional Event reference; system and operational alerts may have no associated event.
- Alert category.
- Trigger reason.
- Summary.
- Significance assessment.
- Triggering article references where applicable.
- Stable idempotency key.
- Created timestamp.

Alert categories:
- New event.
- Meaningful event development.
- Significant contradiction or correction.
- System or operational alert.

Rules:
- A new relevant event may generate an initial alert.
- Routine additional coverage of an existing event must not generate
  repetitive alerts.
- A meaningful development may generate a new alert.
- Alert idempotency keys identify one logical notification event and must remain stable across duplicate processing and retries.
- A genuinely new meaningful development must be distinguishable from an earlier alert for the same event.
- Duplicate processing and retries must not create duplicate alerts.
- All relevant articles remain accessible even when no alert is generated.
- Alert generation must not require human approval.

#### OutboxMessage

Represents a durable, provider-specific notification dispatch intent
created transactionally with the corresponding business operation.

Expected attributes:
- Unique UUID.
- NotificationDelivery reference.
- Message type.
- Unique idempotency key.
- Safe structured payload or references to persisted data.
- Creation and next-attempt timestamps.
- Processing status and attempt count.
- Lease token and lease expiration where claimed.
- Completion timestamp where applicable.
- Safe last-error information where applicable.

Outbox processing must use short claim and completion transactions.
External provider requests must run outside database transactions.
Uncertain delivery outcomes must be preserved for reconciliation.

Idempotency rules:
- Each OutboxMessage must have a unique idempotency key for its delivery intent.
- Retrying or recovering an existing delivery must reuse its existing OutboxMessage and idempotency key.
- A retry must not create a new OutboxMessage for the same delivery intent.
- Each NotificationDelivery must be unique for its Alert, provider, and destination combination.
- Each NotificationAttempt represents one actual provider request attempt and retains its own outcome and timestamp.
- Alert idempotency, delivery uniqueness, and outbox idempotency have separate scopes and must not be treated as interchangeable.
- Provider-side exactly-once delivery must not be assumed unless the provider explicitly guarantees it.

#### NotificationDelivery

Tracks the delivery of one logical alert to a specific provider and destination.

Expected attributes:
- Unique identifier.
- Alert reference.
- Provider identifier.
- Non-secret destination or recipient reference.
- Delivery status.
- Provider message identifier, when available.
- Creation and update timestamps.
- Safe error information, where applicable.

Rules:
- Each delivery record represents one alert-provider-destination combination.
- Provider credentials and secrets must never be stored in the delivery record.
- Delivery status must distinguish pending, processing, confirmed success, confirmed failure, and uncertain outcomes.
- Provider-specific response metadata must be stored safely and must not expose credentials.

#### NotificationAttempt

Records individual delivery attempts, outcomes, timestamps,
and retry information.

Delivery state must distinguish confirmed success, confirmed failure,
and uncertain outcomes where supported by the provider.

### 3.7 Background Processing and Audit

#### BackgroundJob

Represents a durable scheduled or manually initiated unit of work.

Expected attributes:
- Unique UUID.
- Job type.
- Job status.
- Safe structured payload or references to persisted data.
- Creation timestamp.
- Scheduled and next-available timestamps.
- Current worker identifier, where claimed.
- Unique lease token, where claimed.
- Lease expiration timestamp, where claimed.
- Attempt count and configured maximum attempts.
- Optional idempotency key and deterministic request fingerprint.
- Completion timestamp, where applicable.
- Safe last-error information, where applicable.
- Correlation identifier, where applicable.

Job status values:
- Pending (`pending`).
- Running (`running`).
- Retry scheduled (`retry_scheduled`).
- Succeeded (`succeeded`).
- Failed (`failed`).
- Cancelled (`cancelled`).

Recovery disposition values are `none`, `safe_retry`, `reconcile`, and
`manual_intervention`. `none` means recovery safety has not been classified;
unknown expired work defaults to reconciliation. Only explicitly `safe_retry`
jobs may be automatically retried after lease expiry. These describe recovery
handling separately from job status. Attempt outcomes are `running`, `succeeded`,
`retryable_failure`, `permanent_failure`, `lease_expired`, `cancelled`,
and `reconciliation_required`.

`safe_retry` is currently a domain-level disposition. The Milestone 3 ORM
constraint and migration do not yet permit its persisted value. A later
Milestone 4 migration must update the `background_jobs` recovery-disposition
check constraint to include `safe_retry` (using an SQLite-compatible table
batch/rebuild and the equivalent PostgreSQL constraint alteration), and the
ORM constraint must be updated in the same step. The historical Milestone 3
migration must remain unchanged.

When a lease expires without a cancellation request, `safe_retry` schedules
another attempt while attempts remain; an exhausted job becomes `failed` and
its attempt outcome is `lease_expired`. `none` is treated as unknown and
becomes `reconcile`; `reconcile` remains `reconcile`; and
`manual_intervention` remains distinct. These three non-safe cases produce a
`failed` job and a `reconciliation_required` attempt outcome, with the job
disposition and attempt retry decision preserving which handling was chosen
(`unclassified_reconcile`, `reconcile`, or `manual_intervention`).
An outstanding cancellation request overrides `safe_retry`: the job becomes
`failed` with `reconcile`, and the attempt becomes
`reconciliation_required`, because an expired worker may have completed an
external side effect before disappearing. A retryable failure reported while
cancellation is still outstanding follows the same job and attempt outcomes;
it is not treated as cancellation acknowledgement and is not scheduled again.

Enqueue idempotency is scoped by `(job_type, idempotency_key)`. A matching
fingerprint returns the existing job without changing its state or data;
a different fingerprint is a conflict. The unique constraint protects
concurrent duplicate enqueues. Fingerprints use canonical JSON over payload,
maximum attempts, and the requested scheduled time, then SHA-256. An omitted
schedule is represented as `null` in the fingerprint even though the stored
job receives its enqueue-time default. Explicit schedule timestamps must be
timezone-aware and are normalized to UTC. Recurring requests use distinct
keys for each occurrence.

Job payloads use safe JSON objects, arrays, and finite scalar values. They
must not contain secret values. Callers may use a typed configuration
reference that stores only a `TECHPULSE_...` setting name; the enqueue layer
does not resolve the referenced value. Payload validation rejects unsupported
Python types, credential-bearing field names, and common credential formats
without echoing rejected values. Callers remain responsible for ensuring
ordinary text values are not secrets.

Rules:
- Job claiming must be atomic.
- A worker must claim a job using a unique lease token and expiration.
- A worker may update a claimed job only while its lease token remains valid.
- An expired worker must not overwrite the result of a newer worker claim.
- Expired leases must make eligible jobs recoverable.
- Retries must be bounded and use a configured retry policy.
- Permanent failures must not be retried indefinitely.
- Job state transitions and attempt history must remain persistent.
- Job payloads must not contain secrets.

#### JobAttempt

Records each individual execution attempt for a BackgroundJob.

Expected attributes:
- Unique UUID.
- BackgroundJob reference.
- Attempt number.
- Worker identifier.
- Lease token associated with the attempt.
- Start timestamp.
- End timestamp, where applicable.
- Attempt outcome.
- Safe error classification and message, where applicable.
- Retry decision and next-attempt timestamp, where applicable.

Each attempt must remain historically distinguishable. Retrying a job creates a new JobAttempt rather than overwriting an earlier attempt.

#### WorkerHeartbeat

Tracks worker identity, last-seen time, and health information.

Expected attributes:
- Unique UUID.
- Stable worker identifier.
- Worker process or instance identifier.
- Host identifier, where appropriate.
- Started timestamp.
- Last heartbeat timestamp.
- Worker status.
- Current job reference, where applicable.
- Safe runtime and version metadata.

Heartbeats support monitoring and stale-worker detection. A heartbeat alone does not establish ownership of a job; the job lease token remains authoritative.

#### AuditLog

Records significant human and automated application actions.

Expected attributes:
- Unique UUID.
- Actor type: Human or System.
- Actor identifier, where applicable.
- Action name.
- Target entity type.
- Target entity UUID.
- UTC timestamp.
- Previous and resulting values, or a safe change summary.
- Reason or explanation, where applicable.
- Correlation identifier or background job identifier, where applicable.

Audit records must not contain passwords, API keys, access tokens,
or unnecessary sensitive information.

Routine polling, HTTP requests, and debug messages belong in
operational logs rather than the permanent audit trail.

Audit records are append-only from the application's perspective.

## 4. Relationship Summary

| Relationship | Cardinality |
|---|---|
| Company to CompanyAlias | One-to-many |
| Company to CompanyDomain | One-to-many |
| Company to CompanyRelationship | One-to-many |
| Publisher to Source | One-to-many |
| Publisher to PublisherRelationship | One-to-many in either relationship role |
| Publisher to Article | One-to-many |
| Article to Source | Many-to-many through ArticleSource |
| Article to Origin | Many-to-many |
| Article to Event | Unrestricted many-to-many |
| Event to Event | Directed relationships through EventRelationship |
| Article to Company | Many-to-many through ArticleCompanyMatch |
| Article to Claim | One-to-many |
| Claim to Claim | Directed or symmetric relationships through ClaimRelationship |
| Claim to Evidence | One-to-many |
| Claim to VerificationDecision | One-to-many |
| Evidence to EvidenceReview | One-to-many |
| Event to Alert | One-to-many |
| Alert to NotificationDelivery | One-to-many |
| NotificationDelivery to OutboxMessage | One-to-one |
| NotificationDelivery to NotificationAttempt | One-to-many |
| BackgroundJob to JobAttempt | One-to-many |
| WorkerHeartbeat to BackgroundJob | Many-to-one, optional |

JobAttempt records belong to one BackgroundJob and remain independently
identifiable. Job UUID and attempt UUID values are generated as UUIDv4 by
the application. Each attempt has a required foreign key to its job with
restricted deletion, and `(job_id, attempt_number)` is unique. The attempt
outcome is stored independently from the current job status.

## 5. Data Integrity Requirements

### 5.1 Identifiers and Relationships

- Every persistent entity must use a UUIDv4 primary key generated by the application.
- Use portable UUID database types for SQLite and PostgreSQL compatibility.
- Enforce foreign key relationships for all required entity associations.
- Configure SQLite foreign-key enforcement on every database connection.
- Use explicit nullability for unknown or unavailable information.
- Add appropriate indexes for foreign keys, frequently filtered fields,
  timestamps, lifecycle states, and worker scheduling queries.
- Prevent duplicate association records through database uniqueness constraints.
- Enforce uniqueness for normalized company identities and applicable
  canonical article identifiers.
- Enforce composite uniqueness wherever the logical identity of a relationship
  depends on multiple fields.
- Enforce unique `(job_type, idempotency_key)`, unique
  `(job_id, attempt_number)`, and unique nullable lease tokens.
- Validate job status, recovery disposition, attempt outcome, nonempty job
  type/key, `job_type` length at most 120, idempotency-key length at most 255,
  positive `max_attempts`, and `0 <= attempt_count <= max_attempts`.

### 5.2 Notification and Idempotency Constraints

- Alert idempotency keys must uniquely identify logical notification events.
- OutboxMessage idempotency keys must be unique.
- Enforce one NotificationDelivery per Alert, provider, and destination reference.
- Enforce the documented one-to-one relationship between NotificationDelivery
  and OutboxMessage.
- NotificationAttempt records must preserve individual provider request attempts.
- Retrying a delivery must reuse its existing OutboxMessage and idempotency key.
- Use atomic state transitions to prevent duplicate processing.
- Do not assume exactly-once delivery from external notification providers.

### 5.3 Worker Concurrency Constraints

- Job claiming must use an atomic database operation.
- Each active job claim must have a worker identifier, unique lease token,
  and lease expiration timestamp.
- State-changing operations must verify the current lease token.
- A stale worker must not overwrite a newer worker's job state.
- Job attempts must remain independently identifiable and historically preserved.
- Worker heartbeat information must not replace job lease ownership checks.
- Use bounded retries and explicit recovery rules for expired leases.

### 5.4 Transaction Boundaries

- Application services own transaction boundaries.
- Repositories must not independently commit or roll back transactions.
- Related database changes must be committed atomically.
- Required business changes, audit records, NotificationDelivery records,
  and OutboxMessage intents must be committed in the same transaction.
- External network requests, AI inference, feed retrieval, and notification
  provider calls must occur outside database transactions.
- Failed transactions must roll back all related database changes.
- Transaction retries must repeat the complete database unit of work only
  after rollback and must not blindly repeat external side effects.

### 5.5 History and Data Preservation

- Avoid destructive cascades that erase evidence, verification decisions,
  audit history, notification attempts, or job execution history.
- Use explicit lifecycle states and documented deletion policies.
- Preserve original discovered URLs, publisher-declared canonical URLs,
  and final response URLs separately when available.
- Store normalized canonical URLs separately from their original URL values.
- Preserve source content and generated analysis separately.
- Use UTC timestamps for persisted event times.
- Keep audit and verification histories append-only from the application's
  perspective.
- Apply retention and archival rules without silently destroying permissible
  provenance or historical references.
## 6. Lifecycle and History

Articles may be discovered, retrieved, processed, reviewed, or marked
unavailable.

Events may be created, updated, merged through an explicit workflow,
or archived.

Claims may be extracted, edited, reviewed, or superseded while
preserving their source relationship.

Evidence reviews and verification decisions must preserve historical
records rather than silently overwriting previous assessments.

Background jobs must retain execution history across retries.

## 7. Initial Database Scope

Phase 1 should establish the database foundation, migration infrastructure,
and minimum durable job execution entities and claim/lease primitives.

Phase 2 should introduce the entities required for:
- Company management.
- Publisher, origin, and source management.
- Publisher relationship management (PublisherRelationship).
- Article-source discovery associations (ArticleSource).
- Article ingestion.
- Article deduplication.
- Automated ingestion execution using the Phase 1 job foundation.

Phase 3 should introduce:
- Article-company matching.
- Event and article associations.
- Event lifecycle and relationship history.

Later phases should introduce:
- Claims and evidence.
- Evidence reviews and verification decisions.
- AI analysis and ranking.
- Alerts, notification delivery, and the transactional outbox.
- Phase 6 worker operational visibility, monitoring, and complete recovery
  operations, extending the Phase 1 job foundation.

This phased approach avoids implementing unused tables prematurely.

## 8. Database Technology Constraints

- Every persistent entity uses a UUIDv4 primary key.
- UUIDs are generated in the application using Python's standard
  `uuid.uuid4()` implementation.
- SQLAlchemy's portable `Uuid` type provides database mapping for SQLite
  and PostgreSQL.
- Association entities use UUID primary keys and appropriate composite
  uniqueness constraints.
- Foreign-key relationships use UUID identifiers.
- SQLAlchemy 2.x is the persistence layer.
- Alembic manages schema migrations.
- SQLite is the default local database.
- PostgreSQL is an optional deployment target.
- Domain logic must not depend on SQLAlchemy models.
- Database sessions must have explicit ownership and lifecycle.
- Database migrations must be explicit and reviewable.
- Both database targets must be tested for supported functionality.

### Article Deduplication Conflict Handling

Article identity must be determined using multiple signals:

- An exact normalized canonical URL match is a strong duplicate signal.
  Reuse the existing Article identity.
- Rediscovery through another Source updates or creates the corresponding
  ArticleSource association rather than creating another Article.
- An identical extracted-content hash creates a duplicate candidate that
  must be checked against URL, publisher, publication context, and provenance.
- Similar titles, dates, or content create review candidates only.
- Ambiguous matches remain separate pending optional human review. Do not
  automatically merge records based only on similarity.
- Syndicated or republished content with a distinct publisher and publication
  URL remains a separate Article record.
- Associate republished articles with their known original Origin through
  ArticleOrigin. Preserve unknown provenance as unknown.
- Preserve publisher identity, source associations, original URLs, and
  origin relationships when duplicate records are resolved.

A duplicate Article and a syndicated publication are not interchangeable
concepts. Deduplication must not erase distinct publication provenance.
## 9. Data Retention and Archival Policy

TechPulse uses a hybrid retention policy defined in
[ADR-008](decisions/ADR-008-data-retention.md).

### Default Retention Periods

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

These periods are configurable defaults, not permission to retain
content contrary to publisher terms, licensing restrictions, or
applicable law.

### Retention Rules

- Retention settings must be centralized and configurable.
- Original article content retention may vary by source.
- Publisher restrictions and legal requirements take precedence.
- Article metadata, URLs, provenance, and content hashes should remain
  available when original content expires, where legally permitted.
- Content expiration or removal must be recorded rather than silently
  deleting historical references.
- A source becoming unavailable must not cause its research history
  to be deleted.
- Structured research records and their relationships must not be
  removed by routine operational cleanup.
- Source excerpts remain subject to applicable content-retention
  restrictions.

### Cleanup Safety

Scheduled cleanup runs through the background worker and must support
dry runs, retry-safe execution, execution history, and failure reporting.

Cleanup must preserve references from retained research records.
Destructive cleanup must not proceed when required safety checks fail.

### Backup Retention

Maintain a configurable 30-day rolling backup window by default.
Do not remove the last known usable backup before a replacement has
been created and verified. Backup and restore procedures must be tested.

## 10. Open Design Items

### Accepted conceptual decisions

The entity boundaries and business rules in this model are accepted
conceptually, including publisher/source/origin separation; article, event,
and claim separation; provenance-aware evidence; optional human review;
UUIDv4 identifiers; SQLite as the default and PostgreSQL as an intended
first-release target; worker leases; transactional outbox; audit history;
and retention policy. PostgreSQL compatibility remains unvalidated until
the required tests pass.

### Implementation details for the relevant phases

The following details do not reopen the accepted conceptual model. They
must be specified in migrations and verified by tests during implementation:

- Exact foreign-key nullability, deletion behavior, indexes, check
  constraints, and uniqueness scopes for each entity and association.
- Portable storage and validation of status and relationship values,
  structured payloads, timestamps, and normalized identities across SQLite
  and PostgreSQL.
- Atomic job claim and lease-token update expressions, expiry/reclaim rules,
  attempt numbering, and stale-worker rejection.
- Alert, delivery, outbox, and destination uniqueness constraints and
  provider-specific uncertain-delivery reconciliation.
- Historical representation of event/article association changes,
  provenance corrections, and the relationship between EvidenceReview and
  VerificationDecision.
- Retention-safe deletion and archival behavior for referenced research,
  audit, job, and notification history.

Any implementation finding that would change an accepted entity boundary
or business rule must be raised for review rather than silently decided.
## 11. Review Conditions

Review this model when requirements, provenance rules, database
constraints, operational needs, or implementation findings materially
change the approved design.

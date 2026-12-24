# ADR-010: Database Transactions and Concurrency

- Status: Accepted
- Date: 2026-12-09

## Context

TechPulse uses SQLite by default and supports PostgreSQL for server
deployments. The Streamlit dashboard and background worker operate
as independent processes and may access the same database concurrently.

Transactions must preserve consistency across related records,
prevent duplicate processing, and support recovery after interruptions.

ADR-002 establishes the database strategy and basic transaction rules.
ADR-006 establishes persistent job execution and worker coordination.
This decision specifies their transaction and concurrency behavior.

## Decision

### Transaction Ownership

Application services own transaction boundaries.

- Each unit of work uses its own SQLAlchemy session.
- Sessions must not be shared between threads, concurrent tasks,
  or independent processes.
- Sessions must be closed after the unit of work.
- Repositories must not independently commit or roll back transactions.
- Application services define the atomic business operation.
- Failed operations must roll back all changes in their transaction.

Domain logic must remain independent of SQLAlchemy sessions
and database-specific transaction behavior.

### Transaction Scope

Transactions must be short and explicit.

A transaction may include related database operations such as:

- Creating or updating business records.
- Creating corresponding audit records.
- Creating notification delivery records and outbox messages.
- Updating job state and execution history.

External network requests, AI inference, feed retrieval, and
notification-provider calls must not run while a database transaction
is held open.

Operations requiring external work must use separate transactions
and persistent intermediate states.

### Atomicity and Audit Records

Business changes and their corresponding audit records must be
committed atomically where both are required.

If the business operation fails, its audit record must not falsely
indicate that the operation succeeded.

Audit records remain append-only from the application's perspective,
as defined in ADR-009.

### SQLite Concurrency

SQLite remains the default local database.

The application must:

- Enable WAL journal mode where supported.
- Enable foreign-key enforcement on every connection.
- Configure a bounded busy timeout.
- Keep write transactions short.
- Use database constraints and atomic conditional updates
  for critical state transitions.
- Retry eligible transient lock failures using bounded backoff.

WAL improves reader/writer concurrency but does not permit
multiple simultaneous SQLite writers.

SQLite job claiming must use atomic conditional updates and verify
the affected row count. It must not depend on PostgreSQL-specific
locking features.

The SQLite database should reside on a supported local filesystem.
Network filesystem deployments require separate validation.

### PostgreSQL Concurrency

PostgreSQL is supported for server deployments.

- Use PostgreSQL's normal transactional isolation behavior
  as the initial default.
- Use row-level locking for critical shared records.
- Use SELECT FOR UPDATE SKIP LOCKED when multiple workers
  claim independent pending jobs or outbox messages.
- Use database uniqueness constraints to prevent duplicate
  logical records and processing intents.
- Use stronger isolation only when a demonstrated invariant
  requires it.

Database-specific implementations must remain behind persistence
and application service boundaries.

### Worker Job Claiming and Leases

Job claiming must be atomic.

A worker claim must record:

- Claiming worker identity.
- A unique lease token.
- Lease expiration timestamp.
- Relevant attempt information.

A worker must verify that its lease token is still current
before completing or changing the state of a claimed job.

Expired leases may be reclaimed according to ADR-006 recovery rules.

A stale worker must not overwrite the result of a newer claim.

Claiming, lease renewal, completion, and failure transitions
must use short transactions.

### Transactional Outbox

External notification dispatch must use a transactional outbox.

When a business operation creates a notification intent,
the relevant business change, audit record where required,
notification delivery record, and outbox message must be committed
in the same database transaction.

An OutboxMessage represents a durable, provider-specific dispatch intent.

It must include:

- Unique UUID.
- Notification delivery reference.
- Message type.
- Stable unique idempotency key.
- Safe structured payload or references to persisted data.
- Creation timestamp.
- Availability or next-attempt timestamp.
- Processing status.
- Attempt count.
- Lease token and lease expiration where claimed.
- Completion timestamp where applicable.
- Safe last-error information where applicable.

The outbox dispatcher must:

1. Claim eligible messages atomically.
2. Commit the claim and lease.
3. Perform the external request outside the transaction.
4. Persist the outcome in a new short transaction.
5. Retry eligible transient failures according to bounded policy.
6. Reconcile uncertain delivery outcomes where possible.

The outbox message and notification delivery record must remain
available for operational investigation.

### Delivery Semantics and Idempotency

Database transactions cannot guarantee exactly-once delivery
to an external provider.

TechPulse must therefore use idempotency keys wherever supported
by the provider.

When a provider does not support idempotency, uncertain outcomes
must be recorded and reconciled rather than blindly retried.

The system must distinguish:

- Confirmed successful delivery.
- Confirmed failed delivery.
- Uncertain delivery outcome.
- Retry scheduled.
- Requires reconciliation or manual intervention.

Duplicate prevention must use stable identifiers, uniqueness
constraints, and provider capabilities where available.

### Retry Policy

Retry only failures classified as transient.

- Retries must be bounded.
- Backoff must include jitter.
- Retry attempts must be observable.
- A transaction retry must repeat the complete database unit
  of work after rollback.
- External side effects must not be repeated blindly.
- Permanent failures must be surfaced without endless retries.

### Testing

Tests must cover:

- Rollback of partially completed multi-record operations.
- Concurrent SQLite readers and writers.
- SQLite lock timeout and retry behavior.
- Concurrent PostgreSQL job claiming.
- Lease expiration and stale-worker protection.
- Duplicate outbox processing attempts.
- Worker interruption during dispatch.
- Uncertain provider delivery outcomes.
- Atomic creation of business state, audit records,
  notification delivery records, and outbox messages.
- SQLite and PostgreSQL behavioral compatibility.

## Consequences

### Positive

- Transaction ownership is explicit.
- Dashboard and worker processes can coordinate safely.
- Notification intents survive process interruption.
- Duplicate processing risks are reduced.
- Stale worker claims are less likely to corrupt current state.
- Database behavior can be tested across both supported engines.

### Trade-offs

- The outbox introduces additional persistence and recovery logic.
- SQLite remains limited to one active writer.
- PostgreSQL requires database-specific job-claiming behavior.
- External delivery can still have uncertain outcomes.
- Concurrency and failure recovery require dedicated tests.

## Alternatives Considered

### Network Calls Inside Database Transactions

Rejected because slow or unavailable external services would
hold database locks and transactions open.

### In-Memory Notification Queue

Rejected because pending notification work could be lost
during process or machine interruption.

### Exactly-Once External Delivery

Rejected as a universal guarantee because database commits
and external provider delivery cannot generally participate
in one atomic transaction.

### One Concurrency Strategy for Both Databases

Rejected because SQLite and PostgreSQL have materially different
locking and write-concurrency capabilities.

## Review Conditions

Reconsider this decision if measured workload, provider capabilities,
multi-worker deployment, or database operational requirements
materially change the transaction and concurrency design.
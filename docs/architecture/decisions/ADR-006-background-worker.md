# ADR-006: Background Worker and Job Execution

- **Status:** Accepted
- **Date:** 2026-12-09
- **Decision owners:** TechPulse project

## Context

TechPulse must periodically discover, ingest, process, and evaluate news
independently of dashboard activity.

Streamlit is an interactive presentation layer and must not be responsible
for reliable background scheduling or long-running processing.

Background work must survive dashboard restarts and recover safely
after worker interruptions.

## Decision

### Separate Worker Process

Background execution will run in a dedicated worker process.

The dashboard and worker will use the same application services and
persistent database, but will have independent process lifecycles.

Closing or restarting the dashboard must not stop background processing.

The worker must not depend on an active browser session.

### Persistent Job Management

Job execution state must be persisted.

The job system must record:

- Job type and parameters.
- Scheduled or requested execution time.
- Current execution status.
- Attempt count.
- Start and completion timestamps.
- Last heartbeat where applicable.
- Error category and safe diagnostic details.
- Result or output references.
- Retry eligibility and next retry time.

Job history must remain available for operational review.

### Job Lifecycle

The initial job lifecycle will support:

- Pending.
- Running.
- Succeeded.
- Failed.
- Retry scheduled.
- Cancelled.

State transitions must be validated by application logic.

### Idempotency and Concurrency

Jobs must use stable identifiers or idempotency keys where duplicate
execution could create duplicate records or side effects.

The worker must use safe job-claiming and concurrency controls.

Concurrent workers must not execute the same exclusive job simultaneously.

Database transactions and uniqueness constraints must protect critical
state transitions.

### Heartbeats and Recovery

Running jobs must periodically update their heartbeat.

The system must detect stale executions using configurable thresholds.

Recovery must distinguish between:

- Jobs that can safely be retried.
- Jobs that require reconciliation.
- Jobs that require manual intervention.

A worker restart must not silently mark unfinished work as successful.

### Retry Policy

Transient failures may be retried using bounded retries and configurable
backoff.

Permanent failures must not be retried indefinitely.

Retry decisions and failure history must be recorded.

External notifications and other non-idempotent operations require
special handling to avoid duplicate side effects.
Notification dispatch must use the transactional outbox defined
in ADR-010. The notification intent must be persisted atomically
with the corresponding business operation.

### Scheduling

Scheduling must be configurable.

Initial scheduled operations may include:

- Feed discovery and ingestion.
- Search-based discovery when enabled.
- Article processing.
- Evidence collection.
- Research updates.
- Event grouping and update detection.
- Notification generation and delivery.

Scheduling must not depend on dashboard page refreshes or user activity.

### Event-Based Notification Policy

Notifications must be organized around monitored events rather than
individual article arrivals.

The system must:

- Generate an initial notification when a new relevant event is detected.
- Retain additional articles about the same event without sending
  repetitive routine notifications.
- Generate another notification when an article introduces a meaningful
  development to an existing event.
- Notify about significant contradictions or corrections when relevant.
- Preserve all collected articles and event updates in the dashboard,
  whether or not they trigger a notification.

Meaningful developments may include a confirmed announcement, major
decision, product launch, significant change in reported figures, or
material correction.

The significance threshold must be configurable and based on explainable
criteria such as event relevance, development type, and new information.

Every alert must have a stable idempotency key so retries and repeated
processing do not create duplicate notifications.

Notification generation and delivery must not depend on human approval
of routine articles or automated evidence assessments.

### Graceful Shutdown

The worker must handle shutdown requests.

It should stop claiming new jobs, finish or safely release current work,
and preserve enough state for recovery.

Long-running operations must have appropriate timeouts.

### Failure Isolation

A failed job must not terminate unrelated job processing.

Errors must be logged with correlation identifiers and safe diagnostic
information.

Operational failures must be visible in the dashboard.

## Consequences

### Positive

- Background processing continues independently of dashboard usage.
- Job history and failures are auditable.
- Restart recovery is explicit.
- Duplicate execution risks are reduced.
- Operational health becomes observable.

### Trade-offs

- Persistent job coordination introduces database complexity.
- Concurrency and recovery require dedicated tests.
- Scheduling, retries, and notification delivery require careful
  idempotency design.

## Alternatives Considered

### Dashboard-Triggered Background Tasks

Rejected because processing would depend on dashboard availability
and user interaction.

### In-Memory Job Queue Only

Rejected because queued work and execution state would be lost
during process restarts.

### Microservice-Based Worker Infrastructure

Deferred because a separate worker process within the modular monolith
is sufficient for the initial deployment model.

## Review Conditions

Reconsider this decision if measured workload, concurrency, or deployment
requirements justify a dedicated external queue or distributed worker system.

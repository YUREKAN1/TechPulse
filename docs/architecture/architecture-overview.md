# TechPulse — Architecture Overview

- **Status:** Proposed architecture
- **Date:** 2026-12-09

## 1. Purpose

This document describes the high-level architecture of TechPulse,
a company-focused news intelligence and evidence research platform.

The system uses a Python modular monolith with independently
running dashboard and background worker processes.

## 2. Architectural Style

TechPulse follows a layered modular monolith architecture.

The main logical layers are:

1. **Domain:** Business entities, rules, and domain-level validation.
2. **Application:** Use cases, workflows, and orchestration.
3. **Infrastructure:** Database repositories, external integrations,
   provider adapters, and technical implementations.
4. **Presentation:** Streamlit dashboard and user interaction.

Domain logic must not depend on Streamlit, database implementations,
or external provider SDKs.

Application services coordinate business workflows without depending
on presentation-layer details.

## 3. Runtime Components

### 3.1 Dashboard Process

The Streamlit dashboard provides the user interface.

Responsibilities include:

- Company and source management.
- News and event exploration.
- Research workspace.
- Evidence review and verification decisions.
- Intelligence summaries.
- Alert history.
- Worker and system health visibility.
- Application settings.

The dashboard must call application services rather than
performing direct database operations.

It must not own scheduled background processing.

### 3.2 Background Worker Process

The worker runs independently of the dashboard.

Responsibilities include:

- Scheduled feed ingestion.
- Search-based discovery when configured.
- Article processing and deduplication.
- Company relevance matching.
- Event clustering.
- AI-assisted analysis when enabled.
- Evidence collection.
- Notification delivery.
- Job execution history and recovery.

The worker must use application services and the same persistence
boundaries as the dashboard.

It must continue operating when the dashboard is closed.

### 3.3 Application Services

Application services implement user and worker workflows.

Examples include:

- Company management.
- Source management.
- Article ingestion.
- Event management.
- Claim extraction.
- Evidence management.
- Verification review.
- Intelligence generation.
- Alert delivery.
- Job management.

They coordinate domain rules and infrastructure interfaces.

### 3.4 Domain Layer

The domain layer represents core business concepts and rules.

Initial domain concepts include:

- Company.
- Publisher.
- Origin.
- Source.
- Article.
- Event.
- Claim.
- Evidence.
- Verification decision.
- Alert.
- Background job.

Domain logic must remain independent of database and UI frameworks.

### 3.5 Infrastructure Layer

Infrastructure implements technical interfaces required by application
services.

It includes:

- SQLAlchemy persistence adapters.
- SQLite and PostgreSQL database support.
- Alembic migrations.
- RSS and Atom ingestion adapters.
- Article retrieval and extraction.
- Search provider adapters.
- AI provider adapters.
- Telegram notification adapter.
- Logging and operational integrations.

External provider implementations must remain replaceable.

## 4. Persistence Architecture

SQLite is the default database for local installations.

PostgreSQL is an intended first-release deployment target alongside SQLite.
Compatibility must not be described as validated until the supported
behavior has passed PostgreSQL compatibility tests.

SQLAlchemy 2.x provides database access, and Alembic manages schema
migrations.

Both dashboard and worker use controlled application persistence
services.

Database sessions and transactions must have explicit lifecycle
and ownership.

The application must not silently modify database schemas at startup.

## 5. External Integration Boundaries

### News Sources

TechPulse can collect information from:

- RSS and Atom feeds.
- Official company newsrooms.
- Permitted public web pages.
- An evaluated search provider.
- Manually submitted URLs.

External content must retain source attribution and provenance.

### AI Providers

AI is optional.

Ollama and hosted providers will be integrated through replaceable
adapters.

AI may assist with analysis, but it cannot independently approve
factual verification decisions.

### Notifications

Telegram is the first optional notification integration.

Notification delivery must be tracked persistently and must support
retry and duplicate-prevention controls.

No automatic social media publishing is permitted.

## 6. Core Information Flow

### 6.1 News Discovery and Ingestion

1. The worker claims an eligible background job.
2. An ingestion adapter retrieves permitted source information.
3. Article metadata and content are extracted where permitted.
4. URLs and content signals are normalized for deduplication.
5. Publisher and origin provenance are recorded.
6. Articles are persisted.
7. Company relevance and event grouping workflows are executed.

### 6.2 Research and Evidence

1. Articles are associated with relevant events.
2. Claims are extracted or entered for review.
3. Evidence is collected and linked to individual claims.
4. Supporting, contradicting, and contextual relationships are recorded.
5. Provenance and source independence are assessed.
6. Evidence assessment may run automatically; human review is optional
   quality control and corrections create new history.
7. Routine ingestion, event processing, and notifications do not wait
   for human approval or independent corroboration.
8. Decision history is retained.

### 6.3 Dashboard Interaction

1. The user requests information or performs an action.
2. The dashboard calls an application service.
3. Application logic validates and processes the request.
4. Repositories retrieve or persist required data.
5. The application returns a presentation-ready result.

### 6.4 Notification Delivery

1. An eligible alert is created.
2. A delivery job is persisted.
3. The worker processes the delivery.
4. The notification adapter communicates with Telegram.
5. Delivery outcome and retry information are recorded.

## 7. Security Boundaries

- Local services bind to loopback interfaces by default.
- Remote access is disabled by default.
- Secrets are supplied through environment variables or a secure
  deployment secret store.
- External URL retrieval uses SSRF protections.
- Redirect destinations and resolved IP addresses are validated.
- External content is treated as untrusted input.
- AI integrations follow least-privilege principles.
- Publisher access restrictions must be respected.
- Logs must not expose credentials or unnecessary sensitive content.

## 8. Operational Model

The dashboard and worker have independent lifecycles.

The worker uses persistent job state, controlled retries, heartbeats,
and recovery mechanisms.

Operational failures must be visible through the dashboard.

Database migrations, backups, and restore procedures are managed
as explicit operational activities.

## 9. Deployment Targets

The initial deployment targets are:

- Local Windows or Linux installation.
- Self-hosted server with explicitly configured access controls.

Docker is optional and is not a mandatory runtime dependency.

SQLite is the default local database. PostgreSQL is an intended
first-release deployment target, pending compatibility validation.

## 10. Implementation Phase Boundaries

- Phase 1 establishes the minimum durable job execution foundation.
- Phase 2 uses that foundation for automated ingestion independent of
  dashboard activity.
- Phase 3 covers explainable company relevance and automated event
  grouping. Search provider integration follows a documented public-evidence
  comparison; full intelligence ranking is in Phase 5.
- Phase 6 completes worker operational visibility and monitoring, and the
  notification delivery pipeline. It extends the earlier job foundation
  rather than duplicating it.

## 11. Architectural Constraints

The following constraints apply:

- No microservices in the initial architecture.
- No direct database queries from Streamlit presentation code.
- No background scheduling tied to browser activity.
- No mandatory AI dependency.
- No AI-only factual verification.
- No assumption that multiple publishers represent independent origins.
- No automatic social media publishing.
- No silent database schema changes.
- No default exposure of the application to external networks.

## 12. Related Architecture Decisions

- ADR-001: Modular Monolith Architecture.
- ADR-002: Database and Persistence Strategy.
- ADR-003: Ingestion and Source Provenance.
- ADR-004: Evidence Verification and Human Review.
- ADR-005: Optional AI Provider Architecture.
- ADR-006: Background Worker and Job Execution.
- ADR-007: Security and Access Control.
- ADR-008: Data Retention and Archival Policy.
- ADR-009: Audit Trail and Activity Recording.
- ADR-010: Database Transactions and Concurrency.

## 13. Review Conditions

Review this architecture when implementation findings, measured
workload, security requirements, or deployment constraints materially
change the approved design.

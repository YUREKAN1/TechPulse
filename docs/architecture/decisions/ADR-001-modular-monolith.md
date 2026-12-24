# ADR-001: Adopt a Modular Monolith Architecture

- **Status:** Accepted
- **Date:** 2026-12-09
- **Decision owners:** TechPulse project

## Context

TechPulse requires a maintainable application architecture supporting news
collection, company monitoring, evidence verification, AI-assisted research,
notifications, and a dashboard.

The project should remain straightforward to install and operate while
supporting future growth without introducing unnecessary distributed-system
complexity.

## Decision

TechPulse will use a Python modular monolith.

The application will have clearly separated layers:

1. **Domain:** Core business entities, rules, and verification policies.
2. **Application:** Use cases, orchestration, and application workflows.
3. **Infrastructure:** Database, external providers, feeds, search, and messaging.
4. **Presentation:** Streamlit dashboard and application entry points.

The dashboard and background worker will run as separate processes while
sharing the same application and domain modules.

The background worker must operate independently of the dashboard.

## Database Strategy

- SQLite is the default database for local installation.
- PostgreSQL is supported as an optional deployment database.
- SQLAlchemy 2.x provides database access.
- Alembic manages schema migrations.
- Database-specific behavior must remain isolated from domain logic.

## AI Integration

AI capabilities will be optional and replaceable through provider adapters.

Core ingestion, evidence management, deterministic verification, and
human review must remain operational when AI providers are unavailable.

## Consequences

### Positive

- Simpler deployment than a microservices architecture.
- Clear separation of responsibilities.
- Easier testing and local development.
- Independent dashboard and worker execution.
- Replaceable infrastructure integrations.

### Trade-offs

- The application shares a codebase and release lifecycle.
- Module boundaries must be enforced through code organization and tests.
- Database concurrency and worker coordination require explicit design.

## Alternatives Considered

### Microservices

Rejected for the initial release because distributed deployment and
operational complexity are not justified by the current product scope.

### Single-process application

Rejected because long-running ingestion and research jobs must not depend
on the dashboard remaining open.

## Review Conditions

Reconsider this decision if independent scaling, deployment, or ownership
requirements make separate services materially beneficial.

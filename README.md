# TechPulse

**Company-focused News Intelligence and Evidence Research Platform**

TechPulse is a Python-based platform designed to monitor selected companies, discover relevant developments, organize news into events, extract factual claims, and support evidence assessment with optional human review.

The goal is to provide a reliable research workspace rather than another automated news summarizer.

## Project Status

**Development stage:** Phase 1 foundation

The current implementation provides validated configuration and structured
logging, SQLAlchemy/Alembic persistence, durable job lifecycle operations, and
an independent worker runner. The worker requires application-supplied job
handlers. PostgreSQL is an intended first-release target, but has not yet been
integration-tested. The Streamlit dashboard, company/source management,
company news ingestion, and business-specific handlers are not implemented.
See [developer setup and operations](docs/development.md) for installation,
migrations, worker composition, and verification commands.

## Intended Product Capabilities

- Company watchlists and monitoring configuration
- Discovery through official feeds, RSS/Atom, permitted public sources, and search providers
- Article ingestion, canonical URL handling, and duplicate detection
- Event grouping and company relevance assessment
- Atomic claim extraction and evidence collection
- Supporting, contradicting, and contextual evidence relationships
- Provenance-aware evidence assessment with optional human review
- Explainable relevance and significance ranking
- Optional AI-assisted research and summarization
- Optional Telegram notifications
- Streamlit research and monitoring dashboard
- Independent background worker runner (application handler registration required)
- SQLite by default, with PostgreSQL intended as a first-release target; compatibility is not yet validated

## Core Principles

1. Evidence quality takes priority over AI confidence.
2. Articles, events, and claims are separate entities.
3. Syndicated copies do not count as independent corroboration.
4. Contradictory evidence and uncertainty must be preserved.
5. AI assists research but cannot independently approve factual claims.
6. Human review is optional quality control; routine ingestion, event processing, evidence assessment, and notifications do not wait for it or for corroboration.
7. Core functionality must remain available when AI services are disabled.
8. Publisher access restrictions and content rights must be respected.

## Architecture

TechPulse follows a modular monolith architecture with separate dashboard and worker processes.

Planned technology choices:

| Area | Technology |
|---|---|
| Language | Python 3.12 development; Python 3.11+ supported; CI matrix covers 3.11 and 3.12 |
| Dashboard | Streamlit |
| API / internal services | Modular Python services |
| ORM | SQLAlchemy 2.x |
| Migrations | Alembic |
| Default database | SQLite |
| Intended first-release database target | PostgreSQL (compatibility validation pending) |
| Testing | Pytest with coverage reporting |
| Linting and formatting | Ruff |
| Type checking | Mypy |
| Notifications | Telegram (optional) |
| AI providers | Replaceable provider adapters |

## Repository Structure

```text
TechPulse/
  .github/workflows/ci.yml
  alembic/versions/
  docs/
  src/techpulse/
    application/
    domain/
    infrastructure/database/
    presentation/
  tests/
    integration/
    migrations/
    unit/
  alembic.ini
  pyproject.toml
  README.md
```

## Security

- Localhost-only access by default.
- Secrets must be provided through environment variables.
- External URL retrieval must enforce SSRF protections.
- Untrusted source content must never be treated as executable instructions.
- AI-generated results require schema validation and source traceability.
- Verification decisions must retain an auditable history.

## Implementation Roadmap

| Phase | Scope |
|---|---|
| 0 | Repository and architecture audit, requirements traceability, and search-provider evaluation plan |
| 1 | Package/configuration foundation, persistence and migrations, CI, and minimum durable job execution foundation |
| 2 | Company, publisher, source and origin management; ingestion and deduplication using the Phase 1 job foundation |
| 3 | Search integration after documented provider comparison, explainable company relevance, and automated event grouping |
| 4 | Claim attribution, statement classification, evidence provenance and assessment, with optional human review |
| 5 | Optional AI providers, structured research assistance, and explainable intelligence ranking |
| 6 | Dashboard, worker operations and monitoring, event-based notifications, and transactional outbox delivery |
| 7 | Security, evaluation, backup/restore, deployment, and release |

PostgreSQL is an intended first-release database target alongside SQLite. It must not be described as validated until compatibility tests pass. See the [Phase 0 implementation blueprint](docs/phase0/implementation-blueprint.md) and [search-provider evaluation plan](docs/phase0/search-provider-evaluation-plan.md).

## Development

For a clean installation, environment-variable configuration, SQLite
migrations, worker startup, tests, CI checks, and current limitations, follow
the [developer documentation](docs/development.md).

## License

Apache License 2.0.

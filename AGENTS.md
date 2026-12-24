# TechPulse — Codex Engineering Instructions

## 1. Project Mission

Build TechPulse, a production-grade, company-focused News Intelligence and Monitoring Platform.

TechPulse automatically monitors trusted sources, discovers relevant company news, detects developments, groups related articles into events, assesses available evidence, generates intelligence and delivers meaningful notifications.

This is a real software product intended for public GitHub publication and local or self-hosted deployment.

## 2. Engineering Standards

- Use Python 3.12 as the development interpreter. Retain Python 3.11 as the minimum supported version; CI must validate both versions before release.
- Follow a modular monolith architecture.
- Maintain clear domain, application, infrastructure and presentation boundaries.
- Use SQLAlchemy 2.x and Alembic.
- SQLite is the default database. PostgreSQL is an intended first-release target, but must not be described as validated until compatibility tests pass.
- Use UUIDv4 identifiers for persistent entities.
- Keep the background worker independent of the dashboard.
- AI must be optional and replaceable.
- Core functionality must work without AI.
- Use type hints and meaningful documentation.
- Write maintainable, modular and testable code.
- Avoid unnecessary abstractions and premature complexity.

## 3. Source of Truth

Before implementing anything, inspect:

- README.md
- docs/phase0/
- pyproject.toml
- docs/requirements/
- docs/architecture/
- docs/architecture/decisions/
- docs/security/
- docs/deployment/

Treat accepted architecture decisions and approved requirements as authoritative. Use the Phase 0 blueprint for the agreed implementation sequence without changing accepted ADR decisions.

Do not silently override approved decisions.

If documents conflict, stop and report the conflict. Do not invent a resolution.

## 4. Project Safety

- Work only inside the current TechPulse repository.
- Never modify the old `techpulse-news-phase1` project.
- Never overwrite existing work without inspecting it.
- Never delete files or directories without explicit authorization.
- Never expose `.env` contents, API keys, tokens or credentials.
- Never commit secrets, local databases, logs or runtime data.
- Inspect the Git working tree before making modifications.
- Preserve unrelated user changes.
- Do not use destructive Git commands without explicit permission.

## 5. Development Workflow

For every task:

1. Inspect the existing implementation and relevant documentation.
2. Identify dependencies and affected components.
3. Prepare a concise implementation plan.
4. Identify risks and architectural implications.
5. Implement only the approved scope.
6. Write or update tests.
7. Run relevant tests, Ruff formatting, Ruff linting and Mypy.
8. Review the actual changes for regressions.
9. Report modified files, commands executed, results and remaining issues.

Do not claim that a feature is complete without testing it.

Do not silently skip failing tests.

## 6. Implementation Discipline

- Implement one approved phase at a time.
- Phase 1 establishes the minimum durable job execution foundation. Phase 2 ingestion uses it for independent automated execution. Phase 6 completes worker operational visibility and notification delivery; do not duplicate these responsibilities.
- Break phases into small, verifiable tasks.
- Do not start a later phase while required earlier-phase gates remain incomplete.
- Avoid placeholder implementations presented as working features.
- Avoid unnecessary dependencies.
- Do not duplicate existing functionality.
- Keep interfaces stable and document intentional changes.
- Use migrations for database schema changes.
- Do not silently modify the database schema during application startup.

## 7. Product Behaviour

- Monitor approved sources automatically.
- Routine news notifications must not wait for human approval.
- Human review is optional quality control.
- Distinguish publishers from original information origins.
- Syndicated copies must not count as independent corroboration.
- Preserve contradictory evidence and uncertainty.
- Separate claim attribution, statement classification and evidence assessment.
- AI confidence is not evidence.
- Company announcements can be reported with clear attribution without treating every company claim as independently verified.
- Group notifications by meaningful event developments.
- Never publish automatically to social media.

## 8. Reliability and Security

- Implement idempotent background processing.
- Use atomic job claiming and expiring worker leases.
- Prevent stale workers from overwriting newer job results.
- Use transactional outbox for external notification delivery.
- Keep external network requests outside database transactions.
- Implement SSRF protections and safe URL validation.
- Treat retrieved article content as untrusted input.
- Protect against prompt injection.
- Never log secrets.
- Preserve audit and verification history.
- Test failure recovery and backup restoration.

## 9. Phase Completion

A phase is complete only when:

- Its approved requirements are implemented.
- Relevant automated tests pass.
- Formatting and linting pass.
- Type checking passes where applicable.
- Documentation is updated.
- No known critical regression remains.
- The implementation has been reviewed.
- A completion report has been produced.

Wait for explicit authorization before starting the next phase.

## 10. Communication

Be precise and evidence-based.

Report assumptions, unresolved questions, risks and limitations.

Do not fabricate successful test results.

When an important design decision is required, explain the alternatives and request approval instead of silently choosing.

Prioritize correctness, security, maintainability and production reliability over implementation speed.

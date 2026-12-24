# TechPulse — Phase 0 Implementation Blueprint

- **Status:** Proposed sequence based on accepted requirements and ADRs
- **Date:** 2026-12-24
- **Scope:** Phases 0–7; documentation planning only

This blueprint maps work to the existing requirements and accepted ADRs.
It does not authorize implementation or change an accepted architecture
decision. Expected paths are planning-level examples, not a mandate to
create every listed file.

## Phase 0 — Preparation and evaluation

**Scope and tasks:** Inspect repository and Git state; inventory existing
implementation and tests; map accepted requirements and ADRs; record
inconsistencies; prepare provider evaluation criteria and decision process.

**Expected documents:** `docs/phase0/repository-audit.md`,
`docs/phase0/search-provider-evaluation-plan.md`, this blueprint, and
targeted reconciliation of the existing README, instructions, matrix,
overview, and model.

**Dependencies/order:** Complete the repository audit first; then reconcile
approved interpretations and define the provider comparison procedure.
Perform the candidate comparison using public evidence before Phase 3.

**Verification:** Check requirement/phase mappings, links, document status,
and that no provider selection is implied without a comparison.

**Security:** Do not send non-public data to providers or create paid
accounts as part of desk research. Record terms, privacy, access, and
publisher restrictions.

**Acceptance:** Audit/reuse report, consistent phase map, provider plan,
and unresolved implementation questions are documented.

**Risks/open questions:** Public documentation may not answer coverage,
duplicate quality, or reliability questions. Carry those uncertainties to
a controlled Phase 3 evaluation rather than treating them as proven.

## Phase 1 — Foundation and minimum durable jobs

**Scope and tasks:** Establish package/module boundaries; validate
configuration; build persistence/session lifecycle and Alembic setup;
establish SQLite and PostgreSQL engine paths; add the minimum persistent
job model and safe atomic claim/lease primitives; establish CI and baseline
test conventions.

**Expected components:** `pyproject.toml`; `src/techpulse/domain/`,
`application/`, and `infrastructure/` foundation; configuration/database
modules; Alembic configuration and migrations; `.github/workflows/`; unit
and database integration tests; setup documentation.

**Dependencies/order:** Phase 0 decisions → package and config → DB/session
boundaries → migrations → job persistence/claim foundation → CI gates.
Do not implement complete operator monitoring or notification delivery here.

**Verification:** Fresh SQLite migration, UUID and foreign-key behavior,
session/transaction ownership, atomic claim/lease behavior, rollback, and
CI checks. PostgreSQL is tested for implemented shared behavior, but must
not be called validated until the compatibility suite passes.

**Security:** No secrets in source; validate configuration and database
paths; keep schema changes in explicit migrations; ensure job payloads do
not contain credentials.

**Acceptance:** Reproducible development install; explicit migrations;
minimum durable job execution works; baseline CI covers supported Python
3.11 and 3.12; SQLite is usable and PostgreSQL compatibility is measured.

**Risks/open questions:** Exact retry defaults, status representation,
payload serialization, migration test matrix, and PostgreSQL service in CI
can be finalized during Phase 1 without changing accepted policy.

## Phase 2 — Management and ingestion

**Scope and tasks:** Implement companies and identity aliases/domains;
publisher, source, and origin records; feed/manual permitted URL ingestion;
article metadata/extraction; canonical URL normalization; duplicate
candidates and ArticleSource/ArticleOrigin relationships. Use Phase 1 job
execution so ingestion can run without the dashboard.

**Expected components:** Domain entities/policies and application services;
SQLAlchemy mappings/repositories and migrations; feed/retrieval/extraction
adapters; URL normalization and deduplication modules; integration and
workflow tests; source/ingestion documentation.

**Dependencies/order:** Phase 1 migrations, transaction/session boundaries,
and durable jobs → identities and source configuration → retrieval safety
→ ingestion adapters → article persistence and deduplication → scheduled
or queued execution through existing job foundation.

**Verification:** Identity/constraint unit tests; SQLite/PostgreSQL
integration tests; duplicate rediscovery, distinct syndicated publication,
unknown origin, failed retrieval, and job retry workflow tests.

**Security:** SSRF defenses on every external request and redirect; DNS/IP
checks, time/size limits, content-type checks, and publisher restrictions;
untrusted content remains data.

**Acceptance:** Required company/source operations work; routine ingestion
does not require AI or search; ingestion executes independently of
dashboard activity; rediscovery retains source provenance; ambiguous
duplicates are not automatically merged.

**Risks/open questions:** Extraction quality and retention vary by source.
Safe limits, source health states, and exact tracking parameter policy can
be chosen and tested within the accepted ADR-003 constraints.

## Phase 3 — Discovery, matching, and event grouping

**Scope and tasks:** Complete public-evidence provider comparison and
document the decision before selecting/integrating a search provider;
implement explainable company relevance and automatic event detection,
association, merge, split, and lineage. Full intelligence ranking is not
part of this phase.

**Expected components:** Search adapter behind an application port;
matching/event policies and services; event relationship/history
migrations; provider and event evaluation fixtures; integration/workflow
tests; provider decision report.

**Dependencies/order:** Phase 2 article/source data → provider comparison
and decision → deterministic matching baseline → event candidate/grouping
logic → high-confidence automation → reversible merge/split history.

**Verification:** Compare provider behavior against documented criteria;
evaluate relevance/grouping quality; test ambiguous relationships, merge
and split reversibility, lineage, duplicate associations, and provenance.

**Security:** Respect provider terms/rates; validate provider results and
URLs; preserve source provenance; keep external content untrusted.

**Acceptance:** Explainable matching and automated high-confidence event
operations work; ambiguous cases remain separate; history permits review
and reversal; provider is selected only by recorded comparison.

**Risks/open questions:** Provider coverage, event thresholds, and
evaluation datasets remain empirical. Record thresholds and policy versions
with results; do not infer provider quality from marketing claims.

## Phase 4 — Claims, evidence, and optional review

**Scope and tasks:** Add selective atomic claim records, attribution,
statement classification, claim relationships, evidence provenance and
relationships, assessment history, and optional human corrections.

**Expected components:** Claim/evidence domain and application services;
persistence mappings/migrations; evidence collection ports; optional
review workflows; audit integration; tests and evidence policy docs.

**Dependencies/order:** Phase 2 articles and Phase 3 event context → claim
representation → evidence/provenance records → assessment rules/history →
optional review/correction.

**Verification:** Test all accepted assessment states, origin threshold,
syndication, unknown provenance, contradictory evidence, reassessment,
history, and audit. Confirm ingestion/event processing/notifications do
not wait for corroboration or human approval.

**Security:** Retain excerpts only as permitted; preserve original source
references; validate structured suggestions; do not treat AI confidence as
evidence.

**Acceptance:** Attribution, statement type, and evidence assessment remain
separate; unknown origins cannot corroborate; history is append-only at the
application boundary; review is optional.

**Risks/open questions:** Exact EvidenceReview/VerificationDecision links,
assessment policy version format, and correction UI/API behavior are
implementation-level details to resolve without altering ADR-004.

## Phase 5 — AI and intelligence ranking

**Scope and tasks:** Add optional provider-neutral AI adapters, structured
output validation, source-linked summaries/extractions, and explainable
relevance/significance ranking.

**Expected components:** AI application ports and infrastructure adapters;
Pydantic schemas; AnalysisRun/GeneratedSummary/ClaimExtraction and ranking
services/persistence; evaluation and failure tests; provider configuration
documentation.

**Dependencies/order:** Phases 2–4 source/article/event/claim/evidence
interfaces → provider-neutral contracts → validation and failure handling
→ AI-disabled path → ranking policy → evaluation.

**Verification:** Invalid outputs, provider outage, retry/idempotency,
source traceability, AI-disabled core flows, ranking explanations, and
separation of evidence status from relevance.

**Security:** Prompt injection defenses, least privilege, request/time/data
limits, secret redaction, and no provider SDK leakage into domain logic.

**Acceptance:** AI can be disabled; failure does not corrupt original
records or duplicate side effects; ranking is explainable and does not
penalize unassessed claims by default.

**Risks/open questions:** Provider/model selection, evaluation corpus,
retention of prompts/results, and ranking weights require phase-specific
evidence and configuration decisions.

## Phase 6 — Dashboard, worker operations, and notifications

**Scope and tasks:** Build Streamlit interfaces over application services;
complete worker lifecycle operations, heartbeat/health visibility,
recovery/operator workflows; implement event-based alert generation and
Telegram delivery through the transactional outbox.

**Expected components:** Presentation modules; worker runtime/CLI and
operational queries; alert, delivery, attempt, and outbox services/adapters
and migrations; dashboard/worker end-to-end tests; operating runbooks.

**Dependencies/order:** Extend—not duplicate—the Phase 1 durable job and
Phase 2 ingestion foundations → worker monitoring/recovery → dashboard
queries/actions → event alert policy → atomic outbox intent → leased
dispatch and reconciliation.

**Verification:** Independent process lifecycle, heartbeats, stale leases,
bounded retries, graceful shutdown, stale-worker protection, outbox atomicity,
duplicate attempts, uncertain delivery, and end-to-end event alert flows.

**Security:** Loopback defaults; secrets through environment/secret store;
provider calls outside DB transactions; safe payloads and error recording;
no automatic social publishing.

**Acceptance:** Dashboard and worker operate independently; health and
failures are visible; new events create initial alerts and routine coverage
does not spam; retries are idempotent and uncertain delivery is preserved.

**Risks/open questions:** Telegram provider idempotency/reconciliation
capabilities, alert significance settings, and operator intervention UX
need documented decisions and tests.

## Phase 7 — Security, operations, and release

**Scope and tasks:** Complete security review, backup/restore, retention
cleanup, deployment and operations documentation, release checks, and
requirement verification.

**Expected components:** `docs/security/`, `docs/deployment/`, and
`docs/operations/`; backup/restore and retention tooling; security,
recovery, and release tests; CI/release checklist.

**Dependencies/order:** Phases 1–6 implementation → threat/security review
→ operational recovery procedures → tested backup and restore → complete
release acceptance and documentation.

**Verification:** SSRF and redirect/DNS cases; dependency/security checks;
cleanup dry-run and retry safety; backup restore; supported migration paths;
full test, lint, format, and type-check gates; requirement evidence review.

**Security:** Confirm loopback default, secret handling, file paths,
publisher restrictions, untrusted content controls, retention, and the
deferred remote access boundary.

**Acceptance:** Repeatable recovery, documented operations, complete
acceptance evidence, no critical known regressions, and PostgreSQL described
as validated only if compatibility gates pass.

**Risks/open questions:** Remote access and multi-user authentication are
deferred; Docker and additional notification providers are conditional.
Keep them out of release scope unless separately approved.

## Cross-phase gates

- Do not start implementation in a later phase while earlier required
  acceptance gates remain open.
- Each requirement must link to implementation components, tests, results,
  limitations, and review status.
- Database schema changes require explicit Alembic migrations.
- Preserve accepted ADR decisions. Raise changes through documented change
  control rather than resolving material conflicts in code.
- Phase 0 is documentation preparation. Phase 1 requires separate explicit
  authorization before implementation begins.

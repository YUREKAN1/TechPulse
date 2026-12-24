# ADR-005: Optional AI Provider Architecture

- **Status:** Accepted
- **Date:** 2026-12-09
- **Decision owners:** TechPulse project

## Context

TechPulse may use AI to assist with article analysis, claim extraction,
summarization, relevance assessment, and research.

AI providers have different APIs, capabilities, costs, availability,
and deployment requirements. The application must avoid depending
on a single provider.

## Decision

### Optional AI Architecture

AI integration will be optional.

Core ingestion, company management, article storage, evidence management,
deterministic verification, human review, and dashboard functionality
must remain operational without an AI provider.

### Provider Abstraction

AI integrations will use a common provider interface.

The initial architecture will allow:

- Ollama for locally hosted models.
- External hosted AI providers through replaceable adapters.
- Future providers without changing domain or application business rules.

Provider-specific API details must remain inside infrastructure adapters.

### Structured Outputs

AI-generated structured data must be validated before entering
application workflows.

Pydantic schemas will define expected output structures.

Invalid, incomplete, or unexpected outputs must be rejected or handled
through explicit error paths.

AI-generated outputs must retain references to the source material
used to produce them.

### Reliability

Provider integrations must support:

- Configurable request timeouts.
- Bounded retry policies.
- Rate-limit handling.
- Explicit error reporting.
- Provider availability checks where appropriate.
- Graceful behavior when a provider is unavailable.

Retries must not create duplicate application records or duplicate
external side effects.

### Untrusted Content and Prompt Injection

Article text, search results, and external documents must be treated
as untrusted input.

External content must not be allowed to override system instructions,
access secrets, execute tools without authorization, or alter application
security policies.

Provider prompts and tool permissions must follow least-privilege principles.

### AI-Assisted Operations

AI may assist with:

- Article summarization.
- Company and entity extraction.
- Atomic claim extraction.
- Evidence relationship suggestions.
- Relevance classification.
- Research gap identification.
- Impact analysis.

AI output must be treated as a suggestion until validated by the
appropriate application logic or human review.

AI confidence must never independently determine factual verification status.

### Observability

AI operations should record relevant metadata, including:

- Provider and model identifiers.
- Operation type.
- Request timestamp.
- Duration.
- Token usage when available.
- Validation outcome.
- Failure category.

Secrets, credentials, and unnecessary sensitive content must not
be written to application logs.

## Consequences

### Positive

- AI providers can be replaced independently.
- Local and hosted model options remain available.
- Core functionality does not depend on AI availability.
- Structured validation reduces malformed-output risks.
- AI activity becomes more auditable.

### Trade-offs

- Provider adapters require additional implementation and testing.
- Model outputs may vary between providers.
- Structured output validation does not guarantee factual correctness.
- Local model quality and performance depend on available hardware.

## Alternatives Considered

### Single Mandatory Hosted Provider

Rejected because it introduces cost, availability, and vendor-lock-in risks.

### AI-Only Processing

Rejected because core ingestion and verification must remain usable
without probabilistic model services.

### Direct Provider Calls Throughout the Application

Rejected because it would couple business logic to provider-specific APIs.

## Review Conditions

Reconsider this decision when provider capabilities, cost, deployment
requirements, or AI evaluation results materially change.

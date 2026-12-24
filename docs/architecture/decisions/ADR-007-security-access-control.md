# ADR-007: Security and Access Control

- **Status:** Accepted
- **Date:** 2026-12-09
- **Decision owners:** TechPulse project

## Context

TechPulse retrieves and processes content from external websites and
may connect to hosted AI providers and notification services.

External URLs, article content, provider responses, and configuration
values introduce security risks.

The initial product is intended for a single owner using a local
installation or a deliberately configured self-hosted environment.

Security controls must be established before external ingestion,
AI integrations, and remote deployment are implemented.

## Decision

### Default Network Exposure

The dashboard and local services must bind to the loopback interface
by default.

The default dashboard address will be:

`127.0.0.1`

Remote network access must not be enabled implicitly.

The first release will not provide remote access by default and will
not require authentication for a localhost-only installation.

Remote deployment is a future explicitly configured mode. It must
require appropriate authentication, HTTPS, secure proxy configuration,
and deployment-specific security review before being supported.

### Secrets and Configuration

Credentials, API keys, bot tokens, and provider secrets must be supplied
through environment variables or an appropriate deployment secret store.

Secret values must never be committed to source control.

The repository may include a `.env.example` containing placeholder
variable names, but never real credentials.

Configuration must be validated at application startup.

Logs and error messages must not expose secrets.

### Server-Side Request Forgery Protection

External URL retrieval must defend against SSRF.

The application must validate URL schemes and destinations before
making network requests.

Private, loopback, link-local, multicast, reserved, and otherwise
non-public IP destinations must be blocked for external content retrieval.

DNS resolution must be checked, and resolved addresses must be validated
to reduce DNS rebinding risks.

Redirect destinations must be validated at every redirect step.
A redirect must not bypass destination restrictions.

URL validation must account for IPv4 and IPv6 representations.

Only explicitly supported HTTP and HTTPS retrieval workflows may be used.

### Network Request Limits

External requests must use configurable connection and read timeouts.

The application must enforce response-size limits and reasonable
resource limits.

Redirect counts must be bounded.

Content types must be checked before extraction.

Network failures must be handled without exposing internal infrastructure
details to external sources.

### External Content and Prompt Injection

Article text, RSS content, search results, and external documents
must be treated as untrusted data.

External content must not be interpreted as system instructions.

AI integrations must not allow retrieved content to override application
policies, expose credentials, or authorize unintended tool execution.

AI tools must follow least-privilege principles.

### Publisher Restrictions and Content Handling

TechPulse must respect publisher access restrictions and applicable
provider terms.

It must not bypass paywalls, authentication requirements, access controls,
or technical restrictions.

The application should retain only content permitted by the relevant
source and retrieval method.

Source URLs, attribution, retrieval timestamps, and provenance must
remain traceable.

### Database and Local Data Protection

Database files, logs, backups, and runtime data must remain outside
version control.

Database access must use controlled application persistence services.

Backup and restore operations must be documented and tested.

Sensitive configuration must not be stored in ordinary database records
unless there is an explicit protected storage design.

### Logging and Auditability

Logs must use structured, consistent formats.

Security-relevant events should be recorded without exposing credentials
or unnecessary sensitive content.

Operational and verification history must remain auditable.

Error responses shown to users must not reveal stack traces, secrets,
or internal network details.

### Dependency and Application Security

Dependencies must be declared and reproducibly installed.

Automated checks should identify dependency and code-quality issues.

Database operations must use parameterized queries or safe ORM mechanisms.

File handling must validate paths and prevent unintended access outside
approved application directories.

## Consequences

### Positive

- Local installations have a limited default network exposure.
- External retrieval has explicit SSRF defenses.
- Secrets are separated from source code.
- Untrusted content has clear security boundaries.
- Publisher restrictions are part of the product design.
- Remote deployment requires deliberate security configuration.

### Trade-offs

- SSRF protection requires careful URL, DNS, IP, and redirect handling.
- Secure remote deployment requires additional authentication and
  infrastructure configuration.
- Content restrictions may limit extraction capabilities.
- Backup, logging, and secret handling require operational discipline.

## Alternatives Considered

### Bind to All Network Interfaces by Default

Rejected because it could expose a single-user application unintentionally.

### Enable Remote Access Without Authentication

Rejected because network reachability must not imply authorization.

### Trust External Article Content

Rejected because retrieved content can contain malicious instructions,
misleading claims, or hostile payloads.

### Store Credentials in Source Configuration

Rejected because it risks accidental disclosure through version control.

## Review Conditions

Review this decision before enabling remote access, adding new external
retrieval mechanisms, introducing sensitive integrations, or changing
the deployment security model.

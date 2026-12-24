# ADR-002: Database and Persistence Strategy

- **Status:** Accepted
- **Date:** 2026-12-09
- **Decision owners:** TechPulse project

## Context

TechPulse needs reliable persistence for companies, sources, articles,
events, claims, evidence, verification history, worker jobs, and notifications.

The application must support simple local installation and an optional
server deployment without coupling business logic to a particular database.

## Decision

### Database Engines

- SQLite is the default database for local installations.
- PostgreSQL is supported for optional server deployments.
- SQLAlchemy 2.x is the persistence and ORM layer.
- Alembic manages database schema migrations.

### Repository Boundary

Persistence operations will be accessed through repository interfaces
or application-facing persistence services.

Domain logic must not depend directly on SQLAlchemy sessions, ORM models,
or database-specific SQL.

Streamlit presentation components must not execute database queries directly.

### Transaction Management

- Transactions must have explicit boundaries.
- Application operations that modify related records must use appropriate
  atomic transactions.
- Failed transactions must roll back cleanly.
- Long-running external operations must not hold database transactions open.

### Data Integrity

- Important uniqueness and relationship constraints must be enforced
  at the database level where appropriate.
- Foreign-key behavior must be explicit.
- Indexes must support common filtering, lookup, and relationship queries.
- Soft deletion and historical records must follow domain-specific rules.

### Identifiers

- Every persistent entity uses a UUIDv4 primary key.
- UUIDs are generated in the application using Python's standard
  `uuid.uuid4()` implementation.
- SQLAlchemy's portable `Uuid` type is used for database mapping.
- Foreign keys use the corresponding UUID type.
- Association entities also use UUID primary keys for consistency.
- Where appropriate, association tables enforce composite uniqueness
  constraints on their participating foreign keys.
- Database-generated sequential integer identifiers are not assumed.

### Timestamps

- Persist timestamps in UTC.
- Use timezone-aware datetime values at application boundaries.
- Convert timestamps to the user's local timezone only for presentation.
- Preserve original publisher timestamps and their known timezone information
  separately when required.

### Migrations

- All schema changes must be represented by Alembic migrations.
- Application startup must not silently modify production schemas.
- Fresh database creation and upgrades from earlier versions must be tested.

## Consequences

### Positive

- Local development remains simple with SQLite.
- PostgreSQL provides an alternative for server deployments.
- Persistence details remain isolated from business rules.
- Schema evolution is version-controlled and repeatable.

### Trade-offs

- SQLite and PostgreSQL have different concurrency and locking behavior.
- Cross-database compatibility requires integration testing.
- Database-specific optimizations must remain isolated.
- Repository abstractions must not become unnecessary wrappers around ORM calls.

## Alternatives Considered

### PostgreSQL Only

Rejected as the default because local installation should not require
a separately managed database server.

### SQLite Only

Rejected because server deployments may need PostgreSQL's concurrency
and operational capabilities.

### Direct ORM Access Everywhere

Rejected because it would couple application and domain behavior
to persistence implementation details.

## Review Conditions

Reconsider the database strategy if measured workload, concurrency,
or operational requirements demonstrate that the current approach
is insufficient.

# ADR-003: News Ingestion and Source Provenance

- **Status:** Accepted
- **Date:** 2026-12-09
- **Decision owners:** TechPulse project

## Context

TechPulse collects news and company-related information from official
announcements, publisher feeds, search providers, and manually supplied URLs.

The platform must automatically discover relevant news, preserve its source
attribution, identify related coverage, and organize developments into
events.

Reliable research requires distinguishing original reporting, syndicated
content, company announcements, and independent evidence.

Counting duplicate or syndicated articles as independent corroboration
would produce misleading evidence assessments. However, routine news
discovery and delivery must not be delayed while independent corroboration
or human review is pending.

## Decision

### Source Identity and Provenance

The system will distinguish:

1. Publisher: The organization or publication responsible for publishing an article.
2. Origin: The identifiable source from which the underlying information originated.
3. Source: The configured feed, newsroom, website, or discovery channel through which an article is found.
4. Article: A specific published document or content item.
5. Event: A real-world development described by one or more articles.
6. Claim: An atomic statement extracted from an article that may be relevant to research.

A publisher, origin, and discovery source represent different identities and must
not be treated as interchangeable.

A publisher is identified independently of its parent organization. Multiple
publications under common ownership must retain separate Publisher identities.

An origin must be established from evidence about the underlying information.
A publisher name or ownership relationship alone does not establish an article's
information origin.

Unknown provenance must remain explicitly unknown rather than being guessed.

### Publisher Relationships and Ownership

Publisher relationships must be represented explicitly through PublisherRelationship.

Supported relationship types include parent, subsidiary, owned-by, and acquired-by.
Each relationship must identify the two publishers, its relationship type, and
effective dates when known.

Relationship records should retain supporting evidence and review status.
Historical relationships must remain distinguishable from current relationships.

Common ownership does not automatically prove that two publishers share the same
reporting origin or that their reporting is dependent.

Different publisher identities do not automatically establish independent reporting.
Editorial or reporting dependence must be assessed separately using provenance
evidence.

Ownership information may inform an independence assessment, but must not by
itself determine the final independence classification.

### Supported Ingestion Methods

The initial system will support:

- RSS and Atom feeds.
- Official company newsrooms and permitted public feeds.
- Permitted public article retrieval.
- Evaluated search-provider integrations.
- Manually supplied URLs.

Core ingestion must continue to work without a search API.

TechPulse must respect publisher access restrictions and must not bypass
paywalls, authentication, or technical access controls.

### Article Processing

For each discovered article, preserve relevant information including:

- Original URL and canonical URL.
- Publisher identity and domain.
- Known origin and origin relationship.
- Publication timestamp, when available.
- Discovery timestamp.
- Retrieval timestamp.
- Available title and content metadata.
- Content hash and deduplication information.
- Retrieval and extraction status.

Original source content must remain distinguishable from generated
summaries and extracted information.

### URL Preservation and Normalization

- Preserve the originally discovered URL verbatim.
- Preserve a publisher-declared canonical URL verbatim when available.
- Preserve the final response URL separately when retrieval follows redirects.
- Maintain a normalized canonical URL for article identity matching.
- Normalize only HTTP and HTTPS URLs.
- Convert the URL scheme and hostname to lowercase.
- Remove default ports: port 80 for HTTP and port 443 for HTTPS.
- Remove URL fragments from the normalized canonical URL.
- Remove recognized tracking parameters, including parameters beginning
  with `utm_` and the known parameters `gclid`, `dclid`, `fbclid`,
  `msclkid`, `mc_cid`, and `mc_eid`. Parameter-name matching is
  case-insensitive.
- Preserve arbitrary query parameters, repeated parameters, and their order.
- Preserve path casing, trailing slashes, and existing percent-encoding.
- Do not assume that `www` and non-`www` hostnames identify the same resource.
- Do not infer or replace the URL scheme.
- A publisher-declared canonical URL on a different hostname must not
  trigger an automatic article merge; it requires review.
- URL normalization alone does not prove that two articles are identical.

### Deduplication and Syndication

Deduplication uses multiple signals with different levels of confidence.
A single similarity signal must not automatically establish article identity.

#### Exact Normalized Canonical URL

An exact match on the normalized canonical URL is a strong duplicate signal.
The existing Article identity should be reused rather than creating another
Article record.

When the same article is discovered through another Source, create or update
its ArticleSource association. Preserve first-seen and last-seen information
for that association.

#### Identical Extracted Content

An identical extracted-content hash is a duplicate candidate, not sufficient
proof by itself. Compare URL, publisher, publication context, and provenance
before deciding whether the records represent the same article.

#### Similar Content

Similar titles, publication dates, or extracted content may identify possible
duplicates. These signals should produce review candidates, not automatic
merges.

Ambiguous matches may be sent for optional human review. Until resolved, preserve the records
and their source and publisher associations.

#### Syndication and Republishing

A syndicated or republished article with a distinct publisher and publication
URL must remain a separate Article record.

When the original information origin is known, associate the article with
that Origin through ArticleOrigin. If the origin is unknown, preserve that
uncertainty rather than inferring one.

Multiple publications reproducing the same underlying report must not count
as independent corroboration.

#### Provenance Preservation

Deduplication must not discard publisher identity, discovery-source
associations, original URLs, or known origin relationships.

Article identity and discovery-source identity remain separate. Confirmed
duplicates discovered through multiple sources retain their ArticleSource
associations.

Uncertain relationships must remain identifiable as requiring review.

### Company Relevance

Company watchlists, aliases, official domains, products, subsidiaries,
and relevance keywords will help identify relevant articles.

Relevance matching must be explainable and reviewable.

Company relevance must not determine evidence credibility or evidence
assessment status.

A trusted source may establish that an organization published a statement.
Trust in the publisher does not automatically establish the truth of every
claim contained in that statement.

### Events and Claims

Articles, events, and atomic claims will be stored as distinct concepts.

An article may describe multiple events or contain multiple claims.
An event may be described by multiple articles.

An event represents a distinct real-world development. Event detection
and article association should run automatically as part of the news
processing pipeline.

The Article-Event relationship is unrestricted many-to-many. An article
may belong to zero, one, or multiple events, and an event may contain
zero, one, or multiple articles.

Event grouping must consider relevant evidence such as company identity,
entities, subject matter, chronology, article content, and development
context. Similar keywords or overlapping company names alone are not
sufficient to establish that articles describe the same event.

#### Event Lifecycle

Events use the following lifecycle states:

- Proposed: Identified as a possible event, but available information
  is insufficient for confident automatic grouping.
- Active: Accepted as a distinct event and available for monitoring.
- Merged: Combined into another event because they describe the same
  underlying development.
- Split: Superseded by multiple successor events because it contained
  distinct developments.
- Archived: Retained for historical reference and no longer actively monitored.

High-confidence event creation and article association may be completed
automatically.

High-confidence event merges and splits may also be completed automatically
when the system can preserve the affected records, associations, provenance,
and complete decision history.

Ambiguous event relationships must not be forced into a single event.
Keep uncertain articles or event candidates separate until further evidence
becomes available. Human review may be offered for these exceptions but is
not required for routine news processing.

#### Event Merging

Events may be merged automatically only when the configured confidence
criteria and supporting evidence establish that they describe the same
underlying real-world development.

The system must select a surviving event and retain the merged event
as a historical record.

Merged event records must not be physically erased. Record their relationship
to the surviving event.

Article associations must be reconciled without losing source or
provenance information. Duplicate active associations must not be created.

Every automated or human-initiated merge must preserve enough information
to audit and reverse the operation.

#### Event Splitting

An event may be split automatically when sufficiently strong evidence
establishes that it contains multiple distinct real-world developments.

Create separate successor events and preserve the original event as
historical lineage with the split status.

Article associations must be assigned to successor events using the
available evidence. An article may be associated with multiple successor
events when justified.

Ambiguous article assignments must remain identifiable rather than
being silently forced into an event.

Every automated or human-initiated split must preserve enough information
to audit and reverse the operation.

#### Event History and Review

Every event creation, merge, split, archive, and material article-event
association change must retain:

- Affected event and article identifiers.
- Previous and resulting relationships or associations.
- Responsible system actor or human reviewer.
- Timestamp.
- Detection or decision method.
- Confidence information where applicable.
- Supporting evidence and rationale.

Automated event decisions must be traceable and reversible through
recorded history. Human corrections must also be auditable.

Human review is an optional quality-control mechanism for ambiguous
grouping, corrections, or exceptional cases. It must not become a
prerequisite for routine event creation, grouping, or news delivery.

A claim may have supporting, contradicting, or contextual evidence.

Claims must retain references to the source material from which they
were extracted. Claim attribution and evidence assessment are governed
separately by ADR-004.

### Official Announcements and Attribution

An official company announcement is a primary source for establishing
that the company made a particular announcement or statement.

Claims extracted from that announcement must retain their attribution
to the company.

An official announcement does not, by itself, independently establish
the truth of every performance, financial, technical, or marketing claim
contained in it.

TechPulse must report relevant official announcements promptly and
with clear attribution. It must not delay routine discovery, summaries,
or notifications while waiting for independent corroboration or human
review.

Independent evidence may be collected and assessed when it adds meaningful
value, such as for material performance claims, conflicting reports,
significant developments, or explicit research requests.

The absence of independent evidence must not prevent the platform from
reporting what the company announced.

Claim attribution and optional evidence assessment must remain separate
concepts, as defined in ADR-004.

### Contradictions and History

Contradictory evidence must be preserved.

New evidence must not silently overwrite earlier evidence or assessment
history.

Changes to provenance assessments, source relationships, and event
relationships must remain auditable.

## Consequences

### Positive

- More reliable source independence assessment.
- Reduced risk of duplicate-based corroboration.
- Better traceability from claims to original material.
- Clear distinction between relevance, attribution, and evidence assessment.
- Automated event grouping without requiring routine human approval.
- Reversible event decisions with preserved history.
- Timely reporting of official announcements and relevant developments.

### Trade-offs

- Provenance identification may remain uncertain or require optional review.
- Publisher relationships can be incomplete.
- Deduplication requires multiple complementary signals.
- Automated event grouping may produce errors and therefore requires
  evaluation, confidence thresholds, traceability, and correction mechanisms.
- Article extraction quality depends on publisher formats and access rules.

## Alternatives Considered

### Count Every Publisher as Independent

Rejected because syndicated reporting can appear across many publishers
without representing independent investigation.

### Require Human Approval for Every Event Decision

Rejected because routine news monitoring and event grouping must operate
automatically. Human review remains available for ambiguous or exceptional
cases.

### Treat Official Announcements as Independent Confirmation

Rejected because an announcement is primary evidence of what a company
stated, not necessarily independent verification of its claims.

### Require Independent Corroboration Before Reporting News

Rejected because the platform's primary purpose is timely discovery,
attribution, and delivery of relevant news. Corroboration is an additional
research capability, not a prerequisite for reporting a source's statement.

### Store Only Article Summaries

Rejected because research and evidence assessment require traceability
to the original source material.

## Review Conditions

Reconsider this decision if new source types, publisher restrictions,
event-grouping evaluation results, or provenance requirements materially
change the ingestion model.
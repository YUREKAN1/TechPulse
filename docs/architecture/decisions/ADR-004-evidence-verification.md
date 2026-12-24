# ADR-004: Claim Attribution and Evidence Assessment

- **Status:** Accepted
- **Date:** 2026-12-09
- **Decision owners:** TechPulse project

## Context

TechPulse must automatically discover, organize, and deliver relevant
company-related news. It must preserve the distinction between what a
source reports and what available evidence establishes.

An official company announcement is reliable primary evidence that the
company made a particular statement. It does not necessarily establish
the accuracy of every factual, performance, financial, technical, or
marketing claim in that statement.

The platform is not intended to fact-check every article or claim before
delivering news. Evidence assessment should add value to research,
especially for material claims, significant developments, conflicting
reports, and explicit research requests.

Automated extraction and AI-assisted analysis can improve research
efficiency, but model confidence alone cannot establish factual accuracy.

Human review is an optional quality-control mechanism, not a prerequisite
for routine news processing, assessment, or delivery.

## Decision

### Claim Representation

Claims must be represented as atomic statements when extraction is
useful for research, comparison, or evidence tracking.

A claim must retain, where available:

- Source article and publisher.
- Relevant source excerpt.
- Attribution information.
- Statement classification.
- Extraction method and model/provider metadata where applicable.
- Creation timestamp.
- Assessment and relationship history.

Claims from different articles must remain separate records, even when
they express identical or substantially similar statements.

Claim extraction and detailed evidence assessment may be prioritized
according to relevance, materiality, configured policies, and research
needs. TechPulse is not required to extract and independently assess
every statement in every article.

### Claim Attribution and Statement Classification

Claim attribution and statement classification must be recorded
separately from evidence assessment.

#### Attribution

Where possible, identify the source or basis of the statement as:

- Company-reported: The company or an authorized company representative
  made or published the statement.
- Third-party reported: A publisher, researcher, organization, or other
  third party reported the statement.
- Directly observed: The statement describes an observation or measurement
  made by the reporting source.
- Unknown or unclear: Available source material does not establish
  attribution confidently.

Attribution must retain the source article and relevant excerpt.
The system must not infer that a statement is company-endorsed merely
because it appears in an article discussing that company.

#### Statement Classification

Where useful, classify the nature of the statement as:

- Factual assertion.
- Opinion or interpretation.
- Prediction.
- Marketing or promotional claim.

A statement may have both an attribution and a statement classification.
For example, a company-reported performance claim may also be classified
as a marketing or promotional claim.

These classifications describe the source and nature of a statement.
They do not establish whether the statement is true or false.

### Claim Relationships

The system may automatically identify relationships between claims:

- Equivalent: Claims express substantially the same statement.
- Supports: One claim provides support for another.
- Contradicts: Claims express incompatible statements.
- Qualifies: One claim adds a limitation or qualification to another.
- Contextualizes: One claim provides relevant context for another.

Equivalent relationships are logically symmetric. Supports, contradicts,
qualifies, and contextualizes relationships retain source-to-target
direction.

Deterministic processes and AI-assisted analysis may identify these
relationships automatically. Each relationship must preserve its
detection method, explanation, confidence information where available,
and source references.

Human review is optional. Reviewers may confirm, correct, or reject
automatically identified relationships. Corrections and rejected
relationships must remain traceable in history.

Similar wording alone must not establish factual equivalence.
Claim relationships must never merge original claims or erase
their source article and evidence references.

### Evidence Relationships

Evidence must be associated with a specific claim when an evidence
assessment is performed.

Evidence relationships are classified as:

- Supporting: The evidence provides support for the claim.
- Contradicting: The evidence challenges or conflicts with the claim.
- Contextual: The evidence provides relevant context but does not
  directly establish support or contradiction.

Each evidence record must preserve, where available:

- Source URL and publisher.
- Relevant source excerpt.
- Known information origin.
- Provenance and independence assessment.
- Relationship to the claim.
- Discovery and assessment timestamps.
- Assessment method and review information.

Unknown provenance must remain unknown and must not be treated as
independent evidence.

A source's reliability and its independence from another source are
separate considerations. Inclusion in a trusted-source list does not
automatically establish independent corroboration.

### Evidence Assessment States

Evidence assessment is separate from claim attribution and statement
classification.

The system will use the following assessment states:

1. Not assessed: No substantive evidence assessment has been performed.
2. Supporting evidence found: Relevant supporting evidence has been
   identified, but independent corroboration has not been established.
3. Independently corroborated: The applicable corroboration threshold
   has been met using distinct, independently assessed information origins.
4. Contradictory evidence found: Relevant evidence that challenges
   or conflicts with the claim has been identified.
5. Mixed evidence: Material supporting and contradicting evidence
   both exist.
6. Insufficient evidence: An assessment was attempted, but the available
   evidence is insufficient to support a meaningful conclusion.

These states describe the evidence currently available. They must not
be presented as unconditional true/false verdicts.

The absence of an assessment must remain distinguishable from an
assessment that found insufficient evidence.

The absence of supporting evidence must not be interpreted as proof
that a claim is false.

### Corroboration Policy

The default threshold for independently corroborated claims is evidence
from at least two distinct, independently assessed information origins.

The threshold must be configurable.

This threshold applies when TechPulse labels a claim independently
corroborated. It is not a prerequisite for:

- Reporting an official company announcement.
- Reporting a third-party article with clear attribution.
- Creating or updating a news event.
- Generating a source-attributed summary.
- Sending routine relevant news notifications.

Multiple publishers reproducing the same underlying source do not satisfy
the independence requirement.

Evidence independence must be assessed using provenance and origin
relationships, not publisher count alone.

Publisher trustworthiness and evidence independence are separate
assessments. Inclusion in the trusted-source list does not automatically
make a publisher independent of another source.

When provenance is unknown or independence cannot be established,
the system must not count that evidence as an independent origin.

### Automated Evidence Assessment and Optional Human Review

Evidence assessment may be performed automatically when it adds
meaningful value to the research workflow.

The system may automatically:

- Discover potentially relevant evidence.
- Associate evidence with claims.
- Assess known source provenance.
- Identify potential supporting, contradicting, and contextual evidence.
- Identify possible contradictions between reports.
- Suggest an evidence assessment state using traceable evidence.
- Identify gaps, uncertainty, and information requiring further research.

Automated assessment may use deterministic rules and AI-assisted
analysis.

AI may assist with extraction, classification, relationship detection,
evidence discovery, and evidence comparison. AI confidence is not
evidence and must not, by itself, establish factual accuracy.

An automated evidence assessment must retain, where applicable:

- Evidence references considered.
- Assessment method and rationale.
- System actor.
- Model and provider metadata.
- Confidence information.
- Assessment timestamp.
- Applicable policy or threshold version.

An automated assessment must not claim independent corroboration
without satisfying the configured origin-independence requirements.

The system must not present an unsupported automated conclusion
as an established fact.

Human review is optional and may be used to:

- Correct inaccurate claim extraction or attribution.
- Resolve ambiguous source provenance.
- Review conflicting or uncertain evidence assessments.
- Correct claim or evidence relationships.
- Override an automated assessment with a documented rationale.

Human corrections must create a new historical decision rather than
silently overwrite the previous assessment.

No article, claim, event, summary, or relevant news notification may
be blocked solely because evidence assessment or human review has
not occurred.

Routine news delivery must not wait for independent corroboration.

### Decision History

Every evidence assessment, reassessment, or human correction must retain:

- Previous and resulting assessment states.
- Evidence considered and associated references.
- System actor or human reviewer identity.
- Assessment or decision timestamp.
- Assessment method and rationale.
- Confidence information where applicable.
- Relevant policy or threshold version.

Assessment history must be append-only from the application's
perspective.

New evidence may trigger reassessment when appropriate. A new assessment
must not silently overwrite earlier decisions or erase the evidence
considered previously.

Claim attribution corrections and relationship changes must also
remain auditable.

### Contradictions and Uncertainty

Contradictory evidence must remain visible in the research workspace.

The system must distinguish:

- Supporting evidence from independent corroboration.
- Contradictory evidence from mixed evidence.
- Insufficient evidence from an assessment that has not been performed.
- Unknown provenance from established source independence.

Significant contradictions, material corrections, or meaningful changes
in evidence may trigger a news update notification.

A contradiction does not automatically prove that a claim is false.
The system must communicate uncertainty and preserve the relevant
supporting and contradicting evidence.

## Consequences

### Positive

- Clear distinction between source attribution and evidence assessment.
- Official company announcements can be reported without unnecessary
  fact-checking delays.
- Evidence assessment is focused on meaningful research needs.
- Reduced risk of false corroboration.
- AI assistance remains separate from evidence and factual conclusions.
- Auditable assessments and optional human corrections.
- Explicit handling of uncertainty and contradictions.

### Trade-offs

- Attribution may remain unclear when source material is incomplete.
- Provenance assessment can be difficult or inconclusive.
- Automated evidence relationships may require correction.
- Independent corroboration may remain unavailable for some claims.
- Evidence assessment requires traceable source material and careful
  interpretation.

## Alternatives Considered

### AI Confidence-Based Verification

Rejected because model confidence is not independent factual evidence.

### Publisher-Count-Based Corroboration

Rejected because multiple publishers may reproduce the same underlying
information.

### Binary True/False Verification

Rejected because real-world evidence may be incomplete, contradictory,
or limited to attributed company statements.

### Mandatory Corroboration Before News Delivery

Rejected because the platform's primary purpose is timely discovery,
attribution, and delivery of relevant news. Independent corroboration
is an additional research capability, not a prerequisite for reporting
what a source stated.

### Mandatory Human Review of Every Claim

Rejected because routine news monitoring and delivery must operate
automatically. Human review remains available for corrections,
ambiguous cases, and quality control.

## Review Conditions

Reconsider this decision if evaluation results demonstrate that the
attribution model, evidence assessment states, or corroboration policy
are producing systematic errors or require additional evidence states.
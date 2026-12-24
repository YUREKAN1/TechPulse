# Phase 0 — Search Provider Evaluation Plan

- **Status:** Plan prepared; candidate comparison and selection pending
- **Date:** 2026-12-24
- **Target phase:** Complete comparison before Phase 3 provider integration

## 1. Purpose and boundary

Evaluate search providers that could support company-related news discovery.
Routine ingestion must continue to work without search-provider access.
This plan does not select a provider or authorize account creation, paid
usage, or transmission of project data to a provider.

Candidates will be assessed using publicly available provider
documentation, terms, pricing, status information, and other attributable
public evidence. A candidate must not be selected until a dated comparison
and decision rationale are recorded.

## 2. Evaluation criteria

| Criterion | Evidence to collect | Evaluation questions |
|---|---|---|
| Official API and terms | API documentation, acceptable-use terms, licensing and attribution requirements | Is automated use permitted? Are result storage, display, and redistribution limits compatible with TechPulse? |
| Pricing and quotas | Public pricing pages, free tier, rate and concurrency limits | What are expected costs at the intended polling volume? How are quota exhaustion and overage handled? |
| Coverage and relevance | Documented index, geography, language, freshness, news/site filters, and public examples | Does coverage fit monitored companies and news sources? Can official and publisher sources be found? |
| Result metadata and provenance | API schema and examples | Are canonical URL, title, publisher/domain, dates, snippets, and provider identifiers available and stable? |
| Reliability and operational behavior | Public status history, SLA if any, timeout, pagination, error, and rate-limit documentation | Can the adapter distinguish transient, permanent, and quota failures and retry safely? |
| Duplicate and syndication quality | Documented ranking/result behavior and public examples | Does the provider expose enough information to identify repeated or syndicated coverage without collapsing distinct publishers? |
| Privacy and data handling | Privacy policy, retention and processing terms, region information where published | What query and result data are retained? Are there restrictions on sending company/user data? |
| Security and integration fit | Authentication, transport, key management, endpoint and response documentation | Can credentials be isolated in configuration and responses validated without coupling domain logic to the provider? |
| Vendor and continuity risk | Public product lifecycle, change/deprecation notices, and provider status | Is there a credible migration path through the replaceable adapter boundary? |

## 3. Evidence and comparison method

For each candidate, record the provider name, product/API, documentation
URLs, access date, relevant quoted facts or concise notes, unknowns, and
source reliability. Prefer official provider materials for terms, pricing,
limits, schemas, and service commitments. Clearly label third-party
observations and do not present undocumented claims as facts.

Use the same criteria and intended workload assumptions for every
candidate. Record each criterion as **Pass**, **Concern**, **Fail**, or
**Unknown**, with a short evidence-based rationale. Applicable publisher,
licensing, privacy, or access restrictions are hard gates: a candidate
that fails a required legal/terms or data-handling condition is not
eligible regardless of other strengths.

Before scoring or ranking candidates, document any weights and workload
assumptions. Do not introduce weights after seeing results to favor a
candidate. If the evidence does not distinguish viable candidates, record
the uncertainty and defer selection rather than inventing a winner.

## 4. Decision process

1. Define intended query types, approximate request volume, geographic and
   language needs, and required metadata. Record assumptions and owner.
2. Identify candidate APIs from public documentation; exclude providers
   that do not support permitted automated use or required basic metadata.
3. Complete the evidence table using the criteria above and apply hard
   gates consistently.
4. Publish a comparison summary with trade-offs, unknowns, access date,
   and links to evidence. Keep the raw notes or references available for
   review.
5. Record one outcome: **select for Phase 3 integration**, **shortlist for
   a limited technical evaluation**, or **defer/no suitable provider**.
   Include rationale, limitations, and conditions for reconsideration.
6. Obtain project approval before paid access, account setup, or sending
   non-public data. Only after the comparison and decision are documented
   may Phase 3 implement a provider adapter.
7. In Phase 3, validate the selected provider’s behavior with controlled
   integration/evaluation tests. Provider selection does not waive
   publisher restrictions, SSRF controls, rate limits, or graceful
   no-provider operation.

## 5. Deliverable and acceptance

The evaluation report should include the candidate comparison, evidence
references, hard-gate results, workload assumptions, decision outcome,
limitations, and approval record. Phase 0 satisfies the provider-plan
requirement when this procedure is documented. The provider-evaluation
requirement remains incomplete until the comparison is performed before
Phase 3; no provider is selected by this plan.

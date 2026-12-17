# Product Requirements Document (PRD)

## Lead Acquisition, Enrichment, Email Verification and CRM Foundation

**Version:** 1.0\
**Status:** Draft for product and engineering planning\
**Date:** 16 December 2026\
**Audience:** Product, Engineering, Design, QA and Operations

------------------------------------------------------------------------

## 1. Executive Summary

This PRD defines a staged expansion of the existing lead-management
application into a reliable lead acquisition, data quality, enrichment
and CRM platform.

The product will accept records through automatic acquisition, manual
entry, CSV import and APIs. It will normalize and deduplicate records,
verify email addresses through pluggable providers, enrich contact and
company data, calculate Ideal Customer Profile (ICP) scores, and make
the resulting records available in a central CRM.

The CRM will provide contact management, company management, activity
timelines, static lists and dynamic audience segments. Contact and
company management should appear as one integrated CRM experience, but
contacts and companies must remain separate related entities in the data
model.

**Core architectural principle:** the CRM owns contact and company
identity. Verification, enrichment, research, activities, lists and
campaign enrollments are related capabilities with independent records
and lifecycles.

The initial release should prioritize trustworthy, reusable CRM data.
Advanced email marketing automation can consume CRM audiences in a later
phase.

## 2. Background and Current Context

The existing application already has lead creation, company research,
prospect analysis, campaign enrollment and scheduling, email generation
and sending, inbound email processing, reply classification and meeting
workflows.

The next development phase expands the upstream data pipeline and
establishes the CRM foundation.

The product direction captured in the planning notes includes: -
Automatic lead acquisition and manual/CSV import. - Enrichment, ICP
scoring and prospect/company research. - Email verification using
providers such as ZeroBounce, NeverBounce and Hunter. - CRM capabilities
for segmentation, lists, audience segmentation, contact management,
company management and contact activity. - A unified CRM experience for
contacts and companies, with separate entities underneath.

This document distinguishes stated product direction from recommended
implementation details. API names, schema fields and priorities below
are proposals to validate against the current codebase.

## 3. Product Goals

### Primary goals

1.  Support multiple ways to acquire contact and company records.
2.  Normalize data and identify duplicates before paid processing.
3.  Provide provider-independent email verification.
4.  Enrich contact and company records with traceable information.
5.  Calculate configurable ICP fit scores.
6.  Provide one central CRM for B2B and B2C contacts.
7.  Support company relationships without requiring every contact to
    belong to a company.
8.  Organize audiences using static lists and dynamic segments.
9.  Record contact and company activities in a unified timeline.
10. Make CRM audiences reusable by future email marketing and campaign
    features.

### Non-goals for this phase

-   Full email marketing campaign builder.
-   Advanced multi-step campaign automation.
-   Full sales opportunity and revenue forecasting module.
-   LinkedIn, phone and other multi-channel outreach automation.
-   Automated meeting scheduling.
-   Full marketing attribution.
-   Replacing every existing lead and campaign service in one migration.

## 4. Users and Personas

  -----------------------------------------------------------------------
  Persona                             Primary needs
  ----------------------------------- -----------------------------------
  Sales Development Representative    Import prospects, check email
                                      quality, review research and build
                                      outreach lists.

  Marketing Operations                Maintain clean data, create
                                      audiences and control campaign
                                      eligibility.

  Sales Representative                View contact/company context and a
                                      complete interaction history.

  CRM Administrator                   Configure fields, resolve
                                      duplicates, manage providers, jobs
                                      and permissions.

  Business Owner / Manager            Monitor acquisition, data quality,
                                      enrichment coverage, audience
                                      growth and costs.
  -----------------------------------------------------------------------

## 5. Scope and Functional Requirements

## 5.1 Lead / Contact Acquisition

### Objective

Accept prospect and customer records from users and connected systems.

### Acquisition methods

-   Manual creation.
-   CSV upload/import.
-   Automatic acquisition from configured sources.
-   API ingestion.
-   Future website forms and third-party integrations.

### Requirements

  -----------------------------------------------------------------------
  ID                      Requirement             Priority
  ----------------------- ----------------------- -----------------------
  ACQ-01                  Users can create a      Must
                          contact manually.       

  ACQ-02                  Users can upload a CSV  Must
                          file.                   

  ACQ-03                  CSV columns can be      Must
                          mapped to CRM fields.   

  ACQ-04                  Validate required       Must
                          fields, types and       
                          formats before import.  

  ACQ-05                  Show import preview and Must
                          validation summary.     

  ACQ-06                  Detect potential        Must
                          duplicates before       
                          creating records.       

  ACQ-07                  Provide                 Should
                          duplicate-handling      
                          choices.                

  ACQ-08                  Record source and       Must
                          import batch for every  
                          imported record.        

  ACQ-09                  Process large imports   Must
                          asynchronously.         

  ACQ-10                  Show progress, created, Must
                          updated, skipped and    
                          failed row counts.      

  ACQ-11                  Provide API ingestion.  Should

  ACQ-12                  Support configuration   Later
                          and monitoring of       
                          automatic sources.      
  -----------------------------------------------------------------------

### Suggested import flow

1.  Upload file.
2.  Detect or select header row.
3.  Map source columns to CRM fields.
4.  Preview normalized data.
5.  Review validation errors and duplicate candidates.
6.  Select duplicate policy.
7.  Confirm import.
8.  Track progress and download row-level errors.

### Duplicate policies

-   Skip duplicates.
-   Update existing record using approved field precedence.
-   Send possible duplicates to a review queue.
-   Allow creation only with suitable permission.

Do not silently overwrite user-maintained CRM data.

### Suggested API surface

``` http
POST /contacts
POST /contacts/import
GET  /imports/{import_id}
GET  /imports/{import_id}/errors
POST /integrations/lead-sources/{source_id}/ingest
```

### Acceptance criteria

-   A valid CSV can be uploaded, mapped, previewed and imported.
-   Invalid rows include row numbers and actionable reasons.
-   Large imports do not hold a web request open during processing.
-   Users can distinguish created, updated, skipped and rejected
    records.
-   Source and import-batch metadata are retained.
-   Manual, CSV and API ingestion use the same normalization and
    duplicate rules.

## 5.2 Data Normalization and Deduplication

### Objective

Standardize records and identify duplicates before external verification
and enrichment costs are incurred.

### Normalization

-   Trim whitespace.
-   Normalize email casing for comparisons.
-   Normalize phone numbers where possible.
-   Normalize website URLs and domains.
-   Standardize country/region values where feasible.
-   Normalize company names for matching while retaining original
    display values.
-   Validate field types and lengths.
-   Preserve source values for audit and troubleshooting.

### Matching signals

**Contacts** - Exact normalized email. - Exact source-system
identifier. - Phone match where reliable. - Name plus company/domain as
a weaker signal.

**Companies** - Website domain. - External company identifier. - Company
name plus location as a weaker signal.

### Requirements

  -----------------------------------------------------------------------
  ID                      Requirement             Priority
  ----------------------- ----------------------- -----------------------
  DQ-01                   Normalize data before   Must
                          duplicate checks.       

  DQ-02                   Detect exact email      Must
                          duplicates.             

  DQ-03                   Detect company          Must
                          duplicates using domain 
                          where available.        

  DQ-04                   Support review of       Should
                          possible fuzzy matches. 

  DQ-05                   Preserve source values  Must
                          and change history.     

  DQ-06                   Prevent concurrent      Must
                          duplicate creation with 
                          database safeguards.    

  DQ-07                   Allow authorized users  Should
                          to merge duplicates.    

  DQ-08                   Preserve relationships, Must if merge is
                          activities and merge    supported
                          history.                
  -----------------------------------------------------------------------

### Merge rules

-   Select a surviving primary record.
-   Retain non-conflicting useful values.
-   Preserve activities, list memberships, company relationships and
    source references.
-   Record which record was merged and by whom.
-   Preserve audit history.
-   Provide a recovery path where practical.

### Pros

-   Prevents duplicate outreach and fragmented histories.
-   Improves audience counts and reporting.
-   Reduces repeated provider calls and enrichment costs.
-   Makes CRM search and ownership more reliable.

### Cons / trade-offs

-   Fuzzy matching can create false positives.
-   Conflicting values make merges complex.
-   Advanced matching increases engineering and review effort.
-   Shared inboxes and legitimate duplicate-looking records can be
    blocked by strict uniqueness rules.

### Mitigations

-   Automatically merge only high-confidence deterministic matches.
-   Send ambiguous matches to human review.
-   Keep a merge audit trail.
-   Do not automatically merge using name alone.

## 5.3 Email Verification

### Objective

Assess email address quality and store the result, provider, timestamp
and supporting details.

### Candidate providers

-   ZeroBounce.
-   NeverBounce.
-   Hunter.
-   Internal validation.

These are candidate integrations, not a commitment to use all providers.
Confirm pricing, API limits, data terms and coverage before selecting a
production provider.

### Provider-independent design

``` text
EmailVerificationService
  ├── InternalValidationProvider
  ├── ZeroBounceProvider
  ├── NeverBounceProvider
  └── HunterProvider
```

Each adapter translates its provider response into the platform's
normalized result model.

### Verification stages

1.  Syntax validation.
2.  Domain validation.
3.  MX validation where supported.
4.  Disposable address detection where supported.
5.  External provider verification.
6.  Result normalization and persistence.

SMTP probing is not guaranteed to work and must not be represented as
definitive proof of deliverability.

### Normalized statuses

  -----------------------------------------------------------------------
  Status                  Meaning                 Recommended handling
  ----------------------- ----------------------- -----------------------
  `valid`                 Checks/provider         May be eligible under
                          indicate the address is sending policy; not a
                          valid.                  delivery guarantee.

  `invalid`               Address is reported     Exclude from normal
                          invalid.                email audiences.

  `risky`                 Provider identifies a   Review or apply
                          risk category.          configurable policy.

  `catch_all`             Domain accepts mail for Do not treat as
                          unknown recipients or   confirmed valid.
                          mailbox cannot be       
                          confirmed.              

  `unknown`               Provider cannot         Retain, optionally
                          determine the result.   retry or review.

  `pending`               Verification has not    Not verified.
                          completed.              

  `error`                 Technical failure.      Retry according to
                                                  policy.
  -----------------------------------------------------------------------

Retain provider-specific substatuses in metadata.

### Requirements

  -----------------------------------------------------------------------
  ID                      Requirement             Priority
  ----------------------- ----------------------- -----------------------
  VER-01                  Verify one contact's    Must
                          email.                  

  VER-02                  Verify contacts in      Must
                          bulk.                   

  VER-03                  Use a common provider   Must
                          adapter interface.      

  VER-04                  Normalize provider      Must
                          results.                

  VER-05                  Store provider, check   Must
                          time and result         
                          details.                

  VER-06                  Avoid unnecessary       Must
                          repeat checks using     
                          freshness rules.        

  VER-07                  Retry temporary         Must
                          failures.               

  VER-08                  Respect provider rate   Must
                          limits and quotas.      

  VER-09                  Allow provider/fallback Should
                          policy configuration.   

  VER-10                  Show status in CRM      Must
                          detail and list views.  

  VER-11                  Allow filtering         Must
                          audiences by            
                          verification status.    

  VER-12                  Report provider usage   Should
                          and estimated cost.     
  -----------------------------------------------------------------------

### Suggested data model

``` text
EmailVerificationResult
- id
- contact_id
- email_address
- provider
- normalized_status
- provider_status
- provider_response_metadata
- checked_at
- expires_at
- attempt_count
- error_code
- created_at
```

Prefer retaining verification history rather than overwriting all
previous results. The contact can expose a current/latest applicable
result.

### Provider selection policy

Start with one configurable primary provider. Add fallback only when the
primary provider is unavailable or the result is unknown and policy
allows another check. Do not call every provider for every address by
default.

### Pros

-   Reduces invalid addresses entering email audiences.
-   Makes data quality visible.
-   Allows vendor changes without rewriting core business logic.
-   Retained history helps investigate disputed results.
-   Bulk verification improves operational efficiency.

### Cons / trade-offs

-   Providers charge per lookup or usage tier.
-   Providers may disagree or use different risk categories.
-   Catch-all and unknown results cannot always be resolved.
-   Results become stale as addresses change.
-   Verification does not guarantee inbox placement or delivery.
-   Provider outages and rate limits can delay processing.

### Mitigations

-   Cache results under a configurable freshness policy.
-   Retain provider-specific details.
-   Never equate `valid` with guaranteed delivery.
-   Keep `catch_all`, `risky` and `unknown` distinct.
-   Monitor provider health and retry safely.
-   Apply sending eligibility policy separately from verification.

### Acceptance criteria

-   Single and bulk verification work.
-   Bulk jobs are asynchronous and observable.
-   Fresh results are reused within the configured validity window.
-   Provider errors do not corrupt contact records.
-   Provider-specific results map consistently.
-   Usage and outcome counts can be reported.

## 5.4 Data Enrichment and Prospect Research

### Objective

Add contact and company context for segmentation, qualification and
relevant communication.

### Company data

-   Name, website/domain, industry, employee range, location and
    description.
-   Public company profile links where available.

### Contact data

-   Name, job title, department, seniority and professional profile
    links where available.
-   Associated company.

### Research and analysis

-   Company and prospect summaries.
-   Potential pain points and opportunities.
-   Buying signals where supported by evidence.
-   Personalization angles.
-   ICP fit score.

### Provenance requirements

For enriched fields, retain source/provider, source URL or reference
where available, retrieval time, confidence where available, and whether
the value is verified, provider-supplied or AI-inferred.

AI inference must not be presented as verified fact.

### Enrichment statuses

``` text
pending
queued
processing
completed
partial
failed
```

`partial` is necessary because some fields may succeed while others are
unavailable.

### ICP scoring

Support configurable criteria, for example: - Industry fit. -
Company-size fit. - Geography fit. - Role/seniority fit. - Technology or
use-case fit where data exists.

Use a configurable weighted score. Do not hard-code one universal ICP
for every customer.

### Requirements

  ID       Requirement                                         Priority
  -------- --------------------------------------------------- ----------
  ENR-01   Enrich one contact or company.                      Must
  ENR-02   Enrich in bulk.                                     Must
  ENR-03   Track enrichment job status.                        Must
  ENR-04   Retain field provenance and retrieval time.         Must
  ENR-05   Distinguish AI insights from sourced facts.         Must
  ENR-06   Configure ICP criteria and weights.                 Should
  ENR-07   Calculate and store ICP score.                      Must
  ENR-08   Display research results and sources.               Must
  ENR-09   Retry failed or partial work selectively.           Should
  ENR-10   Do not silently overwrite manually verified data.   Must

### Pros

-   Adds context for sales and marketing.
-   Enables better segmentation.
-   Helps prioritize target-fit records.
-   Supports more relevant personalization.
-   Reduces manual research effort.

### Cons / trade-offs

-   External data may be incomplete or outdated.
-   AI summaries can contain incorrect inferences.
-   Data access may introduce privacy, licensing and compliance
    obligations.
-   Provider costs increase with volume.
-   Conflicting sources require precedence rules.

### Mitigations

-   Store source and timestamp.
-   Use field-level provenance and confidence.
-   Protect manually verified fields from silent overwrite.
-   Make enrichment selective and quota-aware.
-   Provide review for low-confidence or conflicting data.
-   Respect provider terms and applicable privacy requirements.

## 5.5 Central CRM: Contacts and Companies

### Objective

Provide one integrated CRM experience while keeping people and
organizations as separate related entities.

### Suggested data model

``` text
Contact
- id
- first_name
- last_name
- full_name
- primary_email
- primary_phone
- job_title
- department
- seniority
- lifecycle_status
- source
- owner_id
- created_at
- updated_at

Company
- id
- name
- website
- domain
- industry
- employee_range
- location
- description
- owner_id
- created_at
- updated_at

ContactCompanyRelationship
- id
- contact_id
- company_id
- relationship_type
- is_primary
- started_at
- ended_at
```

A relationship table is recommended if contacts can be associated with
multiple companies over time. If the first release supports only one
current company, a simpler foreign key is possible, but the decision
should be explicit.

### B2B requirements

-   Contacts can be associated with companies.
-   Company pages show associated contacts.
-   Contact pages show company relationships.
-   Company activity can be related to the company and relevant
    contacts.

### B2C requirements

-   Contacts can exist without a company.
-   Contact records can be managed independently.
-   Lists and segments can include independent contacts.

### Requirements

  ID       Requirement                                   Priority
  -------- --------------------------------------------- ----------
  CRM-01   Create, view, edit and archive contacts.      Must
  CRM-02   Create, view, edit and archive companies.     Must
  CRM-03   Contacts can exist without a company.         Must
  CRM-04   Associate contacts with companies.            Must
  CRM-05   Show associated contacts on company pages.    Must
  CRM-06   Show company relationship on contact pages.   Must
  CRM-07   Search and filter contacts.                   Must
  CRM-08   Search and filter companies.                  Must
  CRM-09   Retain owner and source information.          Should
  CRM-10   Archive without destroying audit history.     Must
  CRM-11   Allow authorized duplicate merges.            Should
  CRM-12   Enforce role-based access.                    Must

### Keep lifecycles separate

Do not put research, verification, campaign and sales process states
into one `contact.status` field.

Example:

``` text
contact.lifecycle_status:
  new, active, qualified, disqualified, customer, archived

research_job.status:
  pending, queued, processing, completed, partial, failed

email_verification.status:
  pending, valid, invalid, risky, catch_all, unknown, error

campaign_enrollment.status:
  enrolled, active, paused, completed, stopped, unsubscribed
```

### Pros

-   One place for B2B and B2C records.
-   Correct separation of person and company data.
-   Complete contact and company history.
-   Reusable audiences across product features.
-   Avoids duplicating contacts inside each campaign.

### Cons / trade-offs

-   Relationship modeling is more complex than a flat lead table.
-   Existing lead workflows may need migration or compatibility layers.
-   Team access and ownership rules require design.
-   Merging records while preserving history is technically complex.

### Mitigations

-   Migrate incrementally.
-   Keep stable identifiers and legacy ID mappings.
-   Define relationship cardinality deliberately.
-   Establish ownership and permissions early.
-   Preserve activities and audit history.

## 5.6 Lists and Audience Segmentation

### Objective

Organize CRM contacts into reusable audiences for CRM workflows and
future marketing campaigns.

### Static lists

Membership is explicitly added or removed by users or approved
workflows. Examples: trade show leads, webinar registrants, Q4 prospects
and existing customers.

### Dynamic segments

Membership is calculated from saved rules against current CRM data.

Example:

``` text
industry = "SaaS"
AND employee_range IN ("50-200", "201-500")
AND email_verification_status = "valid"
AND icp_score >= 70
AND lifecycle_status != "archived"
```

### Requirements

  -----------------------------------------------------------------------
  ID                      Requirement             Priority
  ----------------------- ----------------------- -----------------------
  SEG-01                  Create static lists.    Must

  SEG-02                  Add and remove contacts Must
                          from lists.             

  SEG-03                  Create saved dynamic    Must
                          segments.               

  SEG-04                  Support AND/OR logic.   Must

  SEG-05                  Filter on common        Must
                          contact and company     
                          fields.                 

  SEG-06                  Preview matching        Must
                          audience size.          

  SEG-07                  Reflect CRM data        Must
                          changes in dynamic      
                          membership.             

  SEG-08                  Explain why a contact   Should
                          matches.                

  SEG-09                  Allow campaigns to      Must for marketing
                          select lists or         integration
                          segments.               

  SEG-10                  Enforce permissions     Must
                          during segment          
                          evaluation.             
  -----------------------------------------------------------------------

### Initial filter fields

-   Contact name and email.
-   Verification status.
-   Company and industry.
-   Job title and seniority.
-   Country/region.
-   Acquisition source.
-   Tags and owner.
-   ICP score.
-   Lifecycle status.
-   Created and last-activity dates.

### Pros

-   Reusable audiences across workflows.
-   Static lists are simple and predictable.
-   Dynamic segments update as CRM data changes.
-   Reduces CSV export/re-import cycles.

### Cons / trade-offs

-   Dynamic queries can become expensive at scale.
-   Complex rules can confuse users.
-   Membership can change unexpectedly.
-   Incorrect filters can include suppressed or unsuitable contacts.

### Mitigations

-   Show audience previews and readable rule summaries.
-   Index common filter fields.
-   Add limits and caching/materialization where needed.
-   Re-check suppression and eligibility at send time.
-   Snapshot the audience used by a campaign where reproducibility
    matters.

## 5.7 Contact and Company Activity Timeline

### Objective

Show a chronological record of interactions and operational events
related to a contact or company.

### Activity types

-   Contact/company created or updated.
-   Email sent, opened or clicked where tracking is available.
-   Reply received.
-   Call logged.
-   Meeting scheduled, completed or cancelled.
-   Note added.
-   List membership changed.
-   Enrichment or verification completed.
-   Owner changed.

### Requirements

  -----------------------------------------------------------------------
  ID                      Requirement             Priority
  ----------------------- ----------------------- -----------------------
  ACT-01                  Show chronological      Must
                          contact activity.       

  ACT-02                  Show company activity.  Must

  ACT-03                  Allow manual notes and  Must
                          call activities.        

  ACT-04                  Create relevant system  Must
                          activities              
                          automatically.          

  ACT-05                  Record timestamp and    Must
                          actor/source.           

  ACT-06                  Link activity to        Should
                          related email, meeting, 
                          campaign or job.        

  ACT-07                  Preserve activity       Must
                          history.                
  -----------------------------------------------------------------------

### Suggested model

``` text
Activity
- id
- subject_type       # contact or company
- subject_id
- activity_type
- title
- description
- occurred_at
- actor_type
- actor_id
- source
- related_entity_type
- related_entity_id
- metadata
- created_at
```

### Pros

-   Gives users context before contacting a prospect.
-   Improves team handoffs.
-   Provides consistent history across CRM and marketing.
-   Helps troubleshoot automation and data changes.

### Cons / trade-offs

-   Activity volume can grow rapidly.
-   Timeline queries need indexing and pagination.
-   Email/call content needs access and retention controls.
-   Duplicate event ingestion can create repeated entries.

### Mitigations

-   Paginate and filter timelines.
-   Deduplicate events using event IDs/idempotency keys.
-   Define retention and access policies.
-   Link to large content records instead of copying content into
    activities.

## 6. End-to-End Workflow

``` text
Lead / Contact Acquisition
        |
        v
Data Normalization
        |
        v
Duplicate Detection
        |
        +------------------------------+
        |                              |
        v                              v
Create / Update CRM Record        Duplicate Review
        |
        +------------------------------+
        |                              |
        v                              v
Email Verification              Contact / Company Enrichment
        |                              |
        +---------------+--------------+
                        |
                        v
               Data Quality Summary
                        |
                        v
                  ICP Scoring
                        |
                        v
                 Central CRM
                        |
             +----------+----------+
             |                     |
             v                     v
        Company CRM           Lists / Segments
             |                     |
             +----------+----------+
                        |
                        v
             Future Email Marketing
```

### Workflow rules

-   A contact can be created even if verification or enrichment is
    unavailable.
-   Verification and enrichment run asynchronously and may run in
    parallel after normalization/deduplication.
-   A provider failure must not block CRM access.
-   An invalid email does not make the contact useless for non-email CRM
    activities.
-   `catch_all`, `risky` and `unknown` are not confirmed-valid results.
-   Campaign sending re-checks suppression and eligibility at send time.
-   Dynamic segment membership changes as source data changes; campaign
    enrollment must define whether it uses a one-time evaluation or
    ongoing evaluation.
-   Every background job exposes status and failure reason.

## 7. Technical Architecture

### Principles

1.  CRM is the source of truth for contact and company identity.
2.  Research, verification, import and campaign enrollment have separate
    lifecycles.
3.  Long-running work is asynchronous.
4.  Provider integrations use adapters.
5.  Important state changes are auditable.
6.  Jobs are idempotent and safe to retry.
7.  External failures do not corrupt core CRM records.
8.  Data provenance is retained.

### Suggested service boundaries

``` text
AcquisitionService
  - manual create
  - CSV import
  - API ingestion

NormalizationService
  - email, phone and domain normalization

DeduplicationService
  - contact/company matching
  - duplicate review
  - merge

EmailVerificationService
  - provider selection and adapters
  - result normalization
  - freshness and retry policy

EnrichmentService
  - contact/company enrichment
  - research orchestration
  - ICP scoring

ContactService
CompanyService
RelationshipService
ListService
SegmentService
ActivityService
AuditService
```

These are logical modules, not a requirement to deploy microservices. A
modular monolith is a reasonable starting point if it matches the
current application architecture.

### Background jobs

Use workers for CSV imports, bulk deduplication, bulk verification, bulk
enrichment and expensive segment recalculation.

Each job should record: - Job ID and type. - Entity or batch ID. -
Status. - Attempt count. - Created, started and completed timestamps. -
Error code and safe error message. - Idempotency key.

### Suggested domain events

``` text
contact.created
contact.updated
contact.duplicate_detected
contact.merged
company.created
company.updated
email_verification.requested
email_verification.completed
enrichment.requested
enrichment.completed
icp_score.calculated
list.membership_changed
segment.evaluated
activity.created
```

A transactional outbox is recommended if reliable event publication
across database commits and background queues is required.

## 8. Suggested Database Entities

  -----------------------------------------------------------------------
  Entity                              Purpose
  ----------------------------------- -----------------------------------
  `contacts`                          Person-level CRM records

  `companies`                         Organization-level records

  `contact_company_relationships`     Contact/company relationships

  `contact_emails`                    Multiple email addresses, if
                                      supported

  `email_verification_results`        Verification history and provider
                                      responses

  `enrichment_jobs`                   Enrichment execution status

  `enrichment_results`                Enriched fields and analysis

  `research_sources`                  Provenance for research claims

  `icp_profiles`                      Configurable ICP definitions

  `icp_scores`                        Score and score breakdown

  `import_jobs`                       CSV/bulk ingestion jobs

  `import_rows`                       Row-level import outcomes, if
                                      needed

  `duplicate_candidates`              Possible duplicate pairs and
                                      evidence

  `contact_lists`                     Static list definitions

  `contact_list_memberships`          Static membership

  `segments`                          Dynamic segment definitions

  `activities`                        Contact/company timeline

  `audit_logs`                        User and system change history

  `outbox_events`                     Reliable event publication, if
                                      adopted
  -----------------------------------------------------------------------

### Decisions for technical design

-   Can a contact have multiple email addresses?
-   Can a contact have multiple company relationships over time?
-   Are leads migrated into contacts or retained as a separate
    acquisition entity?
-   Are custom fields required in the first release?
-   How are raw provider responses retained?
-   Are dynamic segments evaluated live, cached or materialized?

## 9. API Requirements

The following routes are illustrative and must be aligned with existing
API conventions.

### Contacts

``` http
POST   /contacts
GET    /contacts
GET    /contacts/{contact_id}
PATCH  /contacts/{contact_id}
DELETE /contacts/{contact_id}       # Prefer archive semantics
POST   /contacts/{contact_id}/merge
```

### Companies

``` http
POST  /companies
GET   /companies
GET   /companies/{company_id}
PATCH /companies/{company_id}
POST  /companies/{company_id}/contacts
```

### Import

``` http
POST /contacts/import
GET  /imports/{import_id}
GET  /imports/{import_id}/errors
POST /imports/{import_id}/retry
```

### Verification

``` http
POST /contacts/{contact_id}/verify-email
POST /contacts/bulk/verify-email
GET  /contacts/{contact_id}/email-verification
```

### Enrichment

``` http
POST /contacts/{contact_id}/enrich
POST /companies/{company_id}/enrich
POST /contacts/bulk/enrich
GET  /enrichment-jobs/{job_id}
```

### Lists and segments

``` http
POST   /lists
GET    /lists
GET    /lists/{list_id}
POST   /lists/{list_id}/contacts
DELETE /lists/{list_id}/contacts/{contact_id}

POST /segments
GET  /segments
GET  /segments/{segment_id}
POST /segments/{segment_id}/preview
```

### Activities

``` http
GET  /contacts/{contact_id}/activities
POST /contacts/{contact_id}/activities
GET  /companies/{company_id}/activities
POST /companies/{company_id}/activities
```

Bulk endpoints should return job IDs rather than hold requests open
until processing completes. List endpoints should support pagination and
permission-aware filtering.

## 10. User Experience Requirements

### Contact list

Recommended columns: - Name, email, company, job title. - Verification
status. - ICP score. - Lifecycle status. - Owner, source and last
activity.

Users can search, filter, sort, select multiple contacts, run bulk
verification/enrichment, add to lists and export where permitted.

### Contact detail

1.  Identity and key fields.
2.  Company relationship.
3.  Verification status and history.
4.  Enrichment and research summary.
5.  ICP score and explanation.
6.  Lists and segments.
7.  Activity timeline.
8.  Audit history, subject to permissions.

### Company detail

1.  Company profile.
2.  Associated contacts.
3.  Enrichment and sources.
4.  Company activity.
5.  Owner and audit history.

### Import experience

Upload → map columns → preview normalized data → review
errors/duplicates → select policy → confirm → track progress and
download errors.

### Verification/enrichment experience

Show current status, provider, last-checked time, staleness, failure
reason, bulk-job progress and usage where available.

## 11. Security, Privacy and Compliance

The platform processes personal and business contact information.
Requirements: - Role-based access control. - Secure storage of provider
API keys and credentials. - Encryption in transit and at rest where
supported. - No secrets or unnecessary personal data in logs. - Audit
who imported, changed, merged or exported records. - Support correction
and deletion workflows where required. - Define retention for provider
responses and research data. - Respect provider terms, source website
terms and applicable privacy laws. - Maintain suppression and
unsubscribe controls for future marketing. - Do not treat email
verification as consent to send marketing. - Restrict exports by
permission.

A legal/compliance review is required before enabling automatic
acquisition or outbound marketing in each target market.

## 12. Non-Functional Requirements

  -----------------------------------------------------------------------
  Area                                Requirement
  ----------------------------------- -----------------------------------
  Performance                         Paginate and index contact/company
                                      lists and timelines.

  Scalability                         Large imports and bulk jobs run
                                      asynchronously.

  Reliability                         Jobs are idempotent and retryable.

  Observability                       Measure job status, failures,
                                      provider latency and usage.

  Security                            Provider credentials are secure and
                                      never exposed to clients.

  Auditability                        Important user/system changes are
                                      traceable.

  Data integrity                      Relationships and activities
                                      survive merges.

  Extensibility                       New providers can be added through
                                      adapters.

  Maintainability                     Business rules live in
                                      service/domain modules, not route
                                      handlers.

  Usability                           Errors explain what happened and
                                      what users can do next.
  -----------------------------------------------------------------------

Set numeric uptime, throughput and latency targets after measuring the
current system and agreeing on service-level objectives.

## 13. Analytics and Success Metrics

### Acquisition

-   Records acquired by source.
-   Import completion and failure rates.
-   Duplicate detection and merge rates.

### Data quality

-   Percentage of contacts with an email.
-   Verification status distribution.
-   Company association coverage.
-   Required-field completeness.
-   Enriched fields with provenance.
-   Stale verification percentage.

### Enrichment

-   Completion, partial and failure rates.
-   Average enrichment time.
-   Provider cost per enriched record.
-   ICP score distribution.

### CRM usage

-   Active contacts and companies.
-   Contacts per company.
-   List creation and usage.
-   Segment evaluation time.
-   Activity volume.
-   Duplicate review backlog.

Establish baselines in the first release. Optimize for reliable and
explainable data, not artificially high `valid` or ICP-score
percentages.

## 14. Risks and Mitigations

  -----------------------------------------------------------------------
  Risk                    Impact                  Mitigation
  ----------------------- ----------------------- -----------------------
  Providers disagree      Inconsistent status     Normalize while
                                                  retaining provider
                                                  details/history.

  Provider outage         Processing delays       Retry safely, expose
                                                  job state and allow
                                                  configured fallback.

  Provider cost growth    Higher operating cost   Cache fresh results,
                                                  deduplicate first and
                                                  report usage.

  False-positive          Incorrect merge         Conservative matching
  duplicate                                       and human review.

  Inaccurate AI research  Misleading decisions    Store sources, label
                                                  inference and allow
                                                  correction.

  Enrichment overwrites   Loss of CRM data        Field-level source
  trusted data                                    precedence and conflict
                                                  review.

  Dynamic segments are    Poor UX                 Index, limit and
  slow                                            cache/materialize where
                                                  justified.

  Import inconsistency    Dirty CRM               Shared ingestion,
                                                  validation and
                                                  normalization.

  Migration regression    Existing workflows      Staged migration,
                          break                   compatibility mapping
                                                  and regression tests.

  Personal data           Legal/security risk     Access, retention,
  mishandling                                     deletion and
                                                  source-compliance
                                                  controls.
  -----------------------------------------------------------------------

## 15. Overall Approach: Pros and Cons

### Pros

1.  **Single source of truth:** Contacts and companies are centrally
    managed rather than copied into campaigns.
2.  **Provider flexibility:** Vendors can change without rewriting
    business workflows.
3.  **Better data quality:** Normalization and deduplication precede
    paid processing.
4.  **B2B and B2C support:** Contacts may be independent or associated
    with companies.
5.  **Reusable audiences:** Lists and segments serve multiple workflows.
6.  **Explainability:** Sources, timestamps and AI-inferred fields are
    distinguishable.
7.  **Incremental delivery:** The team can improve the current
    application without a full rewrite.
8.  **Extensibility:** Future campaigns, sales opportunities and
    channels can reuse the CRM.

### Cons and costs

1.  **Domain complexity:** Separate entities and lifecycles require
    careful modeling.
2.  **Migration effort:** Existing lead records and dependencies need a
    migration strategy.
3.  **Provider costs:** Verification and enrichment introduce
    usage-based expenses.
4.  **Operational complexity:** Jobs, retries, quotas and monitoring
    require investment.
5.  **Data ambiguity:** External sources can be incomplete or
    conflicting.
6.  **Segment performance:** Dynamic filters can become expensive at
    scale.
7.  **UX effort:** Import review, duplicate management and provenance
    need thoughtful interfaces.
8.  **Compliance obligations:** Acquisition and processing of personal
    data require policies and controls.

### Assessment

The benefits outweigh the costs if the product is intended to become a
multi-source lead and CRM platform. The main risk is attempting to
implement everything simultaneously. A phased rollout, conservative
automation and strong data-quality foundations reduce that risk.

## 16. Delivery Roadmap

### Phase 0 --- Architecture and discovery

-   Review current lead schema and LeadService dependencies.
-   Decide whether `leads` become `contacts`, map to contacts, or remain
    an acquisition-stage entity.
-   Decide contact/company relationship cardinality.
-   Confirm provider contracts, pricing and API limits.
-   Confirm privacy, retention and access requirements.
-   Produce database migration and API design.

**Exit:** approved domain model, migration plan, provider interface and
API contract.

### Phase 1 --- Acquisition and data quality

-   Manual contact creation.
-   CSV import, mapping and preview.
-   Shared normalization.
-   Exact duplicate detection.
-   Import job tracking.
-   Acquisition source tracking.
-   Basic contact and company CRUD.

**Exit:** users can import and manage normalized, deduplicated contacts
and companies.

### Phase 2 --- Email verification

-   Internal syntax/domain checks.
-   First external provider adapter.
-   Normalized result model.
-   Single and bulk verification.
-   Freshness and retry policy.
-   Provider usage tracking.
-   CRM status display and filtering.

**Exit:** users can verify addresses and see auditable outcomes.

### Phase 3 --- Enrichment and ICP

-   Company and contact enrichment.
-   Research job orchestration.
-   Source and timestamp tracking.
-   AI research summary.
-   Configurable ICP profile.
-   Score calculation and explanation.

**Exit:** users can enrich records and understand where data and scores
came from.

### Phase 4 --- CRM experience

-   Contact and company detail pages.
-   Contact-company relationships.
-   Search and filtering.
-   Activity timeline.
-   Notes and manual activities.
-   Duplicate review and merge.

**Exit:** B2B and B2C records can be managed with useful interaction
history.

### Phase 5 --- Lists and segmentation

-   Static lists.
-   Dynamic segment builder.
-   AND/OR rules.
-   Audience preview.
-   Segment evaluation/performance controls.
-   Campaign audience integration contract.

**Exit:** users can build reusable audiences from current CRM data.

### Phase 6 --- Marketing integration

-   Select CRM lists and segments in campaigns.
-   Eligibility and suppression checks.
-   Audience snapshot rules.
-   Campaign enrollment integration.
-   Email activity feedback into CRM.

**Exit:** marketing consumes CRM audiences without creating a separate
source of truth for contacts.

## 17. Testing Strategy

### Unit tests

-   Normalization.
-   Duplicate matching.
-   Provider response mapping.
-   Verification freshness.
-   ICP scoring.
-   Segment rule evaluation.
-   Contact/company relationships.
-   Activity deduplication.

### Integration tests

-   CSV import with valid, invalid and duplicate rows.
-   Provider success, timeout, quota and malformed responses.
-   Partial enrichment.
-   Contact/company creation and update.
-   List membership and segment evaluation.
-   Activity creation from system events.

### End-to-end scenario

1.  Import a CSV with valid, invalid and duplicate rows.
2.  Confirm preview and row-level outcomes.
3.  Verify a contact using a provider test response.
4.  Enrich the contact and associated company.
5.  Confirm provenance and ICP score.
6.  View contact and company pages.
7.  Add the contact to a static list.
8.  Create a dynamic segment and verify membership.
9.  Add a note and confirm it appears in the timeline.

### Resilience tests

-   Provider outage.
-   Worker restart during a bulk job.
-   Duplicate job delivery.
-   Retry exhaustion.
-   Concurrent imports containing the same email.
-   Merge records with related activities.
-   Large segment evaluation.

## 18. Open Product and Engineering Decisions

1.  Should the existing `leads` table be migrated into `contacts`, or
    remain a separate acquisition object?
2.  Can a contact have multiple email addresses in the first release?
3.  Can a contact have multiple company relationships over time?
4.  Which verification provider is first for production?
5.  Is provider fallback automatic or user-triggered?
6.  What is the default verification freshness period?
7.  Which fields are required to create a contact?
8.  Which duplicate cases can be auto-merged?
9.  Which enrichment providers are in the first release?
10. Which ICP criteria are customer-configurable?
11. Are dynamic segments live, cached or materialized?
12. Do lists support companies as well as contacts in v1?
13. What retention rules apply to provider responses and research
    sources?
14. Which roles can export, merge, enrich or verify?
15. How will existing campaigns and email history map to CRM contact
    IDs?

## 19. Definition of Done

The foundation is ready for the next marketing phase when: - Contacts
and companies have stable documented data models. - Manual and CSV
acquisition work. - Normalization and duplicate detection are
consistently applied. - Import progress and errors are visible. -
Verification works through a provider-independent interface. -
Verification outcomes and provider history are stored. - Enrichment jobs
are asynchronous and observable. - Research provenance is available and
AI inference is labeled. - ICP scores are explainable. - B2B and B2C
workflows are supported. - Static lists and dynamic segments work. -
Contact and company activity timelines are available. - Access control,
audit and retention rules are defined. - Existing lead/campaign
workflows have an approved compatibility or migration path. - Automated
tests cover success, failure and retry cases.

## 20. Final Recommendation

Build this as a staged extension of the current application, not a
complete rewrite.

Recommended order: 1. Acquisition. 2. Normalization and deduplication.
3. CRM contact/company foundation. 4. Email verification. 5. Enrichment
and ICP scoring. 6. Activity timeline. 7. Lists and dynamic
segmentation. 8. Email marketing and campaign integration.

Verification and enrichment can run independently and in parallel after
normalization and duplicate detection.

**The CRM should own contact and company identity. Verification,
enrichment, research, activities, lists and campaign enrollments should
be related capabilities with their own records and lifecycles.**

This foundation will make provider integrations replaceable, data
quality measurable and future marketing automation easier to extend
without overloading a single lead-status field.

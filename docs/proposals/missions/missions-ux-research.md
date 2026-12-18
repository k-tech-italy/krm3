# KRM³ — Missions, Expenses & Reimbursements

## UX Research & Product Discovery

## 1. Overview

### Purpose

This document consolidates the findings gathered during UX research and product discovery sessions for the redesign of the Missions, Expenses and Reimbursements areas of KRM³.

It provides a shared reference for user needs, existing workflows, usability issues, business rules, open product decisions and design proposals.

### Objectives

- Improve the usability of mission, expense and reimbursement management workflows.
- Reduce manual and repetitive administrative operations.
- Improve UX consistency across the application.
- Identify functional requirements and opportunities for automation.

### Scope

- Navigation and information architecture.
- Business trips and internal expense management.
- Expense creation, review and editing.
- Supporting document management.
- Search, filtering and data organisation.
- Reimbursement management.
- Mission and reimbursement reporting.

Additional reporting and automation requirements emerged during the research sessions. Their scope and implementation priorities remain subject to product alignment.

This document is intended to evolve throughout the research and design process.

## 2. Research Sessions

### 2.1 Research methodology

The research combines discussions with existing KRM³ users, exploration of current administrative workflows, and guided reviews of UX design proposals through Figma and an interactive HTML prototype.

The sessions aim to identify usability issues, understand existing business processes, gather feedback on proposed solutions and uncover additional product requirements.

### 2.2 Session log

| Session | Date             | Focus                                                                                      |
| ------- | ---------------- | ------------------------------------------------------------------------------------------ |
| S-01    | 14 December 2026 | Navigation, mission management, expense creation, payment methods and supporting documents |
| S-02    | 16 December 2026 | Expense review, filtering, reimbursement management, reporting and automation              |

Further research sessions will be documented as the project progresses.

## 3. Current Workflows

Mission, expense, reimbursement and related reporting activities are currently managed through Django Admin, without a dedicated application interface.

### 3.1 Mission Management

Missions are currently created by administrators and provide the organisational context for associated expenses.

Two business scenarios were identified during the research sessions:

- Business trips, associated with travel activities.
- Internal expense records, associated with non-travel-related expenses.

The need to explicitly distinguish between these scenarios within the mission creation workflow emerged during the first research session.

### 3.2 Expense Management

Employees can register expenses and upload supporting documents.

Expenses are associated with missions and identified by a unique ID. Administrators review expense information, supporting documents and reimbursable amounts.

Expense association requires manual verification, particularly when multiple potential associations exist within the same period.

During the second research session, expense registration was identified as a primary user activity.

### 3.3 Reimbursement Management

At the end of each month, administrators review expenses that have not yet been reimbursed, verify the associated information and manually adjust reimbursable amounts where necessary.

Reimbursements are subsequently created based on the reviewed expenses.

### 3.4 Reporting

Mission and reimbursement information is currently accessible through Django Admin interface fields rather than downloadable report documents.

Administrative users carry out manual activities to prepare PDF documents, assign appropriate filenames and reconcile reimbursement information with bank statements.

The required report formats, generation workflows and reporting frequency need further investigation.

## 4. Research Findings

The following findings consolidate user feedback, reported usability issues, workflow requirements and opportunities identified during the research sessions.

Proposed solutions are subject to further UX validation and, where applicable, product approval.

### 4.1 Navigation & Information Architecture

| ID     | Finding                                                                            | User need                                                                | Source |
| ------ | ---------------------------------------------------------------------------------- | ------------------------------------------------------------------------ | ------ |
| NAV-01 | Timesheet is the most frequently accessed section.                                 | Place Timesheet before Missions.                                         | S-01   |
| NAV-02 | The release changelog is currently presented as an application tab.                | Separate release information from operational navigation.                | S-01   |
| NAV-03 | Users would benefit from direct access to frequently used functionality.           | Provide shortcuts through a welcome page.                                | S-01   |
| NAV-04 | Mission-related information and Timesheet reports are accessed in different areas. | Establish a clear and consistent information architecture for reporting. | S-02   |

### 4.2 Mission Management

| ID     | Finding                                                                                                           | User need                                                                                              | Source     |
| ------ | ----------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ | ---------- |
| MIS-01 | The destination city is important for identifying business trips. Users commonly include it in the mission title. | Make the destination immediately recognisable in mission lists and details.                            | S-01       |
| MIS-02 | Business trips and internal expense records represent different administrative scenarios.                         | Explicitly distinguish between the two types during mission creation and consultation.                 | S-01, S-02 |
| MIS-03 | Multiple records within the same period can make expense association ambiguous.                                   | Support reliable identification and verification of the associated mission or internal expense record. | S-02       |

### 4.3 Expense Management

| ID     | Finding                                                                                                                           | User need                                                                                                 | Source |
| ------ | --------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- | ------ |
| EXP-01 | Expense registration was identified as a primary user activity, while the current design proposal starts from mission management. | Explore a more direct expense creation entry point.                                                       | S-02   |
| EXP-02 | The current expense registration process requires manual saving, including when OCR is involved.                                  | Reduce manual interactions and explore automated saving where appropriate.                                | S-01   |
| EXP-03 | Travel expense policies include daily and individual expense limits.                                                              | Clearly communicate when applicable limits are exceeded.                                                  | S-01   |
| EXP-04 | Existing payment options do not adequately represent all required payment scenarios.                                              | Distinguish personal and company payments and support relevant payment methods, including bank transfers. | S-01   |
| EXP-05 | Receipt information does not always allow reliable automatic association with a mission.                                          | Support manual review and correction of suggested associations.                                           | S-02   |

### 4.4 Supporting Document Management

| ID     | Finding                                                                                        | User need                                                                  | Source     |
| ------ | ---------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------- | ---------- |
| DOC-01 | Supporting documents need to be opened individually for verification.                          | Provide a quickly accessible document preview within the expense workflow. | S-01       |
| DOC-02 | Different supporting document types are required, including receipts and invoices.             | Provide appropriate document classification and validation.                | S-01       |
| DOC-03 | Document requirements may vary by expense category and country.                                | Support configurable document requirements rather than hardcoded rules.    | S-01       |
| DOC-04 | Uploaded documents require consistent filenames.                                               | Provide automatic document renaming.                                       | S-01       |
| DOC-05 | Image resolution and the ability to attach multiple documents were raised during the sessions. | Investigate document quality, attachment limits and multiple-file support. | S-01, S-02 |

### 4.5 Search, Filtering & Organisation

| ID     | Finding                                                                                                         | User need                                                                                | Source |
| ------ | --------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------- | ------ |
| FIL-01 | Users need to distinguish expenses that have already been included in a reimbursement from those that have not. | Provide filtering based on reimbursement status.                                         | S-02   |
| FIL-02 | Users need to locate missions and expenses using different attributes.                                          | Support filtering by city, status, expense category and document type, where applicable. | S-02   |
| FIL-03 | Reusable filters were explored during the design review.                                                        | Evaluate the usefulness of saved filter configurations.                                  | S-02   |
| FIL-04 | Existing classifications may not cover all expense and document scenarios.                                      | Provide an appropriate Other option where necessary.                                     | S-02   |

### 4.6 Reimbursement Management

| ID     | Finding                                                                                                                                  | User need                                                                                 | Source |
| ------ | ---------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------- | ------ |
| REI-01 | Administrators can manually adjust the reimbursable amount of an expense. This interaction is missing from the current design prototype. | Provide an accessible way for authorised users to review and modify reimbursable amounts. | S-02   |
| REI-02 | Reimbursement creation is part of the end-of-month administrative workflow.                                                              | Support efficient review and selection of expenses that have not yet been reimbursed.     | S-02   |
| REI-03 | Administrators need to identify the mission or internal expense record associated with a reimbursement.                                  | Preserve clear associations between reimbursements and their underlying expense records.  | S-02   |

### 4.7 Reporting & Automation

| ID     | Finding                                                                                      | User need                                                                          | Source |
| ------ | -------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- | ------ |
| REP-01 | Preparing and renaming mission and reimbursement PDFs requires manual work.                  | Explore automated PDF generation with consistent document naming.                  | S-02   |
| REP-02 | Administrative reimbursement reporting is distinct from individual reimbursement management. | Support aggregated reporting across missions, resources and reimbursement amounts. | S-02   |
| REP-03 | Reimbursement information is manually reconciled with bank statements.                       | Investigate opportunities to simplify administrative reconciliation.               | S-02   |
| REP-04 | Users expressed interest in analysing expenditure by category and cost centre.               | Explore additional reporting and cost analysis capabilities.                       | S-02   |

### 4.8 Additional Findings Outside the Current Scope

| ID     | Finding                                                                                  | Source |
| ------ | ---------------------------------------------------------------------------------------- | ------ |
| EXT-01 | Users would benefit from restoring an annual availability view for individual resources. | S-02   |

Additional findings outside the Missions redesign scope should be evaluated separately as part of future product planning.

## 5. Business Rules & Open Decisions

### 5.1 Reported Business Rules

The following business rules were reported during the research sessions. They describe the current understanding of the administrative processes and must be confirmed before being translated into functional requirements.

| ID    | Business rule                                                                                                               | Source     |
| ----- | --------------------------------------------------------------------------------------------------------------------------- | ---------- |
| BR-01 | Missions and internal expense records are created by administrators.                                                        | S-01       |
| BR-02 | Employees can register expenses.                                                                                            | S-01       |
| BR-03 | Business trips and internal expense records represent distinct business scenarios.                                          | S-01, S-02 |
| BR-04 | Business trips cannot overlap, while internal expense records may coexist with a business trip under certain circumstances. | S-02       |
| BR-05 | Travel expenses are subject to a reported daily reimbursement limit as well as individual expense limits.                   | S-01       |
| BR-06 | Personal payments and company payments must be distinguished.                                                               | S-01       |
| BR-07 | Supporting document requirements may depend on the expense category and applicable country-specific regulations.            | S-01       |
| BR-08 | Administrators can manually adjust the reimbursable amount of an expense.                                                   | S-02       |
| BR-09 | Individual reimbursements and administrative reimbursement reports serve different purposes.                                | S-02       |

### 5.2 Open Product & Business Decisions

The following topics require further clarification or stakeholder alignment. Proposed solutions should not be considered approved requirements until the corresponding decisions have been made.

#### Mission Management

| ID    | Open decision                                                                                                                             | Related findings |
| ----- | ----------------------------------------------------------------------------------------------------------------------------------------- | ---------------- |
| BD-01 | Define the functional differences between business trips and internal expense records, including required fields, duration and lifecycle. | MIS-02           |
| BD-02 | Clarify overlap restrictions and the circumstances under which business trips and internal expense records may coexist.                   | MIS-03           |
| BD-03 | Define how expenses should be associated with missions, including automatic suggestions, manual selection and correction.                 | MIS-03, EXP-05   |

#### Expense & Reimbursement Management

| ID    | Open decision                                                                                                          | Related findings |
| ----- | ---------------------------------------------------------------------------------------------------------------------- | ---------------- |
| BD-04 | Define daily and individual expense limits, their configurability, exceptions and behaviour when a limit is exceeded.  | EXP-03           |
| BD-05 | Define supported payment methods for personal and company expenses, including debit cards and bank transfers.          | EXP-04           |
| BD-06 | Clarify whether cash restrictions apply to expense payments, reimbursement payments or both.                           | EXP-04           |
| BD-07 | Define permissions, validation rules and recalculation behaviour for manually adjusted reimbursable amounts.           | REI-01           |
| BD-08 | Define the expected OCR and autosave workflow, including validation, user confirmation and incomplete expense records. | EXP-02           |

#### Supporting Document Management

| ID    | Open decision                                                                                                                                              | Related findings |
| ----- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------- |
| BD-09 | Define supported document types, mandatory documentation requirements and possible exceptions, including whether the No document option should be removed. | DOC-02           |
| BD-10 | Determine how country-specific and expense-category-specific document requirements should be configured.                                                   | DOC-03           |
| BD-11 | Determine whether multiple supporting documents can be attached to a single expense.                                                                       | DOC-05           |
| BD-12 | Define supported file formats, maximum file sizes, image resolution requirements and document naming conventions.                                          | DOC-04, DOC-05   |

#### Reporting & Automation

| ID    | Open decision                                                                                                                                    | Related findings |
| ----- | ------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------- |
| BD-13 | Define the required mission and reimbursement report types, their contents, templates and intended users.                                        | REP-01, REP-02   |
| BD-14 | Determine the triggers and frequency of report generation, including whether reports should be generated automatically at the end of each month. | REP-01, REP-02   |
| BD-15 | Define PDF naming conventions and download requirements.                                                                                         | REP-01           |
| BD-16 | Evaluate the scope of bank statement reconciliation and potential automation.                                                                    | REP-03           |
| BD-17 | Evaluate the need for additional expenditure analysis, including expense categories and cost centres.                                            | REP-04           |

#### Navigation & Product Scope

| ID    | Open decision                                                                                                                                 | Related findings               |
| ----- | --------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------ |
| BD-18 | Determine where mission-related and reimbursement reports should be located within the application.                                           | NAV-04                         |
| BD-19 | Confirm whether extended reporting and automation capabilities should be included in the current Missions initiative or addressed separately. | REP-01, REP-02, REP-03, REP-04 |

### 5.3 Decision Management

All decisions listed above are currently open unless explicitly confirmed by the relevant stakeholders.

Decisions should be progressively documented using the following statuses:

- **Open:** Requires further investigation or discussion.
- **Pending confirmation:** A proposed decision is awaiting stakeholder approval.
- **Decided:** The decision has been confirmed and documented.
- **Deferred:** The decision has been postponed or moved outside the current scope.

Relevant UX proposals and functional requirements should be updated following the resolution of these decisions.

## 6. UX Design Proposals

The following design proposals represent the current direction of the Missions UX initiative.

The interactive HTML prototype and Figma design are used to explore user flows, visual consistency and interaction patterns. They are not intended to represent final implementation specifications.

### 6.1 Current Design Status

| Area                     | Design proposal                                                                            | Status                          | Related findings       |
| ------------------------ | ------------------------------------------------------------------------------------------ | ------------------------------- | ---------------------- |
| Navigation               | Consistent application navigation, page structure and section tabs.                        | Designed — requires adjustments | NAV-01, NAV-02, NAV-04 |
| Welcome page             | Direct access to frequently used functionality.                                            | To explore                      | NAV-03                 |
| Business trips           | Dedicated list with sorting, filtering, column visibility and row actions.                 | Prototyped                      | MIS-01, MIS-02         |
| Mission creation         | Dedicated creation and editing forms.                                                      | Prototyped — requires revision  | MIS-01, MIS-02         |
| Mission details          | Dedicated page displaying mission information, summary indicators and associated expenses. | Prototyped                      | MIS-01, MIS-03         |
| Expense creation         | Modal-based form with structured information, payment details and supporting documents.    | Prototyped — requires revision  | EXP-01–EXP-05          |
| Expense details          | Dedicated expense consultation, editing and duplication interactions.                      | Prototyped — requires revision  | REI-01, DOC-01         |
| Supporting documents     | Document upload, document classification and attachment handling.                          | Partially prototyped            | DOC-01–DOC-05          |
| Filtering                | Advanced filters and saved filter configurations.                                          | Prototyped — requires revision  | FIL-01–FIL-04          |
| Reimbursement creation   | Bulk expense selection and reimbursement confirmation workflow.                            | Prototyped                      | REI-02, REI-03         |
| Reimbursement management | Dedicated reimbursement list, details and editing interactions.                            | Prototyped                      | REI-01–REI-03          |
| Reporting                | Dedicated report generation and download workflows.                                        | To explore                      | REP-01–REP-04          |

### 6.2 Design Considerations

The initial design proposal follows a mission-oriented workflow, reflecting the existing Django Admin structure.

However, expense registration was identified as a primary user activity during the second research session.

Further exploration should therefore evaluate:

- Direct expense creation from the expense list.
- Mission-oriented and expense-oriented entry points.
- Differences between employee and administrator workflows.
- Navigation between associated missions, expenses and reimbursements.

Design iterations should preserve consistency across the application while adapting to the needs of different user roles.

### 6.3 Design Validation

The current proposals have been presented and discussed during research sessions but have not yet undergone formal usability testing.

Further validation should focus on task efficiency, clarity of navigation, error prevention and support for existing administrative workflows.

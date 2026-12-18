# Frontend Modernization & Unification

## Context

KRM3 currently combines React, Django templates and HTMX, with the React frontend maintained as a separate Git repository integrated into the main repository through a Git submodule.

The current architecture introduces challenges related to:

- Frontend and backend development workflows.
- Consistency across application modules.
- Internationalization and localisation.
- Maintainability and technical debt.
- Reusability of UI components.
- Dependency management and compatibility.
- Progressive development of new features.

A preliminary technical assessment has identified that a significant portion of the desired frontend stack is already in place. Therefore, a selective modernization approach is proposed rather than a complete frontend rewrite.

## Objectives

- Progressively consolidate and unify the frontend architecture.
- Simplify frontend development workflows.
- Reduce technical debt and architectural coupling.
- Establish a modern, maintainable and reusable frontend foundation.
- Improve internationalization across the application.
- Evaluate and progressively adopt a shared Design System.
- Improve consistency, usability and accessibility across application modules.
- Preserve existing functionality, data integrity and business logic throughout the migration.
- Enable incremental delivery of functional improvements.

## Migration Strategy

The modernization will follow an incremental, test-guided approach.

Before introducing significant architectural or technological changes, the existing application behaviour must be established through an appropriate regression testing baseline.

Each migration increment must preserve functional parity unless a change in behaviour has been explicitly defined and approved as part of the redesign.

The guiding principles are:

- Modernize the implementation while preserving existing behaviour.
- Validate each significant change before proceeding with the next increment.
- Prioritize improvements that provide measurable technical or functional benefits.
- Avoid unnecessary refactoring of components that will be replaced during subsequent redesigns.
- Keep the application operational throughout the migration.
- Separate technical changes from intentional functional and UX improvements whenever possible.

Testing and regression prevention are cross-cutting requirements throughout all phases.

## Proposed Technology Stack

The proposed technology stack builds on the existing KRM3 implementation, retaining established technologies where appropriate and introducing targeted improvements to security, compatibility, maintainability and development efficiency.

The proposal aims to align KRM3 with modern React development practices and the technologies recommended across WFP projects, where applicable.

| Technology           | Current stack                                              | Proposed stack                                                       | Proposed action      |
| -------------------- | ---------------------------------------------------------- | -------------------------------------------------------------------- | -------------------- |
| React                | 18.3.1                                                     | React 19                                                             | Upgrade              |
| TypeScript           | 5.9.3 — strict mode                                        | 5.9.3 or compatible newer release — strict mode                      | Retain               |
| Build tooling        | Vite 7.3.1                                                 | Supported Vite 7.x; evaluate Vite 8                                  | Update               |
| Routing              | React Router 6.30.3                                        | Security-patched React Router; evaluate major upgrade                | Update               |
| Server state         | React Query 3.39.3                                         | TanStack Query v5                                                    | Upgrade              |
| Client state         | React state, Context and URL state                         | Existing mechanisms; Zustand if justified                            | Evaluate             |
| Styling              | Tailwind CSS 4.2.1                                         | Tailwind CSS v4 with shared semantic design tokens                   | Retain / Standardise |
| Design System        | Existing shared UI components                              | Company Design System based on shadcn/ui (private registry)          | Introduce            |
| Table management     | TanStack Table 8.21.3 via the shared `Krm3Table` component | Retain TanStack Table. Evaluate extending its use where appropriate. | Retain / Standardise |
| Form management      | React local state and custom validation                    | TanStack Form                                                        | Evaluate             |
| Icons                | Lucide React                                               | Lucide React                                                         | Retain               |
| Date management      | Moment.js                                                  | date-fns                                                             | Replace              |
| Calendar components  | React Datepicker                                           | React 19-compatible calendar components                              | Update / Evaluate    |
| HTTP client          | Axios 1.13.6                                               | Supported and security-patched Axios 1.x                             | Update               |
| Internationalisation | i18next and Django gettext                                 | i18next and Django gettext                                           | Retain / Standardise |
| Unit testing         | Vitest 3.2.4                                               | Supported and compatible Vitest release                              | Update               |
| Component testing    | React Testing Library                                      | React Testing Library                                                | Retain               |
| Backend testing      | pytest / pytest-django                                     | pytest / pytest-django                                               | Retain               |
| End-to-end testing   | Selenium                                                   | Selenium or Playwright                                               | Evaluate             |
| Package manager      | Yarn Classic                                               | pnpm                                                                 | Replace              |
| Runtime              | Node.js 22 in frontend CI                                  | Compatible Node.js LTS across development and CI                     | Standardise          |

Final dependency versions and technology selections must be validated against compatibility requirements, security advisories, maintenance status and project needs.

Existing technologies should be retained whenever they continue to meet the application's requirements. Technology replacement should be justified by tangible technical or operational benefits.

---

## Roadmap

### Phase 0 — Repository Unification

Evaluate the current Git submodule structure and the proposed integration of the frontend and backend into a single repository.

The objective is to simplify development workflows, reduce coordination overhead and improve consistency between frontend and backend changes, while maintaining a clear separation of responsibilities.

Repository unification requires development team approval.

#### Scope

- Evaluate the advantages and disadvantages of the current Git submodule structure.
- Assess the feasibility of a single repository.
- Review the impact on branching, pull requests and development workflows.
- Define a strategy for preserving Git history.
- Assess repository permissions and code ownership.
- Evaluate the impact on CI/CD, build and deployment processes.
- Record the current frontend and backend revisions and verify the existing automated tests before introducing repository changes.
- Define a migration and rollback strategy.
- Implement the repository integration if approved.

#### Proposed direction

Maintain the frontend and backend as separate implementation areas within a single repository, allowing independent development and build processes where appropriate.

The final repository structure and migration strategy must be agreed upon by the development team.

#### Validation

- Existing frontend and backend functionality remains unchanged.
- Development environments remain reproducible.
- Existing build and deployment processes continue to operate correctly.
- Automated tests and CI/CD quality gates remain functional, including the existing Selenium suite.
- Git history and release traceability are preserved according to the agreed strategy.

The resulting repository structure will provide the foundation for the testing and regression coverage improvements introduced in Phase 1. If repository unification is not approved, Phase 1 will proceed using the existing repository structure.

#### Expected outcome

A validated repository structure and development workflow, with reduced operational complexity if repository unification is approved.

#### Rationale & Benefits

**Technical Benefits**

- Simplify repository management by removing the need to synchronise separate repositories and manually update Git submodule references.
- Allow related frontend and backend changes to be reviewed, tested and integrated together, reducing the risk of incompatible revisions.
- Simplify development environment setup and CI/CD workflows while maintaining a clear separation between frontend and backend responsibilities.

**Business & Product Benefits**

- Reduce the time developers spend coordinating changes across repositories, allowing more time to be dedicated to product improvements.
- Simplify onboarding and day-to-day development workflows, reducing the operational effort required to maintain the application.
- Reduce the risk of integration issues delaying the delivery of fixes and new functionality.

**Preliminary effort estimation:** A more precise estimate will be provided in the next version.

### Phase 1 — Baseline & Regression Safety Net

Establish a reliable automated testing foundation to support dependency upgrades, technical improvements and progressive module migration.

#### Scope

- Assess existing unit, integration and end-to-end test coverage.
- Identify critical user journeys, API contracts and business rules.
- Establish a reproducible application baseline and record the revisions used to build it.
- Identify and document existing defects separately from migration-related regressions.
- Increase unit test coverage across the application, ensuring that existing business logic is covered by appropriate automated tests.
- Introduce missing characterisation, integration and regression tests for critical functionality.
- Review existing CI/CD quality gates and ensure that relevant automated checks run when frontend, backend or shared functionality is modified.
- Define criteria for verifying functional parity.

#### Testing strategy

Leverage and strengthen the existing testing infrastructure:

- Vitest for frontend unit and integration testing.
- React Testing Library for component and interaction testing.
- pytest for backend unit and integration testing.
- Selenium for end-to-end testing of critical user journeys.
- Existing pytest-django fixtures, Django live_server and PostgreSQL test database.
- Existing build, linting and TypeScript checks.

Particular attention should be given to increasing unit test coverage for business rules, calculations, validation logic, data transformations and application behaviour across both frontend and backend implementations.

All identified business logic should be protected by appropriate automated tests, using unit tests wherever the logic can be tested independently. Integration and end-to-end tests should complement this coverage by validating interactions between application layers and complete user workflows.

Critical areas include authentication, session management, CSRF, routing, internationalisation, permissions, Missions, Expenses, Reimbursements, Reports and Timesheets.

Coverage should be assessed against business logic and functional requirements rather than relying exclusively on an arbitrary code coverage percentage. A complete rewrite of the existing testing infrastructure is not required.

Inventory existing Selenium scenarios by user journey and record the assertions that establish functional parity.

#### Expected outcome

A reproducible application baseline supported by increased unit test coverage, automated regression tests and reliable CI/CD quality gates.

#### Rationale & Benefits

**Technical Benefits**

- Increase unit test coverage to protect existing business logic, calculations and validation rules against unintended behavioural changes.
- Detect regressions earlier by automatically validating changes at unit, integration and end-to-end levels.
- Make refactoring safer by providing immediate feedback when changes affect existing functionality.
- Improve the ability to identify and isolate defects without relying exclusively on manual testing.

**Business & Product Benefits**

- Reduce the time spent manually verifying existing functionality whenever a fix, improvement or new feature is introduced.
- Reduce the development and maintenance effort associated with identifying and correcting regressions.
- Support faster and more predictable delivery of product improvements by providing an automated way to verify existing functionality.
- Protect business continuity by reducing the risk of introducing errors into everyday workflows, calculations and reporting.

**Preliminary effort estimation:** A more precise estimate will be provided in the next version.

### Phase 2 — Frontend Stack Alignment & Modernization

Modernise and consolidate the existing React frontend by addressing dependency compatibility, security vulnerabilities, development tooling and implementation consistency.

The objective is to establish a secure, reliable and maintainable frontend technology stack aligned with modern React development practices and, where applicable, the technologies recommended across WFP projects.

The modernisation should build on the existing implementation, retaining technologies that continue to meet the application's requirements and avoiding unnecessary replacements.

#### Scope

- Review existing frontend dependencies, compatibility requirements and security vulnerabilities.
- Migrate React Query v3 to TanStack Query v5.
- Reorganise query definitions, mutations, query keys, caching and invalidation to establish consistent server state management.
- Upgrade React, React DOM and their type definitions to React 19.
- Resolve dependency compatibility issues and remove obsolete or redundant dependencies where appropriate.
- Apply relevant security updates to Axios, React Router and other affected dependencies.
- Align Node.js, TypeScript, Vitest and CI/CD tooling.
- Evaluate major upgrades of React Router and Vite based on compatibility, maintenance requirements and technical benefits.
- Migrate the React frontend from Yarn Classic to pnpm across local development, CI/CD and release builds.
- Standardise dependency installation and build processes.

#### Implementation strategy

Introduce dependency upgrades incrementally, ensuring compatibility and functional stability throughout the modernisation.

- Migrate to TanStack Query v5 before upgrading React to version 19.
- Use available migration tools and codemods where appropriate, reviewing behavioural changes manually.
- Establish consistent patterns for queries, mutations and cache management.
- Verify dependency compatibility before introducing major version upgrades.
- Validate reproducible dependency installation and build processes following the migration to pnpm.

#### Testing strategy

- Retain the existing automated testing infrastructure.
- Run unit, integration and end-to-end regression tests throughout the dependency upgrades.
- Adapt existing tests where necessary to maintain their reliability and coverage.
- Verify build, linting and TypeScript checks after significant changes.
- Preserve automated coverage of existing business logic and application behaviour.

#### Validation

- Existing React modules continue to operate correctly.
- Authentication, navigation, permissions and API contracts remain functional.
- Data fetching, caching and mutation behaviour remain consistent and reliable.
- Existing business logic and data integrity are preserved.
- Identified dependency vulnerabilities are addressed where compatible fixes are available.
- Automated tests, build and type checking pass successfully.
- Dependency installation and build processes remain reproducible across local development and CI/CD environments.
- The modernised frontend is successfully validated in the integration environment.

#### Expected outcome

A secure, modern and maintainable React frontend, supported by compatible dependencies, consistent development patterns and reliable build and testing processes.

#### Rationale & Benefits

**Technical Benefits**

- Improve application security by updating dependencies and addressing known vulnerabilities.
- Maintain compatibility with supported technologies, reducing the risk of outdated or incompatible dependencies.
- Adopt consistent and modern React development practices, aligned with the technologies recommended across WFP projects where applicable.
- Improve the reliability and consistency of data fetching, caching and server state management.
- Simplify dependency management and standardise development and build environments.

**Business & Product Benefits**

- Reduce the risk of security issues that could compromise application reliability or disrupt business operations.
- Reduce the time and effort developers spend resolving dependency conflicts, compatibility issues and environment inconsistencies.
- Facilitate collaboration and knowledge sharing across projects by adopting a more consistent technology stack.
- Support faster development of fixes and new functionality by maintaining a reliable and familiar technical foundation.
- Protect the long-term investment in KRM3 by reducing technological obsolescence and keeping the product easier to maintain and evolve.

**Preliminary effort estimation:** A more precise estimate will be provided in the next version.

---

### Phase 3 — API Implementation Refactoring

Refine the existing shared Axios client to establish a consistent and maintainable approach to communication between the frontend and backend.

The objective is to clearly separate HTTP communication, server state management and UI logic, while retaining the existing technologies.

#### Scope

- Standardise typed API responses and error handling, preserving the existing Django session, CSRF protection and payload conventions.
- Establish a clear separation between API functions, TanStack Query definitions, custom hooks and React components.
- Keep HTTP behaviour within the API layer and query keys, caching and invalidation within TanStack Query.
- Support request cancellation and timeouts where appropriate.
- Validate the shared approach through a representative read-and-save workflow to establish a reusable implementation pattern.

#### Validation

- Verify that data can be successfully retrieved and saved against the Django API.
- Verify consistent error handling and validation feedback.
- Preserve existing authentication, session behaviour, permissions and security mechanisms.
- Verify request cancellation where applicable.
- Ensure relevant automated tests pass successfully.

#### Expected outcome

A consistent, reliable and maintainable API implementation that simplifies communication between the frontend and backend.

#### Rationale & Benefits

**Technical Benefits**

- Improve code maintainability and testability through a clear separation of responsibilities.
- Reduce code duplication by standardising HTTP requests and error handling.
- Improve the consistency and reliability of communication between the frontend and backend.

**Business & Product Benefits**

- Reduce development and maintenance effort by reusing common API integration patterns.
- Reduce the time required to identify and resolve communication issues between the frontend and backend.
- Improve the user experience through consistent and understandable error and validation feedback.

**Preliminary effort estimation:** A more precise estimate will be provided in the next version.

---

### Phase 4 — Client State Management Refactoring

Clarify which client state benefits from sharing across screens and define a refactoring scope based on actual use cases.

#### Preliminary scope

- Assess existing client state management and identify opportunities for improvement.
- Identify application workflows that require shared state across components or screens.
- Establish consistent patterns for local state, shared state, URL state and server state management.
- Evaluate Zustand as a potential solution where existing state management mechanisms are insufficient.
- Define the refactoring scope and validation requirements based on identified application needs.

#### Expected outcome

A clear and consistent approach to client state management, with a defined refactoring scope based on actual application requirements.

#### Rationale & Benefits

**Technical Benefits**

- Simplify state management by establishing consistent patterns across the application.
- Reduce unnecessary state duplication and inconsistencies between components.
- Improve code maintainability and testability through a clear separation between client and server state.

**Business & Product Benefits**

- Reduce development and maintenance effort by simplifying the management of application state.
- Reduce the risk of unexpected interface behaviour, improving application reliability.
- Improve the user experience by preserving relevant selections, preferences and workflow context where appropriate.

**Preliminary effort estimation:** A more precise estimate will be provided in the next version.

---

### Phase 5 — Shared Design System Development

Develop a company-specific Design System based on shadcn/ui, with a private component registry maintained in a dedicated GitHub repository.

The objective is to provide a reusable UI foundation that reflects the company's visual identity and can be adopted in KRM3 and other React-based projects.

#### Scope

- Define a shared company theme with semantic design tokens for colours, typography, spacing and borders, supporting light and dark modes.
- Use shadcn/ui and review existing shared UI components to build an initial catalogue based on actual product needs, including common form controls, buttons, dialogs and table components.
- Evaluate integration with TanStack Table and TanStack Form where justified by product requirements.
- Establish a private GitHub repository with a shadcn registry that enables authorised developers to install components and the company theme through the shadcn CLI.
- Provide concise component documentation, usage examples and installation instructions. Define repository ownership, versioning and a practical process for reviewing and applying component updates in consuming projects.
- Keep shared components independent of application-specific business logic. Review compatibility and licensing requirements.

Expand the catalogue incrementally as product requirements are validated. Evaluate a dedicated registry hosting infrastructure and visual regression testing if justified by actual needs.

#### Validation

- Verify compatibility with React, TypeScript and Tailwind CSS.
- Test the installation and updating of the theme and representative components from the private registry in KRM3.
- Verify visual consistency, responsive behaviour, accessibility and keyboard navigation in both themes, using automated component and interaction tests where appropriate.

#### Expected outcome

A documented company theme and an initial catalogue of reusable shadcn/ui components, available through a private registry and validated for integration into KRM3.

#### Rationale & Benefits

**Technical Benefits**

- Provide consistent theming and reusable UI components across React-based projects.
- Simplify component distribution, documentation and maintenance through a shared registry.
- Reduce duplicated implementation of common interaction and accessibility patterns.

**Business & Product Benefits**

- Reduce repeated UI development effort across projects through reusable components.
- Strengthen the company's visual identity and improve the consistency and accessibility of its applications.
- Support future interface improvements through a maintainable shared UI foundation.

**Preliminary effort estimation:** To be defined following the technical assessment and validation of the initial implementation scope.

---

### Phase 6 — Missions, Expenses & Reimbursements Redesign and Implementation

Implement the redesigned Missions section based on validated user journeys and approved product requirements.

The initial UX proposal has already been developed through Figma and an interactive HTML prototype, supported by qualitative UX research with end users.

#### UX/UI scope

- Consolidate UX research findings.
- Validate outstanding product requirements and business rules.
- Finalize the proposed user journeys and interaction patterns.
- Implement consistent layouts, navigation, tables, filters and forms.
- Improve accessibility and usability.
- Introduce reusable components and shared interaction patterns.

#### Functional scope

- Business Trips and Missions management.
- Internal expense management.
- Expense creation, editing and consultation.
- Receipt and supporting document management.
- Reimbursement consultation and creation, subject to approval of the workflows and access rules.
- Navigation between related entities.
- Validation, feedback and error handling.
- Role-based access and available actions.

The final functional scope will be based on validated UX findings and Product Manager decisions.

#### Frontend implementation

- Localise the approved workflows.
- Use the shared Axios client for API requests and TanStack Query for server state.
- Introduce reusable UI components where justified by concrete use cases.
- Implement the approved workflows and interaction patterns.
- Preserve existing functionality where no intentional changes have been approved.

#### Internationalization & Localisation

Improve consistency between the React and Django localisation systems.

- Review locale identifiers, language preferences and fallback behaviour.
- Establish a consistent language selection and persistence strategy.
- Synchronize localisation behaviour between React and Django.
- Review translation catalogues and missing translations for the new workflows.
- Establish reusable localisation patterns for the Missions workflows.

Retain the existing localisation libraries where appropriate.

#### Design System Adoption

- Adopt the company Design System incrementally in the redesigned Missions workflows, identifying any additional component needs.
- Retain TanStack Table and evaluate TanStack Form where justified by the application requirements and compatibility with the Design System.
- Assess the scope of light and dark mode support in Missions based on user and product requirements.

#### Backend dependencies to validate

Review the existing API contracts with the backend team and confirm whether the redesigned workflows require new or changed endpoints. Estimate any backend implementation separately.

Particular attention should be given to:

- Reimbursement operations currently handled through Django administration.
- Reimbursement listing and detail as a read-only contract. Estimate preview and creation separately once eligibility, roles and transitions are approved.
- Expense eligibility and reimbursement calculations.
- Currency conversion and expense limits.
- Receipt upload and document access.
- Permissions, roles and workflow transitions.
- Newly approved product requirements.

Existing backend business logic should be reused wherever possible rather than duplicated in the frontend.

#### E2E testing

- Cover approved Missions user journeys and intentional UX changes with E2E tests against the real Django backend and the existing test database and fixtures.

#### Validation

- Existing business rules and calculations are preserved.
- Intentional UX and functional changes are documented and validated.
- New API contracts are covered by appropriate integration tests.
- Critical user journeys are covered by automated regression and acceptance tests.
- The redesigned workflows are reviewed with end users and the Product Manager.

#### Expected outcome

A fully integrated, accessible and user-centred Missions section that extends KRM3's functional capabilities and simplifies the management of missions, expenses and reimbursements, in accordance with approved requirements.

#### Rationale & Benefits

**Technical Benefits**

- Establish a maintainable and scalable implementation for Missions, Expenses and Reimbursements.
- Improve UI consistency and reduce code duplication through reusable components and a shared Design System.
- Establish consistent internationalisation and localisation practices.
- Ensure accessibility, reliability and testability through shared development standards and automated testing.

**Business & Product Benefits**

- Extend KRM3's functional capabilities by introducing an integrated solution for managing missions, expenses and reimbursements.
- Simplify administrative processes by bringing related operations together within a single interface.
- Improve user productivity and reduce the risk of operational errors through clear and intuitive workflows.
- Reduce future development and maintenance effort through reusable components and consistent design patterns.
- Strengthen product competitiveness by expanding its functional offering and delivering a modern, accessible user experience.
- Reduce the risk of unnecessary development and rework by aligning new functionality with actual user needs through UX research and validation.

**Preliminary effort estimation:** A more precise estimate will be provided in the next version.

---

### Phase 7 — Reports Migration to React

Progressively migrate the existing report interfaces from Django templates to React, reducing the fragmentation of the application frontend.

The migration must preserve existing report calculations, permissions, data accuracy, filtering behaviour and export capabilities.

#### Reports in scope

- Availability Report.
- Task Report.
- Resource / Payslip Report.

#### Backend dependencies to validate

The existing report views primarily rely on server-side Django rendering. The React views need structured report data from Django. Review the following requirements with the backend team before committing to API scope and effort:

- Review existing report generators and business logic.
- Agree on API contracts for structured, typed report data and identify any endpoints to add or change.
- Preserve existing calculations and aggregation logic.
- Maintain permissions and data visibility rules.
- Preserve the existing Task and Resource/Payslip XLSX exports and their filter semantics.
- Validate data accuracy and performance.

Business logic and report calculations should remain centralized in the backend.

#### Frontend development

- Implement React-based report views.
- Introduce consistent navigation, filters and table components.
- Integrate the shared API client and TanStack Query.
- Use shared components, localisation patterns and Design System components where available.
- Implement appropriate loading, empty and error states.
- Preserve access to existing export functionality.
- Cover the React reports with E2E tests.

#### Legacy migration

- Validate the new React interfaces against the existing report output.
- Progressively replace the corresponding Django-rendered views.
- Preserve compatibility with existing navigation and relevant URLs.
- Retire legacy implementations only after functional and data parity have been established.
- Preserve equivalent E2E coverage for report filters, permissions, data accuracy and export workflows as the legacy interfaces are replaced.

#### Expected outcome

A modern, consistent and maintainable reporting section that preserves existing functionality and data accuracy while improving usability and supporting future reporting enhancements.

#### Rationale & Benefits

**Technical Benefits**

- Reduce frontend fragmentation by consolidating report interfaces within a common technology stack.
- Improve code maintainability and reduce duplication through reusable components and shared implementation patterns.
- Improve testability by separating data presentation from backend business logic and calculations.
- Simplify the implementation of future reporting features and interface improvements.

**Business & Product Benefits**

- Reduce development and maintenance effort by consolidating frontend technologies and reusing existing components.
- Improve user productivity through consistent navigation, filtering and data presentation across reports.
- Provide a more modern, accessible and coherent user experience.
- Facilitate the evolution of reporting capabilities in response to future business and customer requirements.
- Protect the existing investment in reporting functionality by preserving established business logic and workflows.

**Preliminary effort estimation:** A more precise estimate will be provided in the next version.

---

### Phase 8 — Timesheets Redesign & Refactoring

Redesign the existing Timesheets module to improve usability, simplify user interactions and make information and functionality easier to access.

The objective is to reorganise information and functionality into clearer and more intuitive areas, simplify everyday time-reporting workflows and improve consistency across the application.

As the existing Timesheets module already uses React, the technical focus is on refactoring the current implementation, improving maintainability and adopting reusable components and shared interaction patterns rather than migrating to a different frontend technology.

The final UX and functional scope will be defined through UX research and validation of user and business requirements.

#### Preliminary scope

- Assess existing user journeys and identify usability concerns.
- Conduct UX research and validate improvement opportunities.
- Review and improve the information architecture of the Timesheets module.
- Reorganise information and functionality into logical and easily accessible areas.
- Redesign layouts, navigation and interaction patterns based on validated user needs.
- Simplify everyday time-reporting, editing and submission workflows.
- Review the existing Timesheets implementation and component structure.
- Refactor calendar state and mutation behaviour where necessary.
- Reduce unnecessary coupling between UI components and application logic.
- Use the shared API client and reuse localisation patterns and Design System components where available.
- Improve visual and functional consistency across the application.
- Identify potential backend requirements resulting from approved functional changes.
- Maintain automated regression and E2E coverage for Timesheet workflows throughout the redesign.

#### Functional preservation

Particular attention must be given to:

- Calendar and period navigation.
- Working hours and existing calculations.
- Resource selection and permissions.
- Timesheet entry creation and modification.
- Submission workflows.
- Closed periods, absences and existing business rules.

Define the final UX and functional scope during discovery. Prioritize technical changes that survive or directly support the redesign.

#### Expected outcome

A redesigned, intuitive and accessible Timesheets module, with a clearer organisation of functionality, simplified user workflows and a maintainable technical implementation.

#### Rationale & Benefits

**Technical Benefits**

- Reduce implementation complexity by improving the separation of components, functionality and application logic.
- Improve the reliability and consistency of calendar interactions and state management.
- Improve code maintainability and reusability through shared components and consistent implementation patterns.
- Simplify testing, maintenance and future functional enhancements.

**Business & Product Benefits**

- Improve usability by reorganising information and functionality into clearer and more intuitive sections.
- Make frequently used functionality easier to find and access, reducing unnecessary navigation and interactions.
- Improve user productivity by simplifying everyday time-reporting, editing and submission workflows.
- Reduce cognitive load and the risk of user errors through clearer information, interactions and feedback.
- Reduce development and maintenance effort through a simpler and more maintainable implementation.
- Improve the overall quality and consistency of the product through a modern, accessible and user-centred experience.

**Preliminary effort estimation:** A more precise estimate will be provided in the next version.

---

### Phase 9 — E2E Testing Modernisation (Optional)

Evaluate Playwright for Python as an alternative to Selenium for KRM3's end-to-end testing. Use the existing Selenium suite as the baseline for assessing reliability, maintainability and execution efficiency.

Adopting Playwright and migrating existing tests require development team approval.

#### Scope

- Inventory the existing Selenium scenarios, fixtures and CI/CD setup. Identify the critical user journeys and business rules each scenario protects.
- Pilot Playwright with representative scenarios covering sign-in and a write that persists data against the real Django backend and test database. Verify browser isolation and CI diagnostics.
- Define a migration strategy that preserves functional and business rule coverage.
- If approved, integrate Playwright into the existing backend testing infrastructure and CI/CD, then migrate Selenium scenarios incrementally.
- Retain Selenium for required scenarios until equivalent or improved coverage has been verified, including workflows outside the redesigned modules. Retire Selenium infrastructure only when no required scenarios depend on it.

#### Validation

- Verify that critical user journeys and existing business rules remain covered against the real backend and test database.
- Check that tests are reliable and reproducible in local development and CI.
- Compare reliability, execution time, diagnostic usefulness and maintenance effort against Selenium using representative scenarios under comparable conditions.
- Verify equivalent or improved coverage before retiring Selenium scenarios or infrastructure.

#### Expected outcome

An evidence-based decision on the E2E runner and a verified migration strategy. If approved, a maintainable Playwright suite integrated with Django's testing infrastructure and CI, with continuous regression coverage throughout the transition.

#### Rationale & Benefits

**Technical Benefits**

- Evaluate whether automatic waiting and isolated browser sessions reduce intermittent timing and shared-state failures in KRM3's E2E tests.
- Assess whether integrated diagnostics make failures easier to reproduce and investigate.
- Establish consistent automation practices and assess cross-browser coverage where relevant to KRM3.

**Business & Product Benefits**

- If the pilot confirms easier diagnosis and fewer unstable runs, the team could spend less time troubleshooting test failures and repeating release checks.
- Preserving coverage throughout any migration reduces the risk of regressions disrupting everyday workflows.
- Comparing the two runners gives the team a basis for deciding whether the expected maintenance benefits justify migration effort.

**Preliminary effort estimation:** To be defined following the technical assessment and migration scope validation.

---

## Dependencies & Team Decisions

The following decisions require alignment with the relevant team members:

- Repository unification strategy and ownership.
- Final target stack and dependency versions.
- React Router and Vite major-upgrade priorities.
- Regression testing strategy and quality gates.
- E2E runner selection, Playwright feasibility if selected, and criteria for retiring Selenium scenarios.
- Design System initial scope, repository ownership and adoption strategy.
- Internationalization and translation ownership.
- Shared API client contracts and backend integration by module.
- Scope and technology for shared client state.
- Final functional scope of Missions and Reimbursements.
- Backend API development required for Reports.
- Timesheets UX and functional requirements.
- Team capacity, sequencing and delivery priorities.

## Cross-cutting Quality Requirements

- Continuous automated testing.
- Continuous E2E regression coverage, including during any approved runner transition.
- Functional and data parity.
- Regression prevention.
- Preservation of existing business rules and permissions.
- Incremental and independently verifiable changes.
- Type safety and maintainability.
- Accessibility and UI consistency.
- Consistent navigation and information across application modules.
- Consistent visual identity, theming and interaction patterns.
- Security and dependency compatibility.
- Validation of build and deployment processes.
- Reversible migration steps where appropriate.
- Explicit documentation of intentional behavioural changes.

## Expected Outcomes

- Simplified frontend and backend development workflows.
- A consistent and maintainable frontend architecture.
- Reduced technical debt and implementation coupling.
- Improved internationalization.
- Consistent UI, localisation and API integration patterns across the application.
- Improved automated regression coverage.
- Progressive modernization of the E2E testing infrastructure, subject to successful Playwright adoption.
- Modernized and more consistent user experiences.
- Progressive reduction of legacy frontend implementations.
- Incremental delivery without unintended functional regressions.

## Definition of Success

The initiative can be considered successful when:

- The agreed frontend architecture and technology stack are operational.
- Existing critical functionality remains protected by automated regression tests.
- The redesigned Missions and Timesheets modules are implemented according to validated requirements.
- The existing Reports are progressively migrated to React.
- Shared UI components, API contracts and localisation patterns are consistently adopted across the migrated modules.
- Legacy implementations are retired only after their replacements have been validated.
- If Playwright is adopted, migrated workflows have equivalent or improved E2E coverage, and Selenium is retired only when no required scenarios depend on it.

## Out of Scope

- A complete frontend rewrite.
- A complete backend rewrite.
- Unnecessary replacement of existing technologies.
- Preventive migration of all UI components before functional delivery.
- Unapproved changes to business logic or product requirements.
- Migration of unrelated legacy modules without further scope definition.

## Planning Approach

The initiative will follow an incremental modernization strategy supported by continuous testing and validation.

Technical decisions, implementation scope, effort estimates and delivery priorities will be progressively refined and validated with the development team and Product Manager.

Each phase will be divided into independently implementable and verifiable User Stories.

The roadmap and estimates will be updated as additional technical and functional information becomes available.

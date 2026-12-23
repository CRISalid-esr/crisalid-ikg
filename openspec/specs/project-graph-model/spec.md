# project-graph-model Specification

## Purpose

Defines how research projects, their parts, contributions, fundings and
funding applications are represented in the knowledge graph, and where a
project's own data ends and shared agents begin.

## Requirements

### Requirement: Project and part nodes
A top-level project SHALL be a node labelled `Project`. A work package SHALL
carry the labels `Project` and `WorkPackage`, a task `Project` and `Task`.
Each SHALL store `acronym`, `code`, `status`, `start_date` and `end_date`
when the message provides them. A part SHALL be linked to its parent project
or part by `IS_PART_OF`.

#### Scenario: Project with a work package and a task
- **GIVEN** a message for project `oscar:project:1042` with work package `oscar:project:1043`, itself holding task `oscar:project:1045`
- **WHEN** it is processed
- **THEN** `(:Project:Task {uid: "oscar:project:1045"})-[:IS_PART_OF]->(:Project:WorkPackage {uid: "oscar:project:1043"})-[:IS_PART_OF]->(:Project {uid: "oscar:project:1042"})` exists

#### Scenario: Optional fields absent
- **WHEN** a project message has no `acronym` and no `end_date`
- **THEN** the project node has no `acronym` and no `end_date` property

### Requirement: Identity from the `oscar` identifier
The `uid` of a project, part, contribution, funding and funding application
SHALL be the value of its `oscar` identifier. A `uid` SHALL be unique among
the nodes of its type.

#### Scenario: Uids of a funding and its application
- **WHEN** a funding with `oscar` identifier `oscar:activity:2087` and its application `oscar:activity:2087:application` are written
- **THEN** the funding node has uid `oscar:activity:2087` and the application node has uid `oscar:activity:2087:application`

### Requirement: Identifiers of projects and fundings
The identifiers of a project, part or funding SHALL be stored as identifier
nodes holding `type` and `value`, linked by `HAS_IDENTIFIER`. The `local`
identifier of a funding (the Oscar number) SHALL be kept.

#### Scenario: Funding with an Oscar number
- **GIVEN** a funding with identifiers `oscar` = `oscar:activity:2087` and `local` = `2025DRI01234`
- **WHEN** it is written
- **THEN** the funding is linked by `HAS_IDENTIFIER` to an identifier node of type `local` and value `2025DRI01234`, and to one of type `oscar` and value `oscar:activity:2087`

### Requirement: Names
Each name of a project or part SHALL be a literal of type `project_name`,
with its value and language, linked by `HAS_NAME`.

#### Scenario: Name tagged as undetermined
- **WHEN** a project has `names` = `[{"value": "Trade, Identity and Exchange on the Southern Shores", "language": "und"}]`
- **THEN** the project is linked by `HAS_NAME` to a literal with that value, language `und` and type `project_name`

### Requirement: Descriptions
Each public, internal and generated description of a project or part SHALL be
a text literal of type `project_description`, linked by `HAS_DESCRIPTION`.
The relationship SHALL carry a `type` property: `public`, `internal` or
`generated`.

#### Scenario: Generated description in two languages
- **WHEN** a project has a `generated_description` in French and one in English
- **THEN** the project has two `HAS_DESCRIPTION` relationships of type `generated`, to a French and an English text literal

#### Scenario: Same text as public and internal description
- **WHEN** a project has the same English text as `public_description` and `internal_description`
- **THEN** one text literal is linked to the project by two `HAS_DESCRIPTION` relationships, of types `public` and `internal`

#### Scenario: Description removed
- **GIVEN** a project in the graph with an internal description
- **WHEN** an update without `internal_description` is processed
- **THEN** the project has no `HAS_DESCRIPTION` relationship of type `internal`

### Requirement: Names and descriptions are embeddable
When embeddings are enabled, project names and all three kinds of project
description SHALL be embedded, as the other embeddable literals of the graph
are.

#### Scenario: New project with embeddings enabled
- **GIVEN** embeddings are enabled
- **WHEN** a project with a name and an internal description is created
- **THEN** both literals are marked as embeddable and pending, and are processed by the embedding pipeline

### Requirement: Subjects are not stored
The subjects of a project or part, of any scheme (`erc`, `local`, `keyword`),
SHALL NOT be written to the graph.

#### Scenario: Project with an ERC subject
- **WHEN** a project with a subject of scheme `erc` and code `SH6_3` is processed
- **THEN** the project is written and has no relationship to a concept

### Requirement: Project contributions
A contribution SHALL be a node labelled `Contribution` and
`ProjectContribution`, storing `role` and, when provided, `start_date` and
`end_date`. It SHALL be linked to the project or part it belongs to by
`HAS_TARGET`, and from its resolved agent by `HAS_CONTRIBUTION`.

#### Scenario: Principal investigator of a project
- **GIVEN** a contribution `oscar:participation:1042:9311:principal_investigator` of a person present in the directory data of the graph
- **WHEN** it is written
- **THEN** `(:Person)-[:HAS_CONTRIBUTION]->(:Contribution:ProjectContribution {role: "principal_investigator"})-[:HAS_TARGET]->(:Project {uid: "oscar:project:1042"})` exists

#### Scenario: Contribution to a work package
- **WHEN** a contribution is carried by work package `oscar:project:1043`
- **THEN** its `HAS_TARGET` relationship points to that work package, not to the top-level project

### Requirement: Contribution agent follows the message
A contribution SHALL be linked from exactly one agent. When an update resolves
the contributor to a different agent, the contribution SHALL be linked from
the new agent only.

#### Scenario: External person who gains a login
- **GIVEN** a contribution linked from an external person
- **WHEN** an update carries the same contribution with a contributor now matching a directory person
- **THEN** the contribution is linked from the directory person and no longer from the external person

### Requirement: Contribution linked to its funding
When a contribution carries a `funding` reference, the contribution SHALL be
linked to that funding by `ASSOCIATED_TO`, for every role.

#### Scenario: Host structure of a funding
- **GIVEN** a contribution with role `host_structure` and `"funding": "oscar:activity:2087"`
- **WHEN** it is written
- **THEN** `(:ProjectContribution)-[:ASSOCIATED_TO]->(:Funding {uid: "oscar:activity:2087"})` exists

#### Scenario: Same organisation hosting two fundings
- **GIVEN** two `host_structure` contributions of the same organisation, on fundings `oscar:activity:2087` and `oscar:activity:2088`
- **WHEN** they are written
- **THEN** two contribution nodes exist, each linked by `ASSOCIATED_TO` to its own funding

#### Scenario: Contribution without a funding reference
- **WHEN** a person contribution without a `funding` field is written
- **THEN** it has no `ASSOCIATED_TO` relationship

### Requirement: Fundings
A funding SHALL be a node labelled `Funding`, linked from its project by
`FUNDED_BY`, storing `status`, `start_date`, `end_date`,
`monetary_amount_value` (a number) and `monetary_amount_currency` when the
message provides them. The funding `name` SHALL NOT be stored.

#### Scenario: Granted funding
- **GIVEN** a funding with status `ongoing` and monetary amount `184300.00` `EUR`
- **WHEN** it is written
- **THEN** `(:Project)-[:FUNDED_BY]->(:Funding)` exists, with `monetary_amount_value` 184300 and `monetary_amount_currency` `EUR`

#### Scenario: Funding name
- **WHEN** a funding named `SUBVENTION – TIDES` is written
- **THEN** the funding node has no name property and no name literal

### Requirement: Funding providers
Each provider of a funding SHALL be represented by a `PROVIDES` relationship
from the resolved organisation to the funding, carrying its `position`
(`funder` or `co_funder`).

#### Scenario: Funder of a funding
- **WHEN** a funding lists organisation `oscar:organization:6415` as provider with position `funder`
- **THEN** the resolved organisation is linked to the funding by `PROVIDES` with `position` `funder`

### Requirement: Funding applications
The application of a funding SHALL be a node labelled `FundingApplication`,
storing `status` when provided, linked to its funding by `REQUESTS`. Each
requester SHALL be linked to it by `IS_REQUESTER_IN` and each addressee by
`IS_ADDRESSEE_OF`, both carrying the `position` of the message.

#### Scenario: Application with requesters and an addressee
- **GIVEN** an application with a person requester of position `principal_investigator`, an organisation requester of position `coordinator` and an addressee of position `funder`
- **WHEN** it is written
- **THEN** the application is linked to its funding by `REQUESTS`, from the person and the organisation by `IS_REQUESTER_IN` with their positions, and from the addressee by `IS_ADDRESSEE_OF` with position `funder`

#### Scenario: Application without status
- **WHEN** an application without `status` is written
- **THEN** the application node exists and has no `status` property

### Requirement: Ownership boundary
Parts, contributions, fundings and funding applications SHALL belong to
exactly one top-level project. Persons, directory structures, source persons,
source organisations, authority organisations, literals and identifier nodes
SHALL be shared: they are linked to a project's nodes and never removed
because a project changed or was deleted.

#### Scenario: Funder shared by two projects
- **GIVEN** two projects whose fundings are provided by the same authority organisation
- **WHEN** one project is deleted
- **THEN** the authority organisation remains and still provides the funding of the other project

#### Scenario: Document contributions untouched
- **GIVEN** a person with a contribution to a document and a contribution to a project
- **WHEN** the project is deleted
- **THEN** the person's document contribution is unchanged

### Requirement: Funding owned by the last message containing it
A funding and its application SHALL belong to the project of the last
message that contains the funding. Writing a project SHALL remove the
`FUNDED_BY` relationships from any other project or part to the fundings of
its message, so that updating or deleting the former project leaves the
funding and its application untouched.

#### Scenario: New project first, then update of the former one
- **GIVEN** project `oscar:project:2101` written with funding `oscar:activity:3101`
- **AND** project `oscar:project:2102` then written with that funding
- **WHEN** project `oscar:project:2101` is updated without the funding
- **THEN** the funding, its application, its providers, addressees and requesters remain, the funding is linked by `FUNDED_BY` from `oscar:project:2102` only, and the same message for `oscar:project:2102` sent again changes nothing

#### Scenario: New project first, then deletion of the former one
- **GIVEN** project `oscar:project:2101` written with funding `oscar:activity:3101`
- **AND** project `oscar:project:2102` then written with that funding
- **WHEN** project `oscar:project:2101` is deleted
- **THEN** the funding and its application remain, linked by `FUNDED_BY` from `oscar:project:2102` only

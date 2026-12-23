# project-agent-resolution Specification

## Purpose

Decides which agent of the graph stands for each person and organisation
embedded in a project message, so that projects link to the directory's
persons and structures when they exist there, and to consolidated external
agents otherwise, without creating duplicates.

## Requirements

### Requirement: Organisation with a `local` identifier
An embedded organisation carrying a `local` identifier SHALL be resolved to
the directory structure holding the same `local` identifier, and to nothing
else. No source organisation and no authority organisation SHALL be created
for it.

#### Scenario: Laboratory of the directory
- **GIVEN** a directory structure with `local` identifier `U990` in the graph
- **WHEN** an organisation with identifiers `oscar` = `oscar:organization:6410`, `nns` = `200012345X` and `local` = `U990` is resolved
- **THEN** it resolves to that directory structure, and no source organisation `oscar:organization:6410` exists

### Requirement: Organisation with an unknown `local` identifier is skipped
When an embedded organisation carries a `local` identifier that no directory
structure holds, the system SHALL log an error naming the project, the role
or position, and the organisation, and SHALL skip that organisation. Its
other identifiers SHALL NOT be used to resolve it.

#### Scenario: Structure not yet in the graph
- **GIVEN** no directory structure with `local` identifier `U990`
- **WHEN** an organisation with `local` = `U990` and `nns` = `200012345X` is resolved
- **THEN** an error is logged, the organisation is skipped, and no source or authority organisation is created

### Requirement: Organisation without a `local` identifier
An embedded organisation without a `local` identifier SHALL be recorded as a
source organisation of source `oscar`, identified by its `oscar` key, and
resolved to an authority organisation by the same consolidation as
organisations harvested from bibliographic sources. Updating that source
organisation SHALL NOT remove identifiers from other source organisations
that share them.

#### Scenario: Funder unknown to the graph
- **GIVEN** no organisation named `Fondation Exemple` in the graph
- **WHEN** an organisation with only `oscar` = `oscar:organization:6415` and name `Fondation Exemple` is resolved
- **THEN** a source organisation of source `oscar` and source identifier `oscar:organization:6415` exists, and the organisation resolves to an authority organisation named `Fondation Exemple`

#### Scenario: Organisation already known from a bibliographic source
- **GIVEN** an authority organisation consolidated from a source organisation with `siret` `12345678900011`
- **WHEN** an Oscar organisation with `siret` = `12345678900011` and no `local` is resolved
- **THEN** it resolves to that same authority organisation, which keeps the names of both sources

#### Scenario: Same organisation embedded in two projects
- **GIVEN** organisation `oscar:organization:6415` already resolved for a first project
- **WHEN** it is resolved for a second project
- **THEN** it resolves to the same authority organisation and no new source organisation is created

#### Scenario: Identifier changed while shared with another source organisation
- **GIVEN** Oscar organisation `oscar:organization:6415` recorded with `siret` = `12345678900011`
- **AND** a source organisation of another source also holding `siret` = `12345678900011`
- **WHEN** a project message embeds `oscar:organization:6415` with `siret` = `98765432100022` instead
- **THEN** the project is written, the Oscar source organisation holds only `siret` = `98765432100022`, and the other source organisation still holds `siret` = `12345678900011`

### Requirement: Organisation identifier types `vat` and `duns`
Identifiers of types `vat` and `duns` SHALL be kept on the source
organisation and SHALL take part in the consolidation into authority
organisations. The `oscar` key SHALL NOT be used to consolidate
organisations of different sources.

#### Scenario: Two organisations sharing a VAT number
- **GIVEN** an authority organisation holding `vat` = `FR00123456789`
- **WHEN** an Oscar organisation with `vat` = `FR00123456789` and no `local` is resolved
- **THEN** it resolves to that authority organisation

### Requirement: Person with a directory identifier
An embedded person carrying a `local` identifier (a login) or an `eppn`
identifier SHALL be resolved to the internal person of the graph holding the
same `local`, or failing that the same `eppn`. No source person and no
external person SHALL be created for it.

#### Scenario: Person matched by login
- **GIVEN** an internal person with `local` identifier `ckervella` in the graph
- **WHEN** a person with `oscar` = `oscar:person:9311`, `local` = `ckervella` and `eppn` = `ckervella@univ-example.fr` is resolved
- **THEN** it resolves to that person

#### Scenario: Person matched by eppn only
- **GIVEN** an internal person with `eppn` `ckervella@univ-example.fr` and no `local` identifier `ckervella`
- **WHEN** a person with `local` = `ckervella` and `eppn` = `ckervella@univ-example.fr` is resolved
- **THEN** it resolves to that person

#### Scenario: Login and eppn leading to two persons
- **GIVEN** an internal person A with `local` `ckervella` and another internal person B with `eppn` `ckervella@univ-example.fr`
- **WHEN** a person with both identifiers is resolved
- **THEN** it resolves to person A and a warning is logged

### Requirement: Person with an unknown directory identifier is skipped
When an embedded person carries a `local` or `eppn` identifier and no internal
person holds either, the system SHALL log an error naming the project, the
role or position, and the person, and SHALL skip that person. No external
person SHALL be created.

#### Scenario: Person not yet in the graph
- **GIVEN** no internal person with `local` `ckervella` or `eppn` `ckervella@univ-example.fr`
- **WHEN** a person with those identifiers is resolved
- **THEN** an error is logged, the person is skipped, and no source person or external person is created

### Requirement: Person without a directory identifier
An embedded person with neither `local` nor `eppn` SHALL be recorded as a
source person of source `oscar`, identified by its `oscar` key. It SHALL
resolve to a person sharing one of its other identifiers if one exists, and
otherwise to an external person recorded by that source person. Persons SHALL
NOT be matched by name.

#### Scenario: External researcher unknown to the graph
- **WHEN** a person with only `oscar` = `oscar:person:9412`, given name `Luca` and family name `Ferrandi` is resolved
- **THEN** a source person of source `oscar` exists, and it resolves to a new external person named `Luca Ferrandi`

#### Scenario: Same external researcher in two projects
- **GIVEN** person `oscar:person:9412` already resolved for a first project
- **WHEN** it is resolved for a second project
- **THEN** it resolves to the same external person

#### Scenario: External researcher known from publications
- **GIVEN** an external person recorded by a bibliographic source person holding `orcid` `0000-0002-1825-0097`
- **WHEN** an Oscar person with `orcid` = `0000-0002-1825-0097`, and neither `local` nor `eppn`, is resolved
- **THEN** it resolves to that external person

#### Scenario: Homonym without a shared identifier
- **GIVEN** an internal person named `Luca Ferrandi` in the graph
- **WHEN** an Oscar person named `Luca Ferrandi` with only an `oscar` identifier is resolved
- **THEN** it resolves to a new external person, not to the internal one

### Requirement: Effect of a skipped agent
When an agent is skipped, a contribution of that agent SHALL NOT be created,
and a provider, addressee or requester link of that agent SHALL NOT be
created. Everything else in the message SHALL still be written.

#### Scenario: Skipped contributor
- **GIVEN** a project with two contributions, one of which has a skipped contributor
- **WHEN** the message is processed
- **THEN** the project and the other contribution are written, and the contribution of the skipped contributor does not exist

#### Scenario: Skipped requester
- **GIVEN** an application whose organisation requester is skipped
- **WHEN** the message is processed
- **THEN** the funding and the application are written, and the application has no `IS_REQUESTER_IN` relationship from that organisation

### Requirement: One resolution per agent and message
An agent embedded several times in one message SHALL resolve to the same
graph agent each time.

#### Scenario: Contributor who is also a requester
- **GIVEN** person `oscar:person:9412` embedded as a project contributor and as a requester of an application
- **WHEN** the message is processed
- **THEN** the contribution and the `IS_REQUESTER_IN` relationship start from the same person node

### Requirement: Project links follow the person
The project links of a person, its contributions to projects and its
`IS_REQUESTER_IN` relationships to funding applications, SHALL follow it when
an Oscar source person is linked to another person, or when two external
people are merged. The links SHALL be moved with their `position`, without
duplicates, and project contributions and funding applications SHALL NOT be
deleted. An external person still recorded by a source person SHALL be kept
with its document contributions.

#### Scenario: Oscar source person linked to another person
- **GIVEN** external person `Luca Ferrandi` recorded by a HAL source person and by Oscar source person `oscar:person:9412`, with a document contribution and a project contribution
- **WHEN** `oscar:person:9412` is linked to another person
- **THEN** the project contribution starts from the new person, and `Luca Ferrandi` is kept with its document contribution

#### Scenario: Other source person linked to another person
- **GIVEN** the same external person
- **WHEN** the HAL source person is linked to another person
- **THEN** `Luca Ferrandi` keeps its project contribution

#### Scenario: Contribution to a project not being processed
- **GIVEN** external person `Luca Ferrandi` recorded only by `oscar:person:9412`, contributing to projects A and B
- **WHEN** the source person is linked to another person while project A is processed
- **THEN** the contribution to project B starts from the new person, and sending the same message for project B again changes nothing and keeps that contribution

#### Scenario: Requester link moved
- **GIVEN** external person `Luca Ferrandi` recorded only by `oscar:person:9412`, requester of an application with position `principal_investigator`
- **WHEN** the source person is linked to a person already requester of that application with the same position
- **THEN** the new person has exactly one `IS_REQUESTER_IN` relationship to it, with position `principal_investigator`

#### Scenario: New person missing
- **GIVEN** external person `Luca Ferrandi` recorded only by `oscar:person:9412`
- **WHEN** the source person is linked to a person uid that does not exist
- **THEN** nothing is deleted or moved

#### Scenario: External people merged
- **GIVEN** two external people, the merged one requester of an application with position `principal_investigator`
- **WHEN** they are merged
- **THEN** the surviving person is requester of that application with position `principal_investigator`, once

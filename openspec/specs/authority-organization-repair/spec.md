# authority-organization-repair Specification

## Purpose

Repairs graphs written before organisations without identifiers were keyed by
name, where unrelated organisations were merged into one authority
organisation state, so that each affiliation points to the right state.

## Requirements

### Requirement: Repair command
The CLI SHALL provide `documents repair-shared-authority-state`, which
repairs the shared authority organisation state: the state whose key was
derived from an empty set of identifiers, or the state set aside by an
earlier run of the command.

#### Scenario: No shared state
- **GIVEN** a graph with no shared authority organisation state
- **WHEN** the repair command is run
- **THEN** it reports that there is nothing to repair and changes nothing

### Requirement: Dry run
With `--dry-run`, the repair command SHALL report the shared state, the
number of contributions affiliated to it, the number of documents to
recompute and the types of the other relations pointing to it, and SHALL
write nothing to the graph.

#### Scenario: Dry run on a damaged graph
- **GIVEN** a shared authority organisation state affiliated to contributions of 3 documents
- **WHEN** the repair command is run with `--dry-run`
- **THEN** it reports 3 documents to recompute, and the graph is unchanged

### Requirement: Shared state is set aside first
Before recomputing any document, the repair command SHALL make the shared
state impossible to match, by name or by key, by any later resolution.

#### Scenario: Organisation named like the shared state
- **GIVEN** a shared authority organisation state whose current normalised name is `laboratoirealpha`, affiliated to a contribution whose source organisation is named `Laboratoire Alpha`
- **WHEN** the repair command is run
- **THEN** that contribution is affiliated to a new state named `Laboratoire Alpha`, not to the shared state

### Requirement: Affected documents are fully recomputed
The repair command SHALL fully recompute, from their source records, every
document with a contribution affiliated to the shared state, including the
replay of the changes applied to the document. A failure on one document
SHALL be reported and SHALL NOT stop the repair of the others.

#### Scenario: Each affiliation gets its own state
- **GIVEN** a shared authority organisation state affiliated to contributions whose source organisations, all without identifiers, are named `Laboratoire Alpha`, `Institut Beta` and `Laboratoire Alpha`
- **WHEN** the repair command is run
- **THEN** each contribution is affiliated to the state whose normalised name matches its source organisation's name, and exactly two such states exist

#### Scenario: Affiliation set from SoVisu+
- **GIVEN** a document whose latest contributions change affiliates a contribution to an organisation, and whose contribution is affiliated to the shared state
- **WHEN** the repair command is run
- **THEN** after the recompute the contribution's affiliations are those of the latest contributions change, and none points to the shared state

### Requirement: Leftover links are removed and the state is deleted
After a recompute in which every document succeeded, the repair command
SHALL remove the affiliation links still pointing to the shared state. It SHALL then delete the shared state if
it has no relation, in either direction, other than its own names,
identifiers and location, and otherwise SHALL report the remaining relation
types and keep it.

#### Scenario: Complete repair
- **GIVEN** a shared authority organisation state with no relation other than its names and the affiliation links
- **WHEN** the repair command is run
- **THEN** the shared state no longer exists

#### Scenario: Unexpected relation
- **GIVEN** a shared authority organisation state that also provides a funding
- **WHEN** the repair command is run
- **THEN** its affiliation links are removed, it is kept, and the command reports a remaining `PROVIDES` relation

### Requirement: Failed documents are kept for the next run
When the recompute of at least one document fails, the repair command SHALL
NOT remove any affiliation link nor delete the shared state, and SHALL report
the failed documents, so that the next run recomputes them again.

#### Scenario: One document fails
- **GIVEN** a shared authority organisation state affiliated to contributions of 2 documents, and the recompute of one of them fails
- **WHEN** the repair command is run
- **THEN** the failed document is reported, its contributions are still affiliated to the shared state, and the shared state still exists

#### Scenario: Next run retries the failed document
- **GIVEN** a run in which the recompute of one document failed
- **WHEN** the repair command is run again and the recompute succeeds
- **THEN** only that document is recomputed, and the shared state is deleted

### Requirement: Repair can be resumed
Running the repair command again after an interrupted or partial run SHALL
continue the repair of the state set aside by the earlier run.

#### Scenario: Run interrupted after setting the state aside
- **GIVEN** a shared authority organisation state already set aside, still affiliated to contributions of 2 documents
- **WHEN** the repair command is run
- **THEN** the 2 documents are recomputed and the state is deleted

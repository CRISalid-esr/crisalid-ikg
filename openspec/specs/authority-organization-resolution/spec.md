# authority-organization-resolution Specification

## Purpose

Decides which authority organisation state stands for a source organisation,
so that affiliations of contributions and organisations of projects point to
the right organisation, without merging unrelated organisations.

## Requirements

### Requirement: State without identifiers is keyed by its normalised name
When an authority organisation state without identifiers is created, the
system SHALL key it by its normalised name, so that two states without
identifiers can share a node only if their normalised names are equal.

#### Scenario: Different names give different states
- **GIVEN** no authority organisation state in the graph
- **WHEN** a source organisation named `Laboratoire Alpha` without identifiers is resolved, then a source organisation named `Institut Beta` without identifiers is resolved
- **THEN** two distinct authority organisation states exist, one with normalised name `laboratoirealpha` and one with normalised name `institutbeta`, and the first one is still named `Laboratoire Alpha`

#### Scenario: Same normalised name gives one state
- **GIVEN** no authority organisation state in the graph
- **WHEN** a source organisation named `Laboratoire Alpha` without identifiers is resolved, then a source organisation named `laboratoire-alpha` without identifiers is resolved
- **THEN** both resolve to the same authority organisation state

#### Scenario: Concurrent creation with the same name
- **GIVEN** no authority organisation state in the graph
- **WHEN** two source organisations without identifiers whose names normalise to `laboratoirealpha` are resolved concurrently
- **THEN** exactly one authority organisation state with normalised name `laboratoirealpha` exists

### Requirement: State with neither identifiers nor name is refused
The system SHALL refuse to create an authority organisation state that has
neither identifiers nor a non-empty normalised name, and SHALL create no
node for it.

#### Scenario: Name made only of punctuation
- **WHEN** creation of an authority organisation state with no identifiers and the name `--` is requested
- **THEN** the creation fails and no authority organisation state is created

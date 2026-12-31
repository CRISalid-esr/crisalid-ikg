# agent-lookup Specification

## Purpose

Lets command-line users find persons and organisation units by name or
identifier, in order to get the uid that other commands expect.

## Requirements

### Requirement: Person lookup
The `people find` command SHALL find internal persons by name or by identifier
type and value, and give the uid, display name and identifiers of each.
External persons SHALL NOT be returned.

#### Scenario: Search by name
- **GIVEN** an internal and an external person both named "Jane Doe"
- **WHEN** `people find --name "doe"` is run
- **THEN** only the internal person is listed, with their uid

#### Scenario: Name with special characters
- **WHEN** `people find --name "O'Neil (Anne-Marie)"` is run
- **THEN** the search runs without a syntax error

### Requirement: Organisation lookup
The `structures find` command SHALL find organisation units by part of a long
or short label ignoring case, by acronym, or by identifier, optionally
restricted to an organisation label. It SHALL give the uid, type, labels and
identifiers of each, and whether it is external.

#### Scenario: Part of a name
- **GIVEN** a research unit named "Centre d'histoire maritime"
- **WHEN** `structures find --name "HISTOIRE"` is run
- **THEN** the unit is listed with its uid

#### Scenario: Institution known twice
- **GIVEN** an internal and an external institution sharing a UAI
- **WHEN** `structures find` is run with this UAI
- **THEN** both are listed, and the external one is marked as such

#### Scenario: Restriction to a type
- **WHEN** `structures find --name "histoire" --type Team` is run
- **THEN** only teams are listed

### Requirement: Lookup output
Results SHALL be a table by default and JSON with `--json`. No result SHALL
NOT be an error. An unknown identifier type or organisation label, or the
absence of a search criterion, SHALL be an error with a non-zero exit status.

#### Scenario: No match
- **WHEN** a lookup matches nothing with `--json`
- **THEN** the output is an empty JSON array and the exit status is zero

#### Scenario: Unknown identifier type
- **WHEN** `people find --identifier foo:123` is run
- **THEN** an error names the type `foo` and the exit status is not zero

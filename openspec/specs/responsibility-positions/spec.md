# responsibility-positions Specification

## Purpose

Defines the positions a responsibility may refer to: the generic codes shared
by all institutions, the local positions and labels each institution
configures, and how they reach the graph.

## Requirements

### Requirement: Closed list of generic codes
Generic codes SHALL be `P00`, `P10`, `P50`, `P51`, `P70`, `P71`, `D30`, `D35`,
`J60`, `F10`, `J61`, `R00`, `R40`, `H40`, `TECH_ADMIN` and `FUNC_ADMIN`. An
institution SHALL NOT be able to add any. `TECH_ADMIN` and `FUNC_ADMIN` have
category `access_control`, all others `organizational`.

#### Scenario: Unknown generic code in the configuration
- **WHEN** IKG reads a configuration entry whose generic code is `Z99`
- **THEN** the operation fails with an error naming the file and `Z99`

#### Scenario: Category of an administrator
- **WHEN** positions are loaded
- **THEN** `FUNC_ADMIN` has category `access_control` and `D30` has category `organizational`

### Requirement: Positions of institutions
`P00`, `P10`, `P50`, `P51`, `P70` and `P71` SHALL apply to institutions only.
`D35` SHALL apply to institution subdivisions only.

#### Scenario: Vice-president
- **WHEN** the applicability of `P10` is checked
- **THEN** it applies to an institution and not to a unit

### Requirement: Positions of structures
`D30` and `J60` SHALL apply to units, institution subdivisions, doctoral
schools and institutions; `R40` to units, institution subdivisions and
doctoral schools; `F10` and `J61` to units; `R00` to teams, units and unit
subdivisions.

#### Scenario: Administrative manager of a doctoral school
- **WHEN** the applicability of `R40` is checked
- **THEN** it applies to a doctoral school and not to an institution

### Requirement: Positions of any organisation
`H40`, `TECH_ADMIN` and `FUNC_ADMIN` SHALL apply to every kind of organisation
unit.

#### Scenario: Functional administrator of a faculty
- **WHEN** the applicability of `FUNC_ADMIN` is checked
- **THEN** it applies to an institution subdivision, and to every other kind

### Requirement: Local positions
An institution SHALL be able to define local positions, each with a local code
under a generic code. A local position SHALL have the category and applicable
kinds of its generic code. Its code SHALL be `<generic_code>/<local_code>`,
that of a generic position its generic code alone. Codes SHALL be unique.

#### Scenario: Vice-president for research
- **GIVEN** a configured entry with generic code `P10` and local code `VP_RECHERCHE`
- **WHEN** positions are loaded
- **THEN** a position of code `P10/VP_RECHERCHE` exists, with category `organizational`, applying to institutions only

#### Scenario: Separator in a local code
- **WHEN** a configured local code contains `/`
- **THEN** reading the configuration fails with an error naming the entry

### Requirement: Default positions
IKG SHALL ship a French and an English label for every generic code. These
defaults SHALL always be part of the configuration, so that every generic code is a usable
position whatever the institution configures.

#### Scenario: No institution file
- **GIVEN** a graph without positions
- **WHEN** IKG starts without an institution file
- **THEN** every generic code is a position with a French and an English label

#### Scenario: File with local positions only
- **GIVEN** a graph without positions, and an institution file whose only entry is `P10/VP_RECHERCHE`
- **WHEN** IKG starts
- **THEN** this position and every generic code exist

### Requirement: Institution configuration file
IKG SHALL read the institution's file at the path given by the
`RESPONSIBILITIES_CONFIG_FILE` environment variable. An entry for a position
that has default labels SHALL replace all of them.

#### Scenario: Label overridden
- **GIVEN** a graph without positions, and an institution file giving `D30` the single French label "Directeur/Directrice"
- **WHEN** IKG starts
- **THEN** `D30` has this label only, and the other generic codes keep their default labels

### Requirement: Rejection of invalid configuration
Initial loading and refresh SHALL fail, writing nothing, with an error naming
the file and the faulty entry, when the configured file is missing or
malformed, when two of its entries have the same generic and local codes, or
when an entry has no label.

#### Scenario: Duplicate entry
- **WHEN** the institution file has two entries for `P10/VP_RECHERCHE`
- **THEN** a refresh fails with an error naming this position, and the positions in the graph are unchanged

#### Scenario: Missing file
- **WHEN** the environment variable designates a file that does not exist
- **THEN** a refresh fails with an error giving its path

### Requirement: Initial loading at startup
At startup, when the graph has no position, IKG SHALL write each configured
position as a `ResponsibilityPosition` node with `code`, `generic_code`,
`category` and, when it has one, `local_code`, linked by `HAS_LABEL` to its
labels, literals of type `responsibility_position_label`. When the graph has
at least one position, startup SHALL leave positions and labels unchanged.

#### Scenario: Empty graph
- **GIVEN** a graph without positions
- **WHEN** IKG starts
- **THEN** every configured position exists with its labels

#### Scenario: Positions already loaded
- **GIVEN** a graph with positions, and a file that since adds `P10/VP_RECHERCHE` and changes a label of `D30`
- **WHEN** IKG restarts
- **THEN** `P10/VP_RECHERCHE` is not created and `D30` keeps its previous label

### Requirement: Refresh of positions on command
`responsibilities positions refresh` SHALL create missing positions and make
the `HAS_LABEL` relationships of every configured position match the
configuration exactly. It SHALL print the positions created or changed.

#### Scenario: Position added to the file
- **GIVEN** a graph with positions, and a file that since adds `P10/VP_RECHERCHE`
- **WHEN** the refresh command is run
- **THEN** this position is created with its labels, and is printed as created

#### Scenario: Changed label applied
- **GIVEN** a position in the graph, whose French label has since changed in the file
- **WHEN** the refresh command is run
- **THEN** the position has the new label only, and is printed as changed

#### Scenario: Label no longer configured
- **GIVEN** a position with a Spanish label, since removed from the file
- **WHEN** the refresh command is run
- **THEN** the position is no longer linked to this label, and the literal still exists

#### Scenario: Refresh without change
- **WHEN** the refresh command is run and the graph already matches the configuration
- **THEN** the graph is unchanged and no position is printed as changed

### Requirement: Positions never removed
IKG SHALL never delete a position. A position absent from the configuration
SHALL keep its node, labels and responsibilities.

#### Scenario: Local position dropped from the file
- **GIVEN** a responsibility with position `P10/VP_RECHERCHE`
- **WHEN** IKG restarts, or the refresh command is run, with a file that no longer has this position
- **THEN** the position and the responsibility are unchanged

# Spec Delta

## Purpose

Gives the institution's own persons and organisation units a stable, opaque
identifier that can be published in place of their `uid`, and keeps it when the
graph is rebuilt.

## ADDED Requirements

### Requirement: Public identifier of internal agents
Every internal `Person` and internal `OrganizationUnit` of any kind SHALL have
a `public_id`: a UUID version 4 as a lowercase string, revealing nothing about
the agent. A node is internal unless its `external` property is true.

#### Scenario: Person created from the directory
- **WHEN** a person with the identifier `local` = `jdoe` is created from a directory message
- **THEN** the node `local-jdoe` has a `public_id` that is a lowercase UUID version 4

#### Scenario: Structure created from the directory
- **WHEN** a team with the identifier `local` = `T1` is created from a directory message
- **THEN** the node `local-T1` has a `public_id` that is a lowercase UUID version 4

#### Scenario: Two persons
- **WHEN** two internal persons are created
- **THEN** their `public_id` values differ

### Requirement: No public identifier for external agents
Creating an external person or an external organisation unit SHALL NOT give it
a `public_id`.

#### Scenario: External co-author
- **WHEN** an external person is created for a co-author of a harvested publication
- **THEN** the node has no `public_id` property

#### Scenario: Institution from the registry
- **WHEN** an external institution is created from the organisation registry
- **THEN** the node has no `public_id` property

### Requirement: Missing identifier filled on write
Any creation or update that leaves a person or an organisation unit internal
SHALL give it a `public_id` if it has none.

#### Scenario: External person becomes internal
- **GIVEN** an external person `orcid-0000-0002-1825-0097` without `public_id`
- **WHEN** a directory message describes an internal person with the same `uid`
- **THEN** the person is internal and has a `public_id`

#### Scenario: Update of a node created before this feature
- **GIVEN** an internal structure without `public_id`
- **WHEN** it is updated by a directory message
- **THEN** it has a `public_id`

### Requirement: Immutable identifier
Updating, resaving or recomputing a node SHALL leave an existing `public_id`
unchanged. Only `import --replace` SHALL change one.

#### Scenario: Person updated
- **GIVEN** an internal person with a `public_id`
- **WHEN** their name, identifiers and memberships are updated
- **THEN** their `public_id` is unchanged

#### Scenario: Internal person becomes external, then internal again
- **GIVEN** an internal person with a `public_id`
- **WHEN** the person is updated as external, then as internal
- **THEN** their `public_id` is the original one

### Requirement: Identifier never taken from input
The system SHALL ignore a `public_id` received in an inbound message or an HTTP
request. Values it returns SHALL come from the graph. The `public_id` SHALL NOT
be used to match or merge nodes.

#### Scenario: Forged identifier in a message
- **WHEN** a directory message creates a person and carries a `public_id`
- **THEN** the node has a `public_id` different from the received one

#### Scenario: Forged identifier in a request
- **WHEN** a person is created over HTTP with a `public_id` in the request body
- **THEN** the `public_id` in the response is the one stored on the node, not the received one

### Requirement: Unique identifier
The graph SHALL reject two persons, or two organisation units, with the same
`public_id`, in every Neo4j edition. Nodes without one SHALL be accepted.

#### Scenario: Duplicate refused
- **GIVEN** an internal person with a `public_id`
- **WHEN** the same value is written on another person
- **THEN** the write fails

#### Scenario: Several external persons
- **WHEN** two external persons are created
- **THEN** both exist, without `public_id`

### Requirement: Identifier in events
The `fields` of every person and structure event, `deleted` included, SHALL
have a `public_id` key. Its value SHALL be `null` for external agents.

#### Scenario: Internal person
- **WHEN** an `updated` event is sent for an internal person
- **THEN** its `fields` have the `public_id` stored on the node

#### Scenario: Deleted event
- **WHEN** a `deleted` event is sent for an internal structure still in the graph
- **THEN** its `fields` have the `public_id` stored on the node

#### Scenario: External institution
- **WHEN** an event is sent for an external institution
- **THEN** its `fields` have `public_id` set to `null`

### Requirement: Bulk commands include persons without the external property
Commands that act on all internal persons SHALL include persons that have no
`external` property.

#### Scenario: Dispatch for an old node
- **GIVEN** a person node without an `external` property
- **WHEN** `people dispatch-all updated` is run
- **THEN** an event is sent for this person

### Requirement: Assign command
`public-ids assign` SHALL give a `public_id` to every internal node that lacks
one, and print the number per label. It SHALL leave other nodes unchanged. It
SHALL accept a label, a batch size and `--dry-run`, which writes nothing. It
SHALL send no event, and SHALL remind the user to dispatch them.

#### Scenario: First run
- **GIVEN** two internal persons without `public_id`, one with, and one external person
- **WHEN** `public-ids assign` is run
- **THEN** the two persons get a `public_id`, the third keeps its own, and the external one has none

#### Scenario: Second run
- **GIVEN** `public-ids assign` has been run
- **WHEN** it is run again
- **THEN** it reports 0 nodes and changes nothing

#### Scenario: Dry run on one label
- **GIVEN** an internal person and an internal structure without `public_id`
- **WHEN** `public-ids assign --label Person --dry-run` is run
- **THEN** it reports one person, does not mention structures, and writes nothing

### Requirement: Check command
`public-ids check` SHALL print, per label, the number of internal nodes without
`public_id`, and SHALL exit with status 1 if there is any, 0 otherwise.

#### Scenario: Incomplete graph
- **GIVEN** an internal structure without `public_id`
- **WHEN** `public-ids check` is run
- **THEN** it reports one organisation unit and exits with status 1

#### Scenario: Complete graph
- **GIVEN** every internal node has a `public_id` and an external person has none
- **WHEN** `public-ids check` is run
- **THEN** it exits with status 0

### Requirement: Export command
`public-ids export --output FILE` SHALL write the label, `uid` and `public_id`
of every internal node that has one. Since the file links public identifiers to
local ones, it SHALL be readable and writable by its owner only. The command
SHALL refuse to overwrite an existing file.

#### Scenario: Export
- **GIVEN** an internal person and an internal structure with a `public_id`, and an external person
- **WHEN** `public-ids export --output ids.csv` is run
- **THEN** `ids.csv` has one row for the person and one for the structure, and only its owner can read it

#### Scenario: Existing file
- **GIVEN** the file `ids.csv` exists
- **WHEN** `public-ids export --output ids.csv` is run
- **THEN** it is refused with status 1 and the file is unchanged

### Requirement: Import file validation
`public-ids import FILE` SHALL check the whole file before writing. An unknown
label, a missing value, a value that is not a lowercase UUID version 4, or a
node or `public_id` appearing twice for a label SHALL refuse the import with
the line numbers, exit with status 1 and write nothing.

#### Scenario: Duplicate value
- **GIVEN** a file whose lines 2 and 5 give the same `public_id` to two persons
- **WHEN** it is imported
- **THEN** the command names the lines, exits with status 1, and no node is changed

### Requirement: Import command
`public-ids import FILE` SHALL set each `public_id` on the internal node with
the same label and `uid`. It SHALL report the `uid`s it does not find without
failing. All accepted values SHALL be written together or not at all. `--dry-run` SHALL
print the same report and write nothing.

#### Scenario: Restore on nodes without identifier
- **GIVEN** an internal person `local-jdoe` without `public_id` and a file giving one
- **WHEN** the file is imported
- **THEN** the person has the `public_id` of the file

#### Scenario: Person who has left
- **GIVEN** a file with a `uid` that is not in the graph
- **WHEN** it is imported
- **THEN** the `uid` is reported, the other rows are applied, and the command exits with status 0

#### Scenario: Import repeated
- **GIVEN** a file already imported
- **WHEN** it is imported again
- **THEN** nothing changes and the command exits with status 0

#### Scenario: Value held by a node absent from the file
- **GIVEN** a person absent from the file who holds a `public_id` the file gives to another person
- **WHEN** the file is imported with `--replace`
- **THEN** the command reports the failure, exits with status 1, and no node is changed

### Requirement: Import refusals
`import` SHALL leave unchanged and report a node that is external and, without
`--replace`, a node that has a different `public_id`. It SHALL apply the other
rows and then exit with status 1.

#### Scenario: Different existing value
- **GIVEN** an internal person whose `public_id` differs from the file
- **WHEN** the file is imported without `--replace`
- **THEN** the person keeps their `public_id`, the conflict is reported, and the command exits with status 1

#### Scenario: Node now external
- **GIVEN** a file with the `uid` of a person who is external in the graph
- **WHEN** it is imported, with or without `--replace`
- **THEN** the person is unchanged, the refusal is reported, and the command exits with status 1

### Requirement: Import after a rebuild
With `--replace`, `import` SHALL overwrite the existing `public_id` of internal
nodes with the values of the file. It SHALL send no event, and SHALL remind the
user to dispatch them.

#### Scenario: Rebuilt graph
- **GIVEN** an exported file, and a graph rebuilt from empty where the same persons and structures have new `public_id` values
- **WHEN** the file is imported with `--replace`
- **THEN** each of them has its exported `public_id` again

#### Scenario: Two values exchanged
- **GIVEN** two persons whose `public_id` values are exchanged compared with the file
- **WHEN** the file is imported with `--replace`
- **THEN** each has the value of the file

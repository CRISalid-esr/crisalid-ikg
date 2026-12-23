# projects-event-consumer Specification

## Purpose

Receives the `projects_event` messages broadcast by the directory bridge and
keeps the project subgraph in step with them: creation, update, deletion, and
safe handling of repeated or out-of-order messages.

## Requirements

### Requirement: Message intake
The system SHALL consume `projects_event` messages published on the
`directory` exchange with routing key `event.projects.project.*.batch`, from a
dedicated queue that has a dead-letter queue. Messages SHALL be processed one
at a time, in the order they are delivered, by a single worker, even when
messages arrive faster than they are processed.

#### Scenario: Created project message
- **WHEN** a message with routing key `event.projects.project.created.batch` is published on the `directory` exchange
- **THEN** the system receives it and processes it as a project event

#### Scenario: Two projects sharing a new funder
- **GIVEN** two messages whose fundings name the same organisation, unknown to the graph
- **WHEN** both messages are delivered
- **THEN** the second is processed after the first has finished, and the organisation exists once in the graph

#### Scenario: Messages arriving faster than they are processed
- **GIVEN** the projects worker busy and enough project messages waiting to reach the threshold at which parallel topics get an extra worker
- **WHEN** another project message is delivered
- **THEN** it waits in the queue, no second worker is started, and it is processed after the messages delivered before it

### Requirement: Message validation
The system SHALL validate each message against the `projects_event` contract,
format version 0.1.0, before writing anything. A message that is not valid
SHALL be rejected without any change to the graph, and SHALL end in the
dead-letter queue.

#### Scenario: Contract examples
- **WHEN** each example message of the contract (`contracts/projects_event/examples/`) is validated
- **THEN** all of them are accepted

#### Scenario: Unknown field
- **WHEN** a message carries a field that the contract does not define
- **THEN** the message is rejected and the graph is unchanged

#### Scenario: Entity without an `oscar` identifier
- **WHEN** a message carries a funding whose identifiers hold no identifier of type `oscar`
- **THEN** the message is rejected and the graph is unchanged

### Requirement: Upsert from full state
For event types `created`, `updated` and `unchanged`, the system SHALL bring
the project subgraph to the state described by the message, whatever the
event type says and whether or not the project already exists.

#### Scenario: Project created
- **GIVEN** no project `oscar:project:1042` in the graph
- **WHEN** a `created` message for it is processed
- **THEN** the project and its nested entities are in the graph

#### Scenario: `updated` for a project missing from the graph
- **GIVEN** no project `oscar:project:1042` in the graph
- **WHEN** an `updated` message for it is processed
- **THEN** the project is created as described by the message

#### Scenario: `created` for a project already in the graph
- **GIVEN** project `oscar:project:1042` in the graph
- **WHEN** a `created` message for it with a different status is processed
- **THEN** the project is updated and exists once

### Requirement: Nested entities absent from a message are removed
When a message is processed, the system SHALL remove from the graph the parts,
contributions, fundings and funding applications of the project that the
message no longer contains, and their relationships.

#### Scenario: Funding removed at the source
- **GIVEN** a project in the graph with two fundings
- **WHEN** an `updated` message carrying only one of them is processed
- **THEN** the other funding and its application are no longer in the graph

#### Scenario: Contribution removed at the source
- **GIVEN** a project in the graph with a contribution of person A and one of person B
- **WHEN** an `updated` message carrying only the contribution of person A is processed
- **THEN** the contribution of person B is removed, and person B is still in the graph

### Requirement: Stable project nodes across updates
An update SHALL keep the existing node of every project, part, contribution,
funding and application that is still in the message, identified by its
`oscar` key.

#### Scenario: Update of a project status
- **GIVEN** project `oscar:project:1042` in the graph
- **WHEN** an `updated` message changes its status
- **THEN** the same project node carries the new status

### Requirement: Deletion
For event type `deleted`, the system SHALL delete the project, its parts,
contributions, fundings and funding applications. Persons, directory
structures, source persons, source organisations and authority organisations
SHALL NOT be deleted. A `deleted` message for a project that is not in the
graph SHALL be accepted and change nothing.

#### Scenario: Deleted project
- **GIVEN** a project in the graph with one funding, one application and a contribution of a directory person
- **WHEN** a `deleted` message for it is processed
- **THEN** the project, funding, application and contribution are gone, and the person is still in the graph

#### Scenario: Deleted message received twice
- **GIVEN** a project already deleted by a first `deleted` message
- **WHEN** the same message is processed again
- **THEN** the message is accepted and the graph is unchanged

### Requirement: Identical messages are skipped
The system SHALL recognise a message whose project data is identical to the
last one fully applied for that project, and SHALL NOT write to the graph nor
resolve agents again for it.

#### Scenario: Same message twice
- **GIVEN** a `created` message already applied, with every agent linked
- **WHEN** an `unchanged` message with the same project data is processed
- **THEN** nothing is written to the graph and the project is reported as unchanged

#### Scenario: Same data with another event type
- **GIVEN** a message already applied, with every agent linked
- **WHEN** an `updated` message with the same project data is processed
- **THEN** nothing is written to the graph

### Requirement: Retry after a skipped agent
When applying a message left at least one agent unlinked because it was
missing from the directory data of the graph, the system SHALL process the
next message for that project in full, even if its project data is identical.

#### Scenario: Person arrives after the project
- **GIVEN** a message applied while its principal investigator, login `ckervella`, was not in the graph
- **AND** that person has since been created
- **WHEN** an `unchanged` message with the same project data is processed
- **THEN** the contribution of that person is created

### Requirement: Lifecycle signals
After processing a message, the system SHALL emit one internal signal
carrying the project uid: created, updated, unchanged or deleted, according
to what happened in the graph. The system SHALL NOT publish project events on
the `graph` exchange.

#### Scenario: Signal after a creation
- **WHEN** a message creates project `oscar:project:1042`
- **THEN** a project-created signal is emitted with uid `oscar:project:1042`

#### Scenario: Signal for an identical message
- **WHEN** an identical message is skipped
- **THEN** a project-unchanged signal is emitted

#### Scenario: No outbound event
- **WHEN** a project is created, updated or deleted
- **THEN** no message is published on the `graph` exchange

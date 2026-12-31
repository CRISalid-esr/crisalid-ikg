# person-events Specification

## Purpose

Tells clients of the `graph` exchange, through the action of person events,
whether a saved person has changed in the graph, and keeps this decision
independent from the harvesting of publications.

## Requirements

### Requirement: Action reflects the stored change
When an existing person is saved, the system SHALL send an `updated` event if
the person stored in the graph differs after the save, and an `unchanged` event
otherwise. The compared data SHALL be the display name and its variants, names,
identifiers with their flags, memberships, employments with their position,
`external` and `public_id`.

#### Scenario: New laboratory
- **WHEN** a person is saved with a membership of another structure of the graph
- **THEN** an `updated` event is sent

#### Scenario: One membership of several is replaced
- **WHEN** a person who is a member of structures A and B is saved with memberships of A and C
- **THEN** an `updated` event is sent

#### Scenario: New employer or position
- **WHEN** a person is saved with another employer, or another position in the same institution
- **THEN** an `updated` event is sent

#### Scenario: New name
- **WHEN** a person is saved with another name, display name or display name variant
- **THEN** an `updated` event is sent

#### Scenario: Identifier confirmed
- **WHEN** an identifier of a person is confirmed and its stored flags change
- **THEN** an `updated` event is sent

#### Scenario: External person becomes internal
- **WHEN** an external person is saved as internal
- **THEN** an `updated` event is sent

#### Scenario: Missing public identifier is filled
- **WHEN** an internal person without `public_id` is saved with no other change
- **THEN** an `updated` event is sent

### Requirement: Saving the same data again gives unchanged
The system SHALL send an `unchanged` event when a save leaves the stored person
as it was, even if the received data holds elements that are not stored or are
stored in another form.

#### Scenario: Dates are received
- **WHEN** the same person with dated memberships and employments is saved twice
- **THEN** the second save sends an `unchanged` event

#### Scenario: Unknown structure
- **WHEN** the same person with a membership of a structure absent from the graph is saved twice
- **THEN** the second save sends an `unchanged` event

#### Scenario: Structure created in between
- **WHEN** that structure is created and the same person is saved again
- **THEN** an `updated` event is sent

#### Scenario: Names with surrounding spaces
- **WHEN** the same person whose names have leading or trailing spaces is saved twice
- **THEN** the second save sends an `unchanged` event

#### Scenario: Position with a title
- **WHEN** the same person with an employment position is saved twice
- **THEN** the second save sends an `unchanged` event

#### Scenario: Person read then saved
- **WHEN** an internal person with a `public_id` is resaved by command
- **THEN** an `unchanged` event is sent and the stored person is the same

### Requirement: Order is not a change
The system SHALL ignore the order of display name variants, names, first and
last names within a name, identifiers, memberships and employments.

#### Scenario: Same data in another order
- **WHEN** a person is saved with the same data, each list being in another order
- **THEN** an `unchanged` event is sent

### Requirement: One event for each save
Each successful save of an existing person SHALL send exactly one person event,
in batch mode, whichever way the save was requested.

#### Scenario: Several changes at once
- **WHEN** a person is saved with another name, another membership and another identifier
- **THEN** exactly one person event is sent, with the action `updated`

#### Scenario: Directory message of type unchanged
- **WHEN** a directory message of type `unchanged` carries a person whose stored membership differs
- **THEN** exactly one person event is sent, with the action `updated`

### Requirement: Harvesting depends on identifiers only
The system SHALL request the harvesting of publications when an existing person
is updated with identifiers, flags included, that differ from the stored ones.
No other change SHALL request it. This decision SHALL NOT depend on the action
of the person event.

#### Scenario: Change without new identifier
- **WHEN** a person is updated with another name, membership or employment and the same identifiers
- **THEN** an `updated` event is sent and no harvest is requested

#### Scenario: New identifier
- **WHEN** a person is updated with an additional identifier
- **THEN** an `updated` event is sent and a harvest is requested

#### Scenario: Confirmed identifier received without its flags
- **WHEN** a person whose identifier is confirmed is updated with the same identifier without flags, and nothing else changes
- **THEN** a harvest is requested and an `unchanged` event is sent

### Requirement: No harvest for directory messages of type unchanged
The system SHALL NOT request a harvest when it processes a directory message of
type `unchanged` for an existing person, even if identifiers differ.

#### Scenario: Different identifiers
- **WHEN** a directory message of type `unchanged` carries an identifier that is not stored
- **THEN** an `updated` event is sent and no harvest is requested

### Requirement: People are read completely
The system SHALL read a person with all their stored names, identifiers,
memberships and employments, for comparisons, saves and event payloads.

#### Scenario: Several values of each kind
- **WHEN** a person with two names, two memberships and two employments is read
- **THEN** each of them is returned exactly once

#### Scenario: Event payload
- **WHEN** an event is sent for a person with two memberships and two employments
- **THEN** its payload holds both memberships and both employments

#### Scenario: Resave keeps every name
- **WHEN** a person with two names is resaved by command, or one of their identifiers is confirmed
- **THEN** both names are still stored

### Requirement: Partial names are kept
Updating a person SHALL store every received name that has at least a first name
or a last name.

#### Scenario: Name without last name
- **WHEN** an existing person is updated with a name that has only first names
- **THEN** the name is stored with its first names

#### Scenario: Name without first name
- **WHEN** an existing person is updated with a name that has only last names
- **THEN** the name is stored with its last names

### Requirement: Employments with and without position
The system SHALL save a person who has several employments in the same
institution, whether or not each has a position.

#### Scenario: Only one has a position
- **WHEN** an existing person with two employments in one institution, one with a position and one without, is updated
- **THEN** the save succeeds and both employments are stored

### Requirement: Concurrent saves do not hide a change
When several saves of the same person overlap, the system SHALL compare each one
with the state left by the save before it.

#### Scenario: A save restores the previous state
- **WHEN** a save changes a person while another, already started, writes back the former data after it
- **THEN** both saves send an `updated` event

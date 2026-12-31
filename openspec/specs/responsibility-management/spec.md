# responsibility-management Specification

## Purpose

Defines how the responsibilities that persons hold in organisation units are
represented in the graph, validated, changed over time and searched.

## Requirements

### Requirement: Responsibility node
A responsibility SHALL be a node labelled `Involvement` and `Responsibility`,
linked from one person by `HAS_RESPONSIBILITY`, to one organisation unit by
`HAS_TARGET` and to one position by `HAS_POSITION`. It SHALL store a generated
unique UUID as `uid`, its `source`, `created_at` and `updated_at`, and
`start_date` and `end_date` when given.

#### Scenario: Director of a research unit
- **GIVEN** an internal person `local-jdoe` and an internal research unit `local-U123`
- **WHEN** a responsibility with position `D30` starting on 2025-01-01 is created from the command line
- **THEN** `(:Person {uid: "local-jdoe"})-[:HAS_RESPONSIBILITY]->(:Involvement:Responsibility)-[:HAS_TARGET]->(:OrganizationUnit {uid: "local-U123"})` exists
- **AND** the responsibility is linked by `HAS_POSITION` to the position of code `D30`, and has a UUID, source `cli`, start date 2025-01-01 and no `end_date` property

### Requirement: Responsibility labels
A responsibility SHALL accept at most one label per language, stored as a
literal of type `responsibility_label` linked by `HAS_LABEL`. These labels
SHALL take precedence over those of the position when displayed.

#### Scenario: One-off mission title
- **WHEN** a responsibility with position `H40` is created with the French label "Chargé de mission sobriété"
- **THEN** it is linked by `HAS_LABEL` to a literal with that value, language `fr` and type `responsibility_label`

#### Scenario: Label replaced
- **GIVEN** a responsibility with a French and an English label
- **WHEN** it is updated with another French label
- **THEN** it has the new French label and the unchanged English one

### Requirement: Internal persons only
Creating a responsibility for a missing or external person SHALL be refused
with a message giving the reason, and SHALL write nothing.

#### Scenario: External co-author
- **GIVEN** a person whose `external` property is true
- **WHEN** a responsibility is created for this person
- **THEN** it is refused because the person is external, and no responsibility exists

### Requirement: Internal organisations only
Creating a responsibility on a missing or external organisation SHALL be
refused with a message giving the reason, and SHALL write nothing.

#### Scenario: External institution
- **GIVEN** an institution whose `external` property is true
- **WHEN** a responsibility with position `P00` is created on it
- **THEN** it is refused because the institution is external, and no responsibility exists

#### Scenario: Internal institution
- **GIVEN** an institution whose `external` property is false
- **WHEN** a responsibility with position `P00` is created on it
- **THEN** the responsibility is created

### Requirement: Position applicability
Creating or updating a responsibility SHALL be refused when its position does
not exist or does not apply to the kind of its organisation.

#### Scenario: President of a team
- **WHEN** a responsibility with position `P00` is created on a team
- **THEN** it is refused because `P00` does not apply to a team

#### Scenario: Director of a doctoral school
- **WHEN** a responsibility with position `D30` is created on a doctoral school
- **THEN** it is created

#### Scenario: Unknown position
- **WHEN** a responsibility is created with position `P10/UNKNOWN`
- **THEN** it is refused because the position does not exist

### Requirement: Consistent dates, no other business rule
A responsibility whose `start_date` is after its `end_date` SHALL be refused.
Overlaps, several holders of one position, and the absence of a matching
membership or employment SHALL be accepted.

#### Scenario: Dates in the wrong order
- **GIVEN** a responsibility starting on 2025-09-01
- **WHEN** its end date is set to 2025-08-31
- **THEN** the update is refused and the responsibility is unchanged

#### Scenario: Two directors at once
- **GIVEN** a unit with a current director
- **WHEN** another person is made director of the same unit for the same period
- **THEN** both responsibilities exist

### Requirement: References by uid or identifier
A person or organisation SHALL be designated by its uid or by an identifier
type and value. An identifier SHALL be matched against internal nodes only.
No match, or several, SHALL be an error.

#### Scenario: UAI shared by an internal and an external node
- **GIVEN** an internal and an external institution both identified by UAI `0123456X`
- **WHEN** a responsibility is created on `uai:0123456X`
- **THEN** it targets the internal institution

#### Scenario: Ambiguous identifier
- **GIVEN** two internal organisations with the same identifier
- **WHEN** a responsibility is created on that identifier
- **THEN** it is refused with the uids of both organisations

### Requirement: Update of a responsibility
The position, dates and labels of a responsibility SHALL be modifiable, and
each date and label removable. Its person, organisation, `uid`, `source` and
`created_at` SHALL NOT change. `updated_at` SHALL be refreshed.

#### Scenario: End of a mandate
- **GIVEN** a responsibility without end date
- **WHEN** its end date is set to 2026-08-31
- **THEN** the same node has that end date, and everything else but `updated_at` is unchanged

#### Scenario: Unknown responsibility
- **WHEN** an update is requested for a uid that does not exist
- **THEN** an error says that the responsibility is not found

### Requirement: Deletion of a responsibility
Deleting a responsibility SHALL remove its node and relationships, and keep
the person, the organisation, the position and the literals.

#### Scenario: Created by mistake
- **WHEN** a responsibility is deleted
- **THEN** it no longer exists, and its person, organisation and position do

### Requirement: Independence from person and structure messages
Creating, updating or resaving a person or an organisation SHALL leave their
responsibilities unchanged.

#### Scenario: Person resaved after a directory message
- **GIVEN** a person holding a responsibility
- **WHEN** a message changes the memberships of this person
- **THEN** the responsibility and its relationships are unchanged

### Requirement: Deletion of either end
Any operation of IKG that deletes a person or an organisation unit SHALL also
delete the responsibilities attached to it.

#### Scenario: Merge of external persons
- **GIVEN** external persons, who hold no responsibility
- **WHEN** they are merged
- **THEN** no responsibility is created, changed or left without a person

### Requirement: Search of responsibilities
Responsibilities SHALL be searchable by any combination of person,
organisation, organisation label, position, generic code, category, and date.
Searching by generic code SHALL include its local positions.

#### Scenario: Current laboratory directors
- **GIVEN** a research unit director at `D30`, another at `D30/DIR_LABO`, a former one, and a faculty director
- **WHEN** current responsibilities are searched with label `ResearchUnit` and generic code `D30`
- **THEN** the first two are returned

### Requirement: Period of a responsibility
A responsibility SHALL be current at a date when its start is absent or not
after that date, and its end is absent or not before it.

#### Scenario: Last day of a mandate
- **GIVEN** a responsibility ending on 2026-08-31
- **WHEN** responsibilities are searched at 2026-08-31, then at 2026-09-01
- **THEN** it is returned by the first search only

#### Scenario: No dates
- **GIVEN** a responsibility without dates
- **WHEN** current responsibilities are searched
- **THEN** it is returned

### Requirement: Command line
The command line SHALL offer commands to create, update, delete, show and list
responsibilities and to list positions. Listings SHALL be tables by default
and JSON with `--json`. A refused operation SHALL print its reason and exit
with a non-zero status.

#### Scenario: Creation
- **WHEN** a responsibility is created from the command line
- **THEN** its uid is printed and the exit status is zero

#### Scenario: JSON listing
- **WHEN** responsibilities are listed with `--json`
- **THEN** the standard output holds a valid JSON array with the uid, person, organisation, position, dates, source and labels of each

#### Scenario: Refused creation
- **WHEN** a creation is refused
- **THEN** the reason is printed and the exit status is not zero

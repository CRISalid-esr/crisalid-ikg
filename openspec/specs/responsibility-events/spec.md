# responsibility-events Specification

## Purpose

Defines how client applications learn about responsibilities through the
person and organisation events published on the `graph` exchange.

## Requirements

### Requirement: Responsibilities in person events
The fields of every person event SHALL include `responsibilities`, the list of
all responsibilities of the person, past, current and future. Each SHALL give
`uid`, `start_date`, `end_date`, `source`, `position`, `labels`, and the uid
of the organisation as `organization_uid`.

#### Scenario: Person with a former and a current responsibility
- **GIVEN** a person with one ended and one current responsibility
- **WHEN** an event is published for this person
- **THEN** `responsibilities` has both, each with its dates in ISO format and its `organization_uid`

#### Scenario: Person without responsibility
- **WHEN** an event is published for a person without responsibility
- **THEN** `responsibilities` is an empty list and the other fields are unchanged

### Requirement: Responsibilities in organisation events
The fields of every organisation event SHALL include `responsibilities`, with
the same content as in person events, except that `person_uid` replaces
`organization_uid`. The list SHALL only hold responsibilities whose target is
this organisation.

#### Scenario: Unit with a director, in an institution with a president
- **WHEN** an event is published for the unit
- **THEN** `responsibilities` has the director, with their `person_uid`, and not the president

### Requirement: Position in payloads
The `position` of a responsibility SHALL give `code`, `generic_code`,
`local_code` (null for a generic position), `category`, and `labels`. Labels
SHALL be objects with `value` and `language`.

#### Scenario: Local position
- **WHEN** a responsibility with position `P10/VP_RECHERCHE` is published
- **THEN** its position has code `P10/VP_RECHERCHE`, generic code `P10`, local code `VP_RECHERCHE`, category `organizational` and its labels

### Requirement: Events on responsibility changes
Creating, updating or deleting a responsibility SHALL publish an `updated`
event for its person and one for its organisation, reflecting the graph after
the change. Both SHALL be sent as interactive messages.

#### Scenario: Responsibility deleted
- **WHEN** a responsibility is deleted
- **THEN** an interactive `updated` event is published for the person and for the organisation, neither of which lists it

#### Scenario: Refused creation
- **WHEN** the creation of a responsibility is refused
- **THEN** no event is published

### Requirement: No event on the passing of time
IKG SHALL NOT publish an event because a responsibility reaches its start or
end date. Clients evaluate the dates carried by the payload.

#### Scenario: Mandate ending
- **GIVEN** a responsibility ending on 2026-08-31, already published
- **WHEN** that date passes
- **THEN** no event is published, and later events of the person still list the responsibility with its end date

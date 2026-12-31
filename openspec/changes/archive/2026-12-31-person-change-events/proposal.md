# Proposal

## Why

Clients of the `graph` exchange use the action of an event to know whether they
have something to do. For people it is wrong: IKG sends `updated` only when
identifiers change, so a new laboratory, employer or name is signalled as
`unchanged`. CRISalid open data ignores `unchanged` events, and is about to
publish people with their memberships and employments. See
`docs/intents/person-change-events.md`.

## What Changes

- Saving an existing person sends `updated` when the person stored in the graph
  has changed, and `unchanged` otherwise.
- Harvesting becomes a separate decision, taken in the same cases as today.
- Fix: a person is read with all their names, memberships and employments.
  Today the read can keep only one of each, which truncates event payloads and
  makes any comparison unreliable. It also loses names when a person is read
  then saved (`resave` commands, addition or confirmation of an identifier).
- Fix: updating a person keeps a name that has only first names or only last
  names. Today it is lost.
- Fix: a person with two employments in the same institution, one of them
  without position, can be updated.
- The internal signal `person_identifiers_updated` is removed. It produced the
  same event as `person_updated`.

### Out of scope

- Dates on memberships and employments, received but not stored.
- Responsibilities, which already send their own `updated` events.
- `created` and `deleted` events, and the format of payloads.
- Structure and document events.
- People whom the directory no longer lists, or signals as deleted.
- External persons merged or modified by the processing of documents.
- A list of the changed fields in the event.
- Harvests started when a confirmed identifier comes back without its flags.
- Cleaning up the `PersonName` nodes without person left by the lost-name bug.

## Capabilities

### New Capabilities

- `person-events`: what the action of a person event means when an existing
  person is saved, when a save starts a harvest, and the completeness of the
  person that is compared and sent.

### Modified Capabilities

None.

## Impact

- `PersonDAO` and its `UpdateStatus`, `PeopleService`,
  `AgentIdentifierService.identifiers_are_identical`, `app/signals.py` and its
  wiring in `app/crisalid_ikg.py`.
- Cypher queries `get_person_by_uid` and `create_person_names`, and a new one
  that locks a person.
- Event payloads: same format, but `memberships` and `employments` are now
  complete.
- Clients: CRISalid open data receives the changes it needs. No effect expected
  on SoVisu+, which reads the person again whatever the action.
- No data migration.

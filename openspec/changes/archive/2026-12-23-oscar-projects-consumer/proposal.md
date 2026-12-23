# Proposal

## Why

CRISalid directory bridge (CDB) broadcasts research projects read from Oscar as
`projects_event` messages on the `directory` exchange, and nothing consumes
them. IKG must write projects, their parts, contributions, fundings and funding
applications into the graph, linked to the persons and organisations already
there.

Source intent: `docs/intents/oscar-projects-consumer.md`. Message contract
(normative): `contracts/projects_event/schema.json`, format version 0.1.0, in
the CDB repository.

## What Changes

### Consumer

- New inbound message processor for `projects_event` messages (routing key
  `event.projects.project.*.batch`), on the model of the structures processor.
  It runs serially, without parallel workers.
- Messages are validated with Pydantic models kept in step with the CDB JSON
  Schema; the CDB example messages are the test fixtures.
- Event types `created`, `updated`, `unchanged` and `deleted` are handled.
  - A message carries the full state of one top-level project. Writing it
    replaces the project's owned subgraph: owned nodes absent from the message
    are removed.
  - `deleted` hard-deletes the owned subgraph. Shared agents (persons,
    directory structures, source and authority organisations) are never
    deleted with a project.
  - A hash of the message is stored on the project, and an identical message
    is skipped. The hash is not stored when an agent was skipped (see below),
    so the next message retries.
- Blinker signals are emitted for the project lifecycle. No event is published
  on the `graph` exchange.

### Graph model

- Owned by a project: `Project`, its parts (`WorkPackage`, `Task`, linked by
  `IS_PART_OF`), `ProjectContribution`, `Funding`, `FundingApplication` and
  the description literals.
- UIDs of projects, parts, contributions, fundings and applications are
  derived from their `oscar` identifier.
- Relationships follow the "Expected mapping to the graph" table of the
  intent, with these additions:
  - `(:ProjectContribution)-[:ASSOCIATED_TO]->(:Funding)`, created when a
    contribution carries a `funding` field. Host and managing structures are
    not application requesters, so this is their only tie to a funding.
  - `PROVIDES` carries a `position` property (`funder`, `co_funder`).
- `Funding` keeps its `local` identifier (the Oscar number, "oscarnum"). The
  funding `name` is discarded.
- The three descriptions are text literals linked by `HAS_DESCRIPTION`, with
  the kind (`internal`, `public`, `generated`) as a `type` property on the
  edge. All three are embedded.
- On `updated`, a contribution's agent edge is re-pointed when the resolved
  agent changed (e.g. an external person who later enters the directory).

### Agent resolution

Embedded persons and organisations are resolved by the presence of a
directory key.

| Embedded agent | Directory key | Behaviour |
|---|---|---|
| Organisation | `local` | Link to the directory structure with that `local`. If none matches: log an error and skip. |
| Organisation | none | `SourceOrganization` (source `oscar`), then the existing cluster and authority organisation resolution. |
| Person | `local` (login) or `eppn` | Link to the directory person. If none matches: log an error and skip. |
| Person | none | `SourcePerson` (source `oscar`), then an external `Person`, joined to an existing one when an identifier matches. |

"Skip" means: a contribution whose agent is skipped is not created; for
providers, addressees and requesters only the edge is missing. The rest of the
project is written. The agent is expected to arrive later through the people
or structures messages, and the link is made on a later project message.

- `oscar` becomes a source value for source persons and source organisations.
- New identifier types: `oscar` (persons, organisations), `vat` and `duns`
  (organisations).

### Out of scope

- Outbound project events on the `graph` exchange and SoVisu+ display.
  `internal_description` is not filtered by IKG: when outbound events are
  added, they carry all three descriptions and client applications apply
  their own access control. This replaces the intent's constraint that IKG
  must hide it.
- Subjects of every scheme (`erc`, `local`, `keyword`): ignored by the
  consumer.
- Queue and dead-letter declarations in crisalid-deployment: a later change.
- Calls for proposals, call axes, project documents, `HAS_OUTCOME` and
  `REVISES` (not in the message).
- Any change to the message format, to CDB or to COA.
- Linking authority organisations to directory structures.

## Capabilities

### New Capabilities

- `projects-event-consumer`: intake of `projects_event` messages: validation
  against the contract, handling of the four event types, full-state
  replacement, idempotence and skip-on-identical-message, retry after skipped
  agents, lifecycle signals.
- `project-graph-model`: the project subgraph: node types, labels, UIDs,
  identifiers, relationships and their properties, descriptions and their
  embedding, ownership boundary between a project and shared agents.
- `project-agent-resolution`: how embedded persons and organisations are
  matched to directory agents, or resolved through the source and authority
  layers, and what happens when a directory agent is missing.

### Modified Capabilities

None: the project has no specs yet.

## Impact

- `app/amqp/`: new processor, processor factory entry, queue binding and
  listener in `AMQPInterface`.
- `app/settings/`: queue name, topic and routing key settings for projects.
- `app/models/`: new project, funding, application and project contribution
  models; `HarvestingSource`, `PersonIdentifierType` and
  `OrganizationIdentifierType` gain values.
- `app/services/`: new project service; reuse of `SourceOrganizationService`,
  `AuthorityOrganizationService`, `SourcePersonService` and the person DAO
  lookups.
- `app/graph/neo4j/`: new DAO, Cypher queries, `Neo4jDAOFactory` entry;
  `Neo4jSetup` gains uniqueness constraints for the new node types and an
  embeddable literal type for project descriptions.
- `app/signals.py` and `app/crisalid_ikg.py`: project lifecycle signals.
- Existing queries on `:Contribution` that are not anchored on a document
  (`merge_external_people`, `unlink_source_people_from_person`) will also see
  project contributions; their behaviour is covered by tests.
- Tests: CDB example messages as fixtures (synthetic data only).

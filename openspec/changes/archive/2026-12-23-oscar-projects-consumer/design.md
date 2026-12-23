# Design

## Context

See `proposal.md` for the motivation and the decisions taken with the product
owner. This document covers how they are implemented.

Facts of the current code that shape the approach:

- **Processors.** `AMQPInterface` declares and binds its own queues at startup
  (`_bind_queue(..., with_dlq=True)`), so the consumer works without the
  broker definitions of crisalid-deployment. The structures processor runs
  with `parallelism=False`; the people processor with parallel workers.
- **Organisation resolution.** `SourceOrganizationService.get_cluster` follows
  every `SourceOrganizationIdentifier`, whatever its type.
  `AuthorityOrganizationService.get_or_create_authority_organization` rebuilds
  a state's names from all source organisations of the cluster, so sources do
  not overwrite each other's names. A cluster without usable identifiers is
  matched by normalised name.
- **Sources.** `SourcedModel.source` only accepts `HarvestingSource` values.
  `SourceOrganization` and `SourcePerson` build their uid as
  `<source>-<source_identifier>`.
- **Person lookups.** `PersonDAO.find_by_identifier` finds a person by one
  identifier. `find_candidates_by_identifiers` also searches the identifiers
  of the source persons a person is recorded by, which is the only way to
  reach an external person (external persons carry no agent identifier).
- **Contributions.** Document contributions are `:Contribution` nodes without
  a uid, found by a `MERGE` on the document-person pattern.
  `merge_external_people` re-points every contribution of a merged person;
  `unlink_source_people_from_person` deletes an external person, with its
  contributions, once it has no source person left.
- **Literals.** Strings are `Literal` / `TextLiteral` nodes, merged on
  `(value, language, type)` or `(key, type)`. Embeddable ones carry the
  `:Embeddable` label, set in the `MERGE` query and listed in
  `Neo4jSetup._EMBEDDABLE_TYPES`.

## Goals / Non-Goals

**Goals:**

- A project message is turned into its subgraph by one service call, with the
  owned part written in a single transaction.
- Re-sending a message, in any order and any number of times, leaves the graph
  in the same state.
- Shared agents are resolved with the existing services, not with new matching
  logic.

**Non-Goals:**

- A read API (REST or GraphQL) for projects.
- Cleaning up literal nodes left without edges.
- Reworking how document contributions are stored.

## Decisions

### D1. Processing flow

```
AMQPProjectMessageProcessor            (decode, validate, dispatch on type)
        |
        v
ProjectService
   1. compare the message hash with the one stored on the project
        equal -> signal project_unchanged, stop
   2. resolve every embedded agent           (shared layer, own transactions)
        -> agent uid, or "skipped"
   3. write the owned subgraph               (one write transaction)
   4. store the hash, unless an agent was skipped
   5. signals: project_created | project_updated, literal_updated
        |
        v
ProjectDAO  -> Cypher in app/graph/neo4j/queries
```

- `created`, `updated` and `unchanged` all take this same upsert path. The
  signal reflects what happened in the graph, not the event type of the
  message: a `created` message for an existing project is an update, an
  `updated` message for a missing project is a creation.
  *Alternative:* separate create and update paths with fallbacks on conflict,
  as in the structures processor. Rejected: with full-state messages the two
  paths would do the same writes.
- `deleted` deletes the owned subgraph if the project exists, and does nothing
  otherwise.
- Agent resolution runs before the write transaction, because the reused
  services open their own transactions. A failure during the write leaves at
  most some shared agents created early, which is harmless: the next message
  finds them.

### D2. Queue, topic and worker

- Settings: `amqp_projects_topic = "projects"`,
  `amqp_projects_queue_name = "crisalid-ikg-projects-batch"`,
  `amqp_directory_project_event_routing_key = "event.projects.project.*.batch"`.
- The queue is bound to the `directory` exchange with a dead-letter queue, as
  the people and structures queues are.
- One worker (`parallelism=False`). Two projects often share funders and
  partners; resolving the same new organisation concurrently would race on
  the creation of its authority state.
  *Alternative:* parallel workers with a lock per organisation. Rejected: a
  few hundred messages per run do not need it.
- `listen` adds a worker to a topic whose inner queue reaches
  `amqp_prefetch_count - 2`. Topics attached with `parallelism=False` are
  remembered and excluded from that addition: their messages wait in the inner
  queue, which the AMQP prefetch already bounds. Parallel topics keep the
  dynamic addition. This also fixes the structures topic, which relies on the
  same single worker so that a child is processed after its parents.

### D3. Message models

- Pydantic models mirror the CDB JSON Schema: project node (recursive
  `parts`), contribution, funding, application, embedded person and
  organisation (discriminated on `entity`), identifier, literal.
- Models forbid unknown fields, as the schema does
  (`additionalProperties: false`). A message that does not validate is
  rejected and goes to the dead-letter queue.
- These models are message models only. They live in `app/models/projects/`
  and are not reused for agents: embedded agents are converted to
  `SourcePerson` / `SourceOrganization` when needed.
- A test runs every file of `contracts/projects_event/examples/` (copied into
  the IKG test data) through the models.

### D4. Identity

- The uid of a project, part, contribution, funding and application is the
  value of its `oscar` identifier, unchanged: `oscar:project:1042`,
  `oscar:activity:2087`, `oscar:activity:2087:application`,
  `oscar:participation:1042:9311:principal_investigator`.
  *Alternative:* `<type>-<value>` as for structures (`local-U123`), giving
  `oscar-oscar:project:1042`. Rejected: the value already starts with its
  source.
- Uniqueness constraints on `uid` are added for `Project`, `Funding`,
  `FundingApplication` and `ProjectContribution`.
- A message without an `oscar` identifier on an owned entity is rejected.

### D5. Graph model

Nodes and properties:

| Node | Labels | Properties |
|---|---|---|
| Top-level project | `Project` | `uid`, `acronym`, `code`, `status`, `start_date`, `end_date`, `message_hash` |
| Work package | `Project:WorkPackage` | same, without `message_hash` |
| Task | `Project:Task` | same, without `message_hash` |
| Contribution | `Contribution:ProjectContribution` | `uid`, `role`, `start_date`, `end_date` |
| Funding | `Funding` | `uid`, `status`, `start_date`, `end_date`, `monetary_amount_value`, `monetary_amount_currency` |
| Application | `FundingApplication` | `uid`, `status` |
| Identifier | `ProjectIdentifier`, `FundingIdentifier` | `type`, `value` |

Relationships:

| Relationship | Properties |
|---|---|
| `(part)-[:IS_PART_OF]->(project or part)` | |
| `(project or part)-[:HAS_NAME]->(:Literal {type: "project_name"})` | |
| `(project or part)-[:HAS_DESCRIPTION]->(:TextLiteral {type: "project_description"})` | `type`: `internal`, `public`, `generated` |
| `(project or part)-[:HAS_IDENTIFIER]->(:ProjectIdentifier)` | |
| `(funding)-[:HAS_IDENTIFIER]->(:FundingIdentifier)` | |
| `(agent)-[:HAS_CONTRIBUTION]->(:ProjectContribution)-[:HAS_TARGET]->(project or part)` | |
| `(:ProjectContribution)-[:ASSOCIATED_TO]->(:Funding)` | |
| `(project)-[:FUNDED_BY]->(:Funding)` | |
| `(organisation)-[:PROVIDES]->(:Funding)` | `position` |
| `(:FundingApplication)-[:REQUESTS]->(:Funding)` | |
| `(agent)-[:IS_REQUESTER_IN]->(:FundingApplication)` | `position` |
| `(organisation)-[:IS_ADDRESSEE_OF]->(:FundingApplication)` | `position` |

An agent is a `Person`, an `OrganizationUnit`, an
`AuthorityOrganizationState` or an `AuthorityOrganizationRoot`.

Choices behind the tables:

- **Kind as labels.** `kind` is not stored as a property; `WorkPackage` and
  `Task` are sub-labels of `Project`, as in the Confluence model.
- **Names as literals.** `names` is a language-tagged list in the message, and
  the graph stores strings as literals. Project names are embeddable
  (`project_name`), as document titles are.
  *Alternative:* a `name` property, as drawn in the Confluence diagram.
  Rejected: it would lose the language tag and the embedding.
- **Descriptions.** One literal type, `project_description`, embeddable. The
  kind is on the edge, so the same text used as public and internal
  description is one node with two edges, embedded once. Both
  `project_name` and `project_description` are added to
  `Neo4jSetup._EMBEDDABLE_TYPES`.
- **Identifiers as nodes.** Projects, parts and fundings keep all the
  identifiers of the message as identifier nodes: `oscar` for all, and
  `local` (the Oscar number) for fundings. Contributions and applications
  only have their `oscar` key, which is their uid.
  *Alternative:* a `local_identifier` property on `Funding`. Rejected: the
  graph already models identifiers as `(type, value)` nodes, and the message
  list is open to new types.
- **Monetary amount.** Stored as a number and a currency code. The message
  sends the value as a decimal string; it is converted on write.
  *Alternative:* keep the string. Rejected: amounts could not be summed or
  compared in Cypher.
- **Contribution role.** A single `role` property holding the message value.
  Document contributions use a `roles` list of LoC URIs; the two are told
  apart by the `ProjectContribution` label.
- **Subjects** are validated and then ignored.
- **Fundings on parts.** The message format allows `fundings` on any node; the
  writer handles them where they appear, although the source only produces
  them on top-level projects.

### D6. Replacing the owned subgraph

One write transaction per project:

1. `MERGE` the project and its parts by uid, set their properties, rebuild
   `IS_PART_OF`.
2. `MERGE` contributions, fundings and applications by uid, set their
   properties.
3. Delete every relationship of the owned nodes (to agents, literals,
   identifiers and each other) and recreate them from the message.
4. Delete owned nodes whose uid is not in the message.

"Owned" is found by traversal from the project: parts through `IS_PART_OF`,
contributions through `HAS_TARGET`, fundings through `FUNDED_BY`, applications
through `REQUESTS`.

- Recreating the edges to agents in step 3 is what re-points a contribution
  when its resolved agent changed.
- Literal and identifier nodes are shared and merged on their natural key;
  only their edges are removed. Their embeddings survive an update.
- A part that moves to another project of the same source is handled by the
  `MERGE` on uid: its `IS_PART_OF` edge is rebuilt by the project that now
  contains it.
- A funding that moves to another project, or to another part, is handled
  differently: its ownership edge `FUNDED_BY` is incoming, so it is not
  removed with the outgoing edges of the project being written. Step 3 also
  removes the incoming `FUNDED_BY` edges of the fundings of the message,
  whatever project or part they come from; the project being written
  recreates its own just after. The funding then belongs to the last message
  containing it, and the former project no longer reaches it by traversal:
  updating or deleting that project leaves the funding and its application
  untouched, even when its message arrives later. The message hash is not
  involved.

*Alternative:* delete the whole owned subgraph and recreate it. Rejected: node
identity would change on every update, which breaks anything that later
points to a project node (outcomes, user annotations).

Deletion uses the same traversal and detaches and deletes all owned nodes.

### D7. Message hash

- The hash is the SHA-256 of the `data` object serialised with sorted keys.
  It is stored as `message_hash` on the top-level project.
- An incoming message with the same hash is not processed further.
- When at least one agent was skipped, `message_hash` is removed, so the next
  message (CDB re-sends every project at each run) is processed in full and
  the missing link is retried.
- Authority resolution is therefore only repeated when the message changed or
  a directory agent was missing.

*Alternative:* always process, and skip only the resolution of unchanged
source organisations. Rejected: more state to track for the same result.

### D8. Agent resolution

Implemented in a `ProjectAgentResolver` used by `ProjectService`. It returns
an agent uid or a "skipped" marker, and caches results per message, since the
same agent is often embedded several times (contributor and requester).

**Organisation with a `local` identifier**

- Lookup with `OrganizationUnitDAO.find_by_identifier(LOCAL, value)`.
- Found: the agent is that `OrganizationUnit`.
- Not found: error log with the project uid, the role and the organisation's
  `oscar` key; skipped.

**Organisation without a `local` identifier**

- Build a `SourceOrganization` with source `oscar`, `source_identifier` the
  `oscar` key (uid `oscar-oscar:organization:6415`), the name, and all other
  identifiers of the message.
- `create_or_update_source_organization`, `get_cluster`, then
  `get_or_create_authority_organization`.
- `SourceOrganizationIdentifier` nodes are merged on (type, value) and shared
  between source organisations. When an update drops an identifier, only the
  `HAS_IDENTIFIER` relationship is removed, as for source persons. Deleting the
  node would fail while another source organisation uses it, and the message
  would be requeued forever. An unused identifier node is kept and reused by
  the next MERGE.
- The agent is elected with the rule already used for affiliation statements:
  the only state of the root; otherwise the state holding this source
  organisation; otherwise the root. That rule is moved from
  `SourceContributorMappingService` to `AuthorityOrganizationService` so both
  callers share it.
- `short_name`, `type_label`, `country_code`, `city` and `url` are not stored:
  `SourceOrganization` has no field for them.
- `OrganizationIdentifierType` gains `oscar`, `vat` and `duns`. `vat` and
  `duns` then take part in state matching. The `oscar` key is not written as
  a `SourceOrganizationIdentifier`: it is the source identifier.

**Person with a `local` or `eppn` identifier**

- Lookup with `PersonDAO.find_by_identifier`, `local` first, then `eppn`,
  keeping only internal persons.
- If the two identifiers lead to two different persons, the `local` match
  wins and a warning is logged.
- Not found: error log, skipped.

**Person without `local` and `eppn`**

- Build a `SourcePerson` with source `oscar`, `source_identifier` the `oscar`
  key, the names, and the other identifiers of the message.
- Resolve in this order:
  1. a person sharing one of those identifiers
     (`find_candidates_by_identifiers`), internal persons first;
  2. the person already recorded by this source person;
  3. a new external person, built as for unknown co-authors.
- Link the source person to the result with `SourcePersonDAO.link_to_person`.
  In the same transaction, for each distinct old external person losing a
  source person (all `RECORDED_BY` edges concerned are removed first):
  - no `oscar` source person left → its project links (`HAS_CONTRIBUTION` to
    a `ProjectContribution`, `IS_REQUESTER_IN` with its `position`) move to
    the new person, without duplicates; the contribution and application
    nodes are kept. Project links only come from Oscar source people;
  - an `oscar` source person left → its project links stay;
  - any source person left → it is kept with its document contributions;
  - none left → it is deleted with its remaining document contributions,
    never a `ProjectContribution`.
  Internal persons are never deleted or stripped. If the new person does not
  exist, nothing is unlinked, moved or deleted.
- `merge_people` (`merge_external_people.cypher`) also moves the
  `IS_REQUESTER_IN` edges of the merged person, with their `position` and
  without duplicates.
- The message hash is not cleared on these moves: the edges are moved, so
  projects not being processed stay correct.
- No matching by name.
- `HarvestingSource` gains `oscar`; `PersonIdentifierType` gains `oscar`.

### D9. Signals

- `project_created`, `project_updated`, `project_unchanged` and
  `project_deleted` are added to `app/signals.py`, each sent with
  `project_uid`.
- No listener publishes them on the `graph` exchange.
- `literal_updated` is sent after a write, so pending names and descriptions
  are embedded when embeddings are enabled.

### D10. Tests

- Model tests: every CDB example validates; a message with an unknown field
  is rejected.
- Service tests against Neo4j, one per example, asserting the resulting
  subgraph.
- Replacement: `created_tides` then an update without one funding and one
  contribution.
- Idempotence: the same message twice; the second emits `project_unchanged`
  and writes nothing.
- Skips: organisation with an unknown `local`, person with an unknown login,
  then the same message after the agent was created.
- External person: created once, reused by a second project, re-pointed when
  the person gains a login.
- Authority organisation: an Oscar organisation sharing a `siret` with an
  existing source organisation resolves to the same state.
- Regression: `merge_external_people` and `unlink_source_people_from_person`
  with a person holding both a document and a project contribution.

## Risks / Trade-offs

- **Home institution or laboratory without a `local` in Oscar** → it resolves
  to an authority organisation and not to the directory structure, even when
  its `nns` or `uai` matches one. This follows the rule chosen in the
  proposal; the fix is on the Oscar or COA side (fill the code).
- **`local` codes that are not directory structures** (COA types any code that
  is neither a UAI nor an RNSR as `local`) → the organisation is skipped at
  every run and its contributions never appear. Mitigation: the error log
  names the organisation, so the list can be reviewed after the first run.
- **A project with a skipped agent is processed in full at every run** → more
  work than for a complete project. Acceptable at this volume; the logs show
  how many projects are concerned.
- **Homonymous funders without identifiers** share one authority state, as
  harvested organisations without identifiers already do.
- **`vat` and `duns` enter state matching** → an existing state can gain these
  identifiers, and two states could be judged incompatible on them. Low risk:
  no other source provides them today.
- **External person losing a source person** → its project links move to the
  new person when no Oscar source person is left, so projects whose message
  is skipped by the hash stay correct; the person is deleted, with its
  document contributions, only when no source person at all is left. This
  also changes publication harvesting: an external person still recorded by
  another source person is no longer deleted. Covered by the tests of
  section 9.
- **Project ordering against people and structures** → a project can arrive
  before the agents it references. The skip-and-retry rule absorbs it, at the
  cost of one run of delay.
- **Monetary amounts as floating-point numbers** → rounding in sums. Accepted
  for display and rough aggregation; the source remains Oscar.

## Migration Plan

- No data migration: all node types are new.
- `Neo4jSetup` creates the new constraints at startup, idempotently.
- The queue and its dead-letter queue are declared by IKG at startup. Until
  crisalid-deployment lists them in the broker definitions (later change),
  they exist only once IKG has started.
- Rollback: deploy the previous version. The queue keeps receiving messages
  with no consumer and should be purged or deleted. Project nodes left in the
  graph are inert; they can be removed by label.

## Open Questions

- Whether literal nodes left without edges after an update should be cleaned
  up. This concerns all literals of the graph, not only projects.

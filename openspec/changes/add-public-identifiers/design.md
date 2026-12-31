# Design

## Context

See proposal.md - Why. Relevant current state:

- `create_person`, `update_person` and `create_organization_unit` are the only
  live queries that write these nodes' own identity. The last one uses
  `apoc.create.node($labels, $properties)`.
- `update_person` is a `MERGE`, but never creates: `PersonDAO` raises
  `NotFoundError` first when the node is missing.
- An external person can become internal. A user editing a contribution can
  create an external `orcid-...` person; a directory message without `local`
  identifier then computes the same `uid`, falls back from creation to update,
  and `update_person` sets `external = false`.
- An external unit cannot: the update path of `OrganizationUnitDAO` never
  writes `external`.
- `create_person` ends with an `UNWIND` on identifiers, so a `RETURN` after it
  yields no row when there are none.
- Services and HTTP routes return the object they received. Event factories
  read the agent from the graph.
- `external` may be missing on old person nodes. Summary queries treat that as
  internal; `get_all_person_uids` does not.
- `Neo4jSetup.run()` also runs before every CLI command.

## Goals / Non-Goals

**Goals:**
- One rule for assignment, valid for all write paths.
- A failed or repeated operation leaves the graph in a known state.

**Non-Goals:**
- Preventing a manual Cypher query from changing a `public_id`.
- Avoiding the temporary identifiers of a rebuild.

## Decisions

### Assignment in the write queries

After `external` is set, each write query applies:

```cypher
SET n.public_id = CASE
  WHEN coalesce(n.external, false) THEN n.public_id
  ELSE coalesce(n.public_id, randomUUID())
END
```

In the external case, writing back the current value keeps the identifier of a
person who becomes external, or leaves the property absent.

- `create_person`: before the names and identifiers.
- `update_person`: after `external` is updated.
- `create_organization_unit`: after `apoc.create.node`.
- Unit update: it writes no node property today, so a small query is added in
  the same transaction.

Alternative: `ON CREATE SET` in `update_person`. Rejected: that branch never
runs, and an external person who becomes internal would get nothing.

Alternative: generate the value in Python. Rejected: `create_or_update` would
need to know whether the node exists to decide whether the value applies.

### Value read back from the graph

`Person` and `OrganizationBase` get an optional `public_id`, filled when they
are read from the graph. Inbound objects are built from the same models, so a
received value could travel with them. The DAOs therefore never pass it to a
query, and set the field of the object from the value returned by the write
query, in every create and update. A received value is always overwritten,
without filtering in each processor and route.

`create_person` creates the identifiers in a `FOREACH` instead of the final
`UNWIND`, so that it always returns one row.

### Events

The factories add `public_id` from the agent they read, or `None` if it is
external. The key is always present, so that clients can tell "no public
identifier" from "older IKG version". Structure payloads have no `external`
field; none is added.

### Service and DAO of the commands

`PublicIdentifierService` and `PublicIdentifierDAO`, registered in the DAO
factory under a `PublicIdentifier` model (`label`, `uid`, `public_id`). The
label is an enum of `Person` and `OrganizationUnit`, passed as a parameter and
compared with `labels(n)` on a pattern restricted to these two labels, never
interpolated. The DAO works on both labels, so putting it in either existing
DAO would duplicate it.

`assign` commits one transaction per batch, until a batch changes no node. An
interruption is repaired by running it again.

### Import in one transaction

1. The service parses and validates the whole file.
2. In one transaction, the DAO reads the current state of the listed nodes and
   sorts the rows: not found, external, identical, conflict, to write.
3. It removes `public_id` from the nodes to write, then sets the new values.
   Without the removal, exchanged values would break the uniqueness
   constraint.
4. A value held by a node outside the rows to write breaks the constraint: the
   transaction is rolled back and the command fails.

`--dry-run` stops after step 2, so it cannot predict a failure in step 4.

A single transaction is acceptable: the file has one short row per internal
agent, thousands at most.

Alternative: one transaction per row. Rejected: a failure would leave a mix of
exported and temporary identifiers.

### Export file

CSV with the header `label,uid,public_id`, sorted by label and `uid` so that two
exports can be compared. It is opened with exclusive creation and mode `0600`
from the start, not changed afterwards. Refusing to overwrite protects the
original export: one made after a rebuild lacks the people who have left.

### Constraints

`person_public_id_unique` and `organization_unit_public_id_unique`, for every
edition. Neo4j uniqueness ignores nodes without the property. No `NOT NULL`
constraint: external nodes have none, and it would be attempted before `assign`
can run. `check` verifies completeness.

## Risks / Trade-offs

- [Clients keep no or temporary identifiers if the operator forgets to
  dispatch events after `assign` or `import`] → both commands print the two
  `dispatch-all` commands to run; documented in `README.md`.
- [Rebuilt graph exposed before `import --replace`] → temporary identifiers
  become public. Documented as a mandatory step of the rebuild.
- [Export file leaked: it reveals the local identifier behind each public one]
  → owner-only permissions, documented as confidential and never to be
  committed.
- [A person who left before a rebuild comes back, and gets a new identifier] →
  keep the original export and import it again with `--replace`.
- [An old IKG version running during deployment creates nodes without
  `public_id`] → `assign` can be run again; `check` detects it.
- [`structures dispatch-all` also sends external units] → unchanged; their
  `public_id` is `null`.

## Migration Plan

1. Deploy IKG. The constraints are created at startup.
2. Run `public-ids assign`, then `public-ids check`.
3. Run `people dispatch-all updated` and `structures dispatch-all updated`.
4. Run `public-ids export` and store the file safely.
5. Extend the Apollo schema (follow-up).

For a rebuild: export, harvest into the empty graph, `import --replace`,
`check`, dispatch as in step 3, then expose the graph to clients.

Rollback: deploy the previous version. It ignores the property and leaves it in
place. Run `assign` after upgrading again.

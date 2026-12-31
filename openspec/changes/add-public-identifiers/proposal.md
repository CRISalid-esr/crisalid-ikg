# Proposal

## Why

CRISalid open data needs a public address for each published object. The `uid`
of the institution's own persons and organisation units embeds a local
identifier (`local-jdoe`) that must not be exposed, and IKG is the reference
source for these objects. See `docs/intents/public-identifiers.md`.

## What Changes

- New property `public_id` on internal `Person` and `OrganizationUnit` nodes:
  an opaque UUID, assigned by the graph, never changed. `uid` stays the
  internal key.
- Every write that leaves such a node internal gives it a `public_id` if it
  has none: at creation, and when an external person becomes internal.
- New CLI group `public-ids`: `assign` for existing nodes, `check`, and
  `export` / `import` to keep the identifiers when the graph is rebuilt.
- `public_id` in the `fields` of person and structure events.
- Uniqueness constraints on `public_id`.
- A person node without an `external` property counts as internal everywhere:
  today `people dispatch-all` and the other bulk commands on people skip it.

### Out of scope

- External persons and external units. They are not published at an address
  of their own. Their `uid` can embed a local identifier or an Oscar key, so
  clients must not expose it.
- Documents, authority organisations, responsibilities, journals, concepts,
  contributions, memberships, employments, projects, and the source layer.
- Following an agent whose local identifier changes, and redirections between
  merged nodes.
- Sending events automatically after `assign` or `import`: operators run
  `dispatch-all` themselves.
- **Apollo schema** (`crisalid-apollo`) and the message catalog of
  `crisalid-deployment`: follow-ups. Open data cannot read `public_id` until
  the first is done.

## Capabilities

### New Capabilities

- `public-identifiers`: which nodes have a public identifier, how it is
  assigned and kept, how it reaches clients, and the commands that assign,
  check, export and import it.

### Modified Capabilities

None.

## Impact

- Cypher queries `create_person`, `update_person`, `create_organization_unit`
  and `get_all_person_uids`; `PersonDAO` and `OrganizationUnitDAO`.
- `Person` and `OrganizationBase` models: new optional field.
- New service, DAO and `app/commands/` module for the `public-ids` group.
- `Neo4jSetup`: two constraints, in every edition.
- Person and structure event payloads: one added field, backward compatible.
- Operations: `assign` must be run once after deployment, then the events
  dispatched. The export file is confidential.

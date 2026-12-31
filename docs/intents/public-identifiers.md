# Intent: Public identifiers

## Why
CRISalid open data publishes part of the graph as linked data, and needs a
public address for each published object. For most objects the `uid` can
serve as it is. For the institution's own agents it cannot: the `uid` of an
internal person or organisation unit embeds a local identifier
(`local-jdoe`), which must not be publicly exposed.

The institution is also the reference source for these agents. IKG is where
they live, so IKG is where their public identifier belongs. The same is true
of research projects, which are left for later (see Scope).

## What
A new property, `public_id`, on **internal** agents: `Person` and
`OrganizationUnit` nodes that are not external (a node without an `external`
property counts as internal). It is an opaque UUID, generated once, never
changed, exposed to clients. It does not replace `uid`, which stays the
internal key.

## Scope
- In:
  - `public_id` on internal `Person` and internal `OrganizationUnit` nodes
    (all kinds of units);
  - assignment at creation, for every path that creates such a node, and when
    an external person becomes internal;
  - a command to assign `public_id` to existing internal nodes that lack one;
  - commands to export and re-import the `uid` → `public_id` pairs, so that
    public identifiers survive a rebuild of the graph (a new harvest into an
    empty graph; a Neo4j dump already keeps them);
  - uniqueness constraints in `Neo4jSetup`;
  - `public_id` in the `fields` of outbound person and structure events,
    `deleted` ones included.
- Out:
  - external persons and external organisation units. The institution is not
    their reference source, and clustering can merge or delete external
    persons at any time: no stable address can be promised for them. CRISalid
    open data does not publish them at an address of their own. Clients must
    not expose their `uid`, which can embed an Oscar key
    (`oscar-oscar:person:9412`) or a local identifier;
  - documents, authority organisations and responsibilities: their `uid` is
    already a random UUID, opaque, and clients use it as it is. Accepted
    consequence: it changes if the graph is harvested again from empty.
    Documents have reference identifiers of their own (DOI, HAL);
  - journals and concepts: their `uid` is derived from public identifiers or,
    for concepts without a URI, from a hash of their label. It exposes nothing
    internal and does not change when the graph is rebuilt;
  - document contributions: they have no `uid`, and are deleted and recreated
    when a document whose contributors were edited by a user is recomputed;
  - memberships and employments: they are edges, rewritten each time a person
    is saved;
  - projects: their `uid` embeds an internal identifier
    (`oscar:project:1042`), so they will need a `public_id` the day they are
    published. Not now;
  - following an agent whose local identifier changes: IKG then creates a
    second node, which gets a `public_id` of its own. The identifier is
    stable per node, and nothing more is attempted here;
  - the source layer (`SourceRecord`, `SourcePerson`, …), literals and
    identifier nodes;
  - aliases or redirections when two nodes are merged;
  - the Apollo GraphQL schema (`crisalid-apollo`): declared follow-up, needed
    before CRISalid open data can read and filter on `public_id`;
  - the message catalog in `crisalid-deployment`: declared follow-up.

## Rules
- `public_id` is a UUID version 4, as a lowercase string, produced by Cypher's
  `randomUUID()`.
- Any write that leaves a node internal fills `public_id` if it is missing.
  Once `assign` has been run, no internal agent exists without one.
- Python never generates it, and no inbound message or HTTP request can set
  it. HTTP responses give the value of the graph.
- It is immutable. Updating, resaving or recomputing a node leaves it
  untouched.
- It is never used to match or merge nodes inside IKG.
- Events always have a `public_id` key, `null` for external agents.

## Command line

```bash
python -m app.cli public-ids assign [--label Person] [--batch-size N] [--dry-run]
python -m app.cli public-ids check                 # exit 1 if any node lacks one
python -m app.cli public-ids export --output FILE  # label, uid, public_id
python -m app.cli public-ids import FILE [--replace] [--dry-run]
```

- `assign` and `check` only consider internal nodes. `assign` only fills
  missing values: it can be run again safely, and after any deployment as a
  safety net.
- `export` writes a CSV file readable by its owner only, and refuses to
  overwrite an existing one. The file links public identifiers to local ones:
  it is confidential and must never be committed. Keep the original after a
  rebuild: a later export lacks the people who have left, and the original can
  be imported again if they come back.
- `import` checks the whole file before writing anything (labels, UUIDs,
  duplicates), then writes all accepted values together or none.
- `import` sets the exported `public_id` on the node with the same label and
  `uid`. It reports the `uid`s it does not find (people who have left, units
  that no longer exist) without failing, and is safe to run again.
- Without `--replace`, `import` refuses to overwrite a different existing
  value and reports it. With or without it, `import` refuses and reports nodes
  that are now external. Any refusal gives exit status 1.
- `import --replace` overwrites. It is what a rebuild needs: after a harvest
  into an empty graph, every internal node has already received a new
  `public_id` at creation. It must run before the rebuilt graph is exposed to
  clients.
- Neither `assign` nor `import` sends events. Operators run
  `people dispatch-all updated` and `structures dispatch-all updated`
  themselves afterwards; both commands remind them. After `assign`, clients do
  not know the new identifiers; after a rebuild, they have temporary ones.

## Constraints
- Follow AGENTS.md: CLI → service → DAO, new constraints in `Neo4jSetup`,
  pylint must not regress.
- Uniqueness of `public_id` per label, in the tier that applies to every
  edition. No `NOT NULL` constraint, not even in the Enterprise tier:
  external nodes have none, and setup runs before every CLI command, so it
  would be attempted before `assign` could fill anything. Completeness is
  verified by `check`.
- Deploy order: constraints, `assign`, `check`, then `dispatch-all` for people
  and structures, before any client relies on `public_id`.
- All examples and fixtures are synthetic.

## Known gaps in IKG today
- No public identifier on any node.
- Only three live queries create these nodes: `create_person`,
  `update_person` (a `MERGE` that in practice never creates, since the DAO
  checks first that the node exists, so `ON CREATE SET` would have no effect)
  and `create_organization_unit`. The last one uses
  `apoc.create.node($labels, $properties)`: a search for
  `CREATE (:OrganizationUnit` misses it.
- `deleted` events are only sent by the CLI, and their payload is read from
  the graph: the node must still exist when the event is built.
- `people dispatch-all` and the other bulk commands on people skip persons
  without an `external` property. They must include them.

## Checked during design
- An external person can become internal: a user editing a contribution creates
  an external person `orcid-...`, then the directory sends a person with the
  same ORCID and no local identifier. `update_person` makes the node internal,
  and must give it a `public_id` then. An external unit cannot become
  internal: updates never write its `external` property.
- The `uid` of an external person is not always built on public identifiers
  (see Scope). That of an external unit normally is (`uai-`, `ror-`, `idref-`).

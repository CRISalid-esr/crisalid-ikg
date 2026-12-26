# Design

## Context

See proposal.md - Why. Relevant current state:

- `Neo4jSetup.run()` runs at server startup and, through `cli_startup`, before
  every CLI command.
- `AppSettings.publication_source_policies` reads its YAML file while the class
  body is evaluated, from the default path: overriding the path by an
  environment variable has no effect on the loaded content.
- `Person` and `OrganizationBase` objects are read, then saved again
  (`resave_person`, `add_identifier`, ...), and their DAOs rewrite the
  relationships they own.
- `InstitutionRegistryService` creates institutions with `external = true`.
  The structures feed creates `local-...` nodes with `external = false`. Both
  may share a UAI through the same `AgentIdentifier` node.
- `find_by_identifier` in both DAOs returns one record and does not tell when
  several nodes match.
- The `signal_*_updated` methods of the people and structure services always
  send `MessageMode.BATCH`.
- `merge_external_people` is the only query that deletes a `Person`, and it
  only handles external ones. No query deletes an `OrganizationUnit`.

## Goals / Non-Goals

**Goals:**
- Later sources (Airflow, CRISalid-labo) can call the same service.
- Saving a person or a structure cannot alter a responsibility, by
  construction.

**Non-Goals:**
- The matching rule for idempotent imports.
- Moving existing settings to lazy loading.

## Decisions

### Graph shape

```text
(:Person)-[:HAS_RESPONSIBILITY]->(:Involvement:Responsibility)
(:Responsibility)-[:HAS_TARGET]->(:OrganizationUnit)
(:Responsibility)-[:HAS_POSITION]->(:ResponsibilityPosition)
(:Responsibility)-[:HAS_LABEL]->(:Literal {type: "responsibility_label"})
(:ResponsibilityPosition)-[:HAS_LABEL]->(:Literal {type: "responsibility_position_label"})
```

Dates are stored as Neo4j `date`, timestamps as `datetime`.

Uniqueness constraints: `Responsibility.uid` and
`ResponsibilityPosition.code`. A composite constraint on
(`generic_code`, `local_code`) would ignore nodes without `local_code`, hence
the computed `code`. A local code may not contain `/`, its separator.

The new literal types are not embeddable.

### Responsibilities stay out of the Person and OrganizationUnit models

They are not fields of these models. A read-then-save therefore cannot lose or
rewrite them, and existing person and structure queries do not change. The
event factories ask `ResponsibilityService` for them.

Alternative: a `responsibilities` field on both models, as for memberships.
Rejected: every caller building a partial `Person` would have to be told that
an empty list does not mean "delete".

### Generic codes in code, everything else in configuration

A Python enum-like registry holds, for each generic code, its category and
applicable kinds. Kinds are expressed as `GenericOrganizationType` values
(`Unit` in the intent is `unit`), which every organisation node stores.

### Configuration loading

- Defaults ship in `app/settings/responsibilities.default.yaml`, already
  copied by the Dockerfile with `app/`.
- `responsibilities_config_file: Optional[str] = None` is a plain setting. A
  loader reads and validates the files with Pydantic when it is called, not
  when the settings class is defined, so that the environment variable works.
- Merge by (`generic_code`, `local_code`): an institution entry replaces the
  whole label set of the default entry.
- Any error (missing file, unknown generic code, duplicate entry, entry
  without label) raises with the file and entry named. Starting with partial
  positions would be worse: they feed access control.

### Loading positions into the graph

A new step of `Neo4jSetup.run()`, in its own write transaction after the
constraints (schema and data writes cannot share one), loads the configured
positions when the graph has no `ResponsibilityPosition`. Otherwise it does
nothing, and does not read the configuration.

`responsibilities positions refresh` creates missing positions and aligns the
`HAS_LABEL` edges of existing ones, in one transaction. It deletes neither
positions nor `Literal` nodes.

Alternative: align positions at every startup. Rejected: the setup also runs
before every CLI command, so a container with an older file would silently
undo newer labels.

Positions are validated against the graph when a responsibility is written: a
position dropped from the configuration keeps its node and stays usable until
removed by hand, as the intent decides.

### Eligibility of the two ends

`ResponsibilityService` checks, on creation only:

1. the person exists and is not external;
2. the organisation exists and is not external;
3. the position exists and applies to the organisation's `generic_type`;
4. `start_date <= end_date` when both are given.

An update cannot change the person or the organisation; it checks 3 and 4 on
the resulting state.

Resolving by identifier uses new queries returning every match. External
nodes are dropped first, so a UAI shared by a `local-...` and a `uai-...` node
gives the internal one. More than one remaining match is an error.

### Coverage is worked out by clients

IKG stores the direct target only. The rule clients apply is in the intent
(Coverage): any chain of `PART_OF` or `MEMBER_OF` links up to the target, then
the members of the covered organisations and the people employed at the
covered institutions. This change adds no query or field for it.

Alternative: store the covered organisations or people, or put them in the
events. Rejected: they would go stale with every structure or person update,
and each update would republish many events.

### Events

After a write, the service emits `person_updated` and `structure_updated` with
`MessageMode.INTERACTIVE`. `signal_person_updated` and
`signal_structure_updated` get an optional `mode`, `BATCH` by default. For a
deletion, both uids are read before the node is removed. No signal is added
for responsibilities themselves.

### Search and lookup

- One listing query with optional filters, all passed as parameters. An
  organisation label is checked against the known labels and compared with
  `labels(o)`, never interpolated.
- "Current" means at today's date, with inclusive bounds.
- `people find` uses the `person_fulltext_name` index; the input is escaped
  for Lucene. It only returns internal persons, since external co-authors are
  numerous and cannot hold a responsibility.
- `structures find` also returns external organisations, flagged as such, so
  that a user can see why one is refused. It scans `OrganizationUnit` labels,
  which are few enough not to need an index.

## Risks / Trade-offs

- [An invalid file goes unnoticed at startup once positions are loaded] → the
  refresh command, needed for any change to apply, fails with an error naming
  the file and entry.
- [Changes to the file, and generic codes added by a new IKG version, have no
  effect until the refresh command is run] → documented in `README.md`.
- [A refresh sends no event, so clients keep the old labels until the next
  event of the person or organisation] → accepted: labels grant no right.
- [Clients treat an expired responsibility as current, since no event marks
  its end] → stated in the event spec and in `AGENTS.md`.
- [The event is lost after a successful write, leaving a revoked right in a
  client] → the CLI reports the failure; `people dispatch-event updated UID`
  and its `structures` equivalent resend it.
- [A manual `DETACH DELETE` of a person or organisation leaves a
  responsibility with one end] → listings require both ends, so it is never
  returned. A future delete operation must remove responsibilities.
- [Coverage includes past members and employees, since IKG stores no dates on
  these links] → known gap, stated in the intent; organisation links do have
  dates.
- [A large institution's event carries many responsibilities] → accepted; the
  list only holds those directly on that organisation.

## Migration Plan

1. If the institution has its own file, mount it and set
   `RESPONSIBILITIES_CONFIG_FILE`.
2. Deploy IKG. Constraints and positions are created at startup; existing data
   is not modified. If the file is added or changed later, restart and run
   `responsibilities positions refresh`.
3. Extend the Apollo schema, then SoVisu+ (follow-ups). The SoVisu+ perimeter
   rule (`organizationScopes.ts`) goes up one level only and ignores
   employments and link dates: it must be extended to the coverage rule.

Rollback: deploy the previous version. The new nodes are ignored by it.

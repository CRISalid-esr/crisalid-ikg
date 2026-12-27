# Proposal

## Why

IKG knows who is a member of a structure and who is employed by an
institution, but not who runs them. Client applications need this to describe
functions (directors, team leaders, vice-presidents) and to control access to
sensitive data. See `docs/intents/responsibilities.md`.

## What Changes

- New involvement, **Responsibility**, linking an internal person to an
  internal organisation unit with a position, an optional period and optional
  labels. It can be created, updated, deleted and searched.
- Closed list of generic position codes, based on the BCN / SupAnn
  nomenclature plus two access-control codes, each with a category and the
  kinds of organisation it applies to.
- Configuration file per institution: local positions and position labels.
  Shipped defaults always apply underneath.
- Positions loaded at startup when the graph has none; later configuration
  changes applied by a `responsibilities positions refresh` command.
- New CLI group `responsibilities`, and lookup commands `people find` and
  `structures find`.
- Person and organisation events carry a `responsibilities` list. A change to
  a responsibility republishes an `updated` event for both ends.

### Out of scope

- **Apollo schema** (`crisalid-apollo`): follow-up. SoVisu+ uses events only
  as a trigger and reads the graph through Apollo, so it cannot use
  responsibilities until this is done.
- SoVisu+ storage, access rules and display, which come after Apollo.
- Imports from LDAP, CSV or CRISalid-labo. The model prepares for them with
  `source`.
- Rules on overlaps or cardinalities, dedicated responsibility events, audit
  trail.
- Deletion of persons or organisations, which IKG does not offer today.

## Capabilities

### New Capabilities

- `responsibility-management`: the responsibility itself: graph
  representation, who and what it may link, validation, lifecycle and search.
- `responsibility-positions`: generic codes, local positions, labels, and the
  configuration file that defines them.
- `responsibility-events`: responsibilities in outbound person and
  organisation events, and when those events are sent.
- `agent-lookup`: finding persons and organisation units from the command
  line, by name or identifier.

### Modified Capabilities

None.

## Impact

- New models, service, DAO and Cypher queries for responsibilities and
  positions; new constraints and an initial position loading step in `Neo4jSetup`.
- `app/commands/`: new `responsibilities` group; `find` in `people` and
  `structures`.
- `app/amqp/`: person and structure event message factories. The added field
  is backward compatible.
- `app/settings/`: new optional setting `RESPONSIBILITIES_CONFIG_FILE`.
- `crisalid-deployment`: mount of a configuration directory and the setting,
  only for institutions that need their own file.
- An invalid configuration file makes the first startup and the refresh
  command fail.

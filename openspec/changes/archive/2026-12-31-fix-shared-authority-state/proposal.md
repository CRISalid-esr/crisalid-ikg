# Proposal

## Why

An authority organisation state is created with a `MERGE` on its
`identifier_signature`, a hash of its identifiers. When a state has no
identifiers, the hash is always the same (the hash of the empty string), so
every organisation without identifiers whose name matches no existing state
reuses one single node and renames it. Unrelated organisations end up sharing
one state, and their affiliations show the wrong organisation.

The bug affects harvested affiliations, SoVisu+ contribution updates, and
would affect Oscar organisations (#436) as soon as projects are ingested.

Issue: CRISalid-esr/crisalid-ikg#437.

## What Changes

### Fix

- A state without identifiers gets a signature derived from its normalised
  name, kept distinct from identifier-based signatures. Two organisations
  without identifiers and with different normalised names get two states; two
  with the same normalised name share one.
- Creating a state with neither identifiers nor a normalised name is refused.

### Repair of existing graphs

- New CLI command `documents repair-shared-authority-state`, with
  `--dry-run`, that:
  1. finds the shared state (signature of the empty identifier set), or the
     state set aside by an earlier interrupted run;
  2. sets it aside so that nothing can match it again, by name or signature;
  3. fully recomputes every document with a contribution affiliated to it
     (which replays the latest contributions change from SoVisu+);
  4. removes the affiliation links still pointing to it;
  5. deletes it once nothing points to it, and otherwise reports what still
     does and keeps it.
- The command can be run again safely.

### Out of scope

- Projects. None have been ingested yet: the Oscar DAG has never run. The fix
  MUST be deployed before the DAG first runs, so that no project links to the
  shared state. The project part of the repair listed in the issue is dropped.
- The `ON MATCH SET` of state creation replaces `display_names` and
  `source_organization_uids` instead of merging them. This is unchanged here.

## Capabilities

### New Capabilities

- `authority-organization-resolution`: how authority organisation states are
  matched or created from source organisations, and in particular how states
  without identifiers are keyed.
- `authority-organization-repair`: maintenance command that repairs graphs
  where organisations without identifiers were merged into one state.

### Modified Capabilities

None.

## Impact

- `app/graph/neo4j/authority_organization_dao.py`: signature computation for
  create and update; guard against states with neither identifiers nor name.
- `app/graph/neo4j/queries/`: new queries for the repair (find, set aside,
  list affected documents, unlink, count incoming relations, delete).
- `app/commands/documents.py`: new command.
- Running the repair recomputes every affected document: Unpaywall calls,
  Crisalid-taxi calls (subject to their hash skip) and one `document_updated`
  event per document. The command works in batches.
- Deployment order: fix before the first run of the Oscar projects DAG.

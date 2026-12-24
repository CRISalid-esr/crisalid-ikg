# Design

## Context

See proposal.md - Why. Relevant current state:

- `AuthorityOrganizationDAO.compute_identifier_signature(identifiers)` hashes
  the sorted `type:value` pairs. Both `create_authority_organization_state`
  (the `MERGE` key) and `update_authority_organization_properties` store it,
  and `identifier_signature` carries a uniqueness constraint.
- `AuthorityOrganizationService.get_or_create_authority_organization` looks up
  a state without identifiers by `normalized_name` first. It only creates one
  when no state has that name, or when it cannot choose among homonyms that
  all have identifiers. When it creates one, the `MERGE` hits the node of the
  empty signature and `ON MATCH SET` renames it.
- The shared state has no root: a single state whose cluster has no
  root-only sources gets none. It is pointed to by `HAS_AFFILIATION_STATEMENT`
  edges from document contributions, and owns `HAS_NAME` edges to literals.
- `DocumentService.update_from_source_records` recomputes the contributions
  (and their affiliations) from the source records, then replays the node's
  changes, including the latest contributions change from SoVisu+.
  `update_contribution_affiliation_statements` deletes all of a
  contribution's affiliation edges before writing the new ones.

## Goals / Non-Goals

**Goals:**
- A key for states without identifiers that cannot collide with
  identifier-based keys, nor with each other across names.
- A repair that is safe to interrupt and run again.

**Non-Goals:**
- Changing how names are normalised, or how homonyms are chosen.
- Merging `display_names` / `source_organization_uids` on `ON MATCH`.
- Renaming the `identifier_signature` property (it now also holds name-based
  keys, but renaming it means migrating the constraint and every node).

## Decisions

### Signature computed from the whole state

Replace `compute_identifier_signature(identifiers)` by
`compute_signature(state)`, used by both create and update:

- identifiers present: unchanged hash of the sorted `type:value` pairs, so
  existing states keep their signature and no migration is needed;
- no identifiers: hash of `"#name:" + normalized_name`.

An identifier-based raw string is `type:value[|type:value...]`, where `type`
contains only lowercase letters, so it can never start with `#`: the two
domains cannot collide even before hashing.

Alternative considered: a separate `name_signature` property with its own
constraint and a `MERGE` choosing the key. Rejected: two keys on one label
make the `MERGE` conditional and leave the empty-signature trap in place for
any code path that forgets it.

### Guard in the DAO

`create_authority_organization_state` raises `ValueError` when the state has
no identifiers and an empty or missing `normalized_name`. The service already
skips such states (`elif state.normalized_name`); the guard makes the DAO
safe for other callers and turns a silent merge into a visible error.

### Repair as a document command

`documents repair-shared-authority-state [--dry-run] [--batch-size N]`, in
`app/commands/documents.py`, because the work is recomputing documents. Steps:

1. **Find.** Match the `AuthorityOrganizationState` whose
   `identifier_signature` is the hash of the empty string, or whose
   `identifier_signature` starts with `obsolete:` (set aside by an earlier
   run). More than one match: report and stop.
2. **Set aside.** `SET normalized_name = null, identifier_signature =
   'obsolete:' + uid`. With no `normalized_name`, the lookup by name cannot
   return it. With a new signature, no `MERGE` can hit it. The signature stays
   unique thanks to the uid. Its `HAS_NAME` edges are kept until deletion, so
   the state stays readable while the repair runs.
3. **Recompute.** List the uids of the documents with a contribution
   affiliated to the state, then call `update_from_source_records` on each,
   in batches, with a per-document `try/except` that logs and counts the
   failure, as `recompute_metadata_all` does.
4. **Unlink.** Only if every recompute succeeded: delete the
   `HAS_AFFILIATION_STATEMENT` edges still pointing to the state (documents
   without source records, contributions the recompute did not rewrite). If
   any recompute failed, stop here and report the failed documents: their
   links to the state are what lets the next run find them again.
5. **Delete.** Count, by type and in both directions, the relations of the
   state other than the ones it owns (outgoing `HAS_NAME`, `HAS_IDENTIFIER`,
   `HAS_ADDRESS`, `HAS_POS`). Both directions matter: project edges
   (`PROVIDES`, `IS_ADDRESSEE_OF`, `HAS_CONTRIBUTION`, `IS_REQUESTER_IN`) go
   *out* of the agent. Zero: `DETACH DELETE` the state (the literals and
   identifier nodes are shared and stay). Otherwise: report the types and
   counts, keep the state.

`--dry-run` runs step 1 and reports what steps 3 to 5 would do, without
writing anything.

Cypher goes in new files under `app/graph/neo4j/queries/`, behind new
methods on `AuthorityOrganizationDAO`. The command does not query Neo4j
directly.

Alternative considered: recomputing contributions only (no metadata merge,
no Unpaywall), then replaying the latest contributions change. Rejected:
it needs a second recompute path to maintain. The full recompute is
acceptable in production.

### Projects left out

No project is in the graph yet. Once the fix is deployed, a project
organisation without identifiers gets a name-keyed state and can never reach
the shared one. Step 5's relation check (both directions) is the safety net if that assumption
is ever wrong: the state is kept, not deleted.

## Risks / Trade-offs

- [The fix is deployed after the Oscar DAG first runs] → Projects link to the
  shared state and the repair keeps it. Stated as a deployment condition in
  the proposal and the PR. Step 5 then reports `PROVIDES` /
  `IS_ADDRESSEE_OF` / `HAS_CONTRIBUTION` / `IS_REQUESTER_IN` edges.
- [A recompute produces an organisation named like the shared state's last
  name while the state is still matchable] → Step 2 runs, and is committed,
  before any recompute.
- [Running the old code concurrently, e.g. a worker not yet redeployed] → It
  would create a new empty-signature state; a second run of the repair then
  finds and repairs it. Run the repair after every worker runs the fix.
- [Thousands of recomputes: Unpaywall calls, Crisalid-taxi calls,
  `document_updated` events] → Batches, progress output, and resumability
  (the set-aside state is found again by its `obsolete:` signature).
- [A document recompute fails] → Logged and reported; steps 4 and 5 are
  skipped so its links to the shared state remain, and the next run
  recomputes it again. Until then, its contributions keep the wrong
  affiliation. Unlinking them instead would drop them from the repair for
  good, since the repair only finds documents through those links.
- [Concurrent recomputes deadlock on shared co-authors' source people
  clusters] → `--batch-size` defaults to 10 like the other batch commands,
  but the repair is run with `--batch-size 1` (README).

## Migration Plan

1. Deploy the fix to all workers.
2. Run `documents repair-shared-authority-state --dry-run`, check the counts.
3. Run `documents repair-shared-authority-state`.
4. Run the dry run again: it reports nothing to repair.
5. Only then let the Oscar projects DAG run.

Rollback: reverting the fix brings the bug back for new states but does not
undo the repair. The states created by the repair stay valid under the old
code, which only reads them by name.

    # Tasks

## 1. Name-keyed signature for states without identifiers

- [x] 1.1 Replace `AuthorityOrganizationDAO.compute_identifier_signature(identifiers)` by `compute_signature(state)` (identifier hash unchanged; `"#name:" + normalized_name` hash without identifiers) and use it in both create and update; verify with unit tests in `tests/test_services/test_authority_organization_identifier_signature.py` that identifier signatures are unchanged, that two names give two signatures, and that two names with the same normalised form give one
- [x] 1.2 Make `create_authority_organization_state` raise `ValueError` for a state with no identifiers and an empty or missing `normalized_name`; verify with a DAO test that the call fails and no state node is created
- [x] 1.3 Add service tests in `tests/test_services/test_authority_organization_service.py` for the spec scenarios "Different names give different states" (including that the first state keeps its name) and "Same normalised name gives one state"; verify they fail on the old code and pass with 1.1
- [x] 1.4 Add a test resolving two same-name organisations without identifiers concurrently (`asyncio.gather`); verify exactly one state exists
- [x] 1.5 Run the existing authority organisation, contribution and project resolution tests (`APP_ENV=TEST pytest tests/test_services -k "authority or contribution or project"`) and verify they pass

## 2. Repair DAO methods

- [x] 2.1 Add Cypher files and `AuthorityOrganizationDAO` methods to find the shared state (empty-signature hash or `obsolete:` prefix, with its affected document uids and incoming relation counts by type), set it aside, delete its leftover `HAS_AFFILIATION_STATEMENT` edges, and delete it when nothing points to it; verify each with a DAO test on a synthetic graph
- [x] 2.2 Verify with a DAO test that after setting aside, lookup by its former normalised name returns nothing and creating a state with that name gives a new node

## 3. Repair CLI command

- [x] 3.1 Add `documents repair-shared-authority-state` with `--dry-run` and `--batch-size` in `app/commands/documents.py`, chaining find, set aside, recompute (`update_from_source_records`, per-document error handling), unlink, delete-or-report; verify `cli documents repair-shared-authority-state --help` lists both options
- [x] 3.2 Test "No shared state" and "Dry run on a damaged graph": verify the report and that the graph is unchanged
- [x] 3.3 Test "Each affiliation gets its own state" and "Organisation named like the shared state" with synthetic source records whose source organisations have no identifiers, built through the old shared-state shape; verify each contribution points to the state matching its source organisation's name and the shared state is gone
- [x] 3.4 Test "Affiliation set from SoVisu+": a document with a latest contributions change; verify affiliations after repair are those of the change
- [x] 3.5 Test "Unexpected relation" (shared state also `PROVIDES` a funding) and "Run interrupted after setting the state aside"; verify the state is kept with the relation reported, and that a resumed run completes
- [x] 3.6 Document the command and its deployment condition (before the first Oscar projects DAG run) in the CLI section of `AGENTS.md`; verify the documented invocation matches `--help`

## 4. Integration checks

- [x] 4.1 Run `APP_ENV=TEST pytest` and verify the full suite passes
- [x] 4.2 Run `pylint --rcfile=.pylintrc app/` and verify no E-level issue and no score regression
- [x] 4.3 Run `openspec validate fix-shared-authority-state --strict` and verify it passes

## 5. Keep failed documents for the next run

- [x] 5.1 In `SharedAuthorityStateRepairService.repair`, skip the unlink and delete steps when any recompute failed, and report the remaining relations; verify with the "One document fails" test (recompute patched to fail for one document)
- [x] 5.2 Make the CLI report say that the repair is incomplete and must be run again when documents failed; verify the message in the test of 5.1 through the report fields
- [x] 5.3 Test "Next run retries the failed document": after the failed run, a second run recomputes only that document and deletes the state
- [x] 5.4 Run `APP_ENV=TEST pytest tests/test_services/test_shared_authority_state_repair.py tests/test_graph/test_shared_authority_state_dao.py`, pylint and `openspec validate fix-shared-authority-state --strict`, and verify they pass

## Workflow follow-up

- On the PR, state that the fix must be deployed before the Oscar projects DAG first runs, and that the issue's project repair step is dropped.
- After deployment: dry run, repair, dry run again (design.md - Migration Plan).
- Archive the change after review.

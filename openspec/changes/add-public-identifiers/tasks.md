# Tasks

## 1. Assignment in the graph

- [ ] 1.1 Add the `public_id` uniqueness constraints for `Person` and `OrganizationUnit` to `Neo4jSetup`, for every edition; verify with tests on both editions, a refused duplicate, and two nodes without the property
- [ ] 1.2 Add the optional `public_id` field to `Person` and `OrganizationBase` and fill it when `PersonDAO` and `OrganizationUnitDAO` read a node; verify with DAO read tests
- [ ] 1.3 Assign `public_id` in `create_person` (identifiers created in a `FOREACH`, value returned) and set it on the object; verify with tests for internal, external and identifier-less persons, and that identifier flags are stored as before
- [ ] 1.4 Assign a missing `public_id` in `update_person` and set it on the object; verify with tests for an unchanged value, an external person becoming internal, and the return from external to internal
- [ ] 1.5 Do the same in `create_organization_unit` and in the unit update transaction; verify with tests for several kinds of units, an external institution, an unchanged value and a filled missing one
- [ ] 1.6 Verify with processor and route tests that a `public_id` received in a person or structure message, or in an HTTP request, is ignored and not echoed
- [ ] 1.7 Include persons without `external` property in `get_all_person_uids` when internal ones are asked for; verify with a DAO test

## 2. Events

- [ ] 2.1 Add `public_id` to the person and structure payloads, `null` for external agents; verify with payload tests for `updated` and `deleted` events, internal and external, and update existing payload tests

## 3. Commands

- [ ] 3.1 Add the `PublicIdentifier` model, `PublicIdentifierDAO`, its factory mapping and `PublicIdentifierService`, with `assign` by batches and the count of missing identifiers; verify with tests for the `assign` and `check` scenarios, including several batches
- [ ] 3.2 Add the export to the service: sorted CSV, exclusive creation, mode `0600`; verify with tests for content, permissions and an existing file
- [ ] 3.3 Add file validation and the single-transaction import to the service and DAO; verify with tests for every import scenario of the spec, including exchanged values and rollback
- [ ] 3.4 Add the `public-ids` group (`assign`, `check`, `export`, `import`) in `app/commands/public_ids.py` and register it in `app/cli.py`; verify with Typer runner tests for options, reports, exit statuses and the reminder to dispatch events

## 4. Documentation

- [ ] 4.1 Document `public_id` in the graph model, event and CLI sections of `AGENTS.md`, with the rule that any new query writing an internal agent must fill it; verify each documented invocation against `--help`
- [ ] 4.2 Document in `README.md` the first deployment, the rebuild procedure and the confidentiality of the export file; verify the commands against the test instance

## 5. Integration checks

- [ ] 5.1 Verify with a test the full rebuild: export, empty graph, same agents created again, `import --replace`, identical identifiers
- [ ] 5.2 Run `APP_ENV=TEST pytest` and verify the full suite passes
- [ ] 5.3 Run `pylint --rcfile=.pylintrc app/` and verify no E-level issue and no score regression
- [ ] 5.4 Run `openspec validate add-public-identifiers --strict` and verify it passes

## Workflow follow-up

- Add `public_id` to `Person` and `OrganizationUnit` in the `crisalid-apollo` schema.
- Add `public_id` to the message catalog of `crisalid-deployment`.
- Archive the change after review.

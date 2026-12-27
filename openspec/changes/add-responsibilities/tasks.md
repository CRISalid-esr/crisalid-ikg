# Tasks

## 1. Positions and configuration

- [x] 1.1 Add the generic code registry (code, category, applicable `GenericOrganizationType` values) and the `ResponsibilityPosition` model with its computed code; verify with unit tests covering every row of the intent's table, including `DoctoralSchool` for `D30`, `J60` and `R40`
- [x] 1.2 Add `app/settings/responsibilities.default.yaml` with `fr` and `en` labels; verify with a test that it covers exactly the registry
- [x] 1.3 Add the `responsibilities_config_file` setting and the loader (validation, merge over the defaults); verify with unit tests for each configuration scenario of `responsibility-positions`, including one setting the environment variable
- [x] 1.4 Add the position uniqueness constraint, the loading and refresh queries, and the `Neo4jSetup` step, in its own transaction, which loads positions only when the graph has none; verify with DAO tests in `tests/test_graph/` for the initial loading, refresh and "Local position dropped from the file" scenarios of `responsibility-positions`, and that an invalid file leaves the graph unchanged
- [x] 1.5 Add a fixture that loads positions after `reset_graph`, which empties the graph before each test; verify a test using it finds `D30`
- [x] 1.6 Document the setting, the file format and when to run the refresh command, with a synthetic example, in `README.md`; verify the example loads through the loader of 1.3

## 2. Responsibility model, DAO and service

- [x] 2.1 Add the `Responsibility` Pydantic model and its date check; verify with unit tests
- [x] 2.2 Add the `Responsibility.uid` constraint, the create, update, delete, get and search queries, `ResponsibilityDAO` and its `Neo4jDAOFactory` entry; verify with DAO tests on the node, label, update, deletion, search and period scenarios of `responsibility-management`
- [x] 2.3 Add queries and DAO methods returning every person or organisation matching an identifier; verify with a test where an internal and an external node share one
- [x] 2.4 Add `ResponsibilityService` with eligibility checks, reference resolution, create, update, delete, get and search; verify with service tests for each refusal scenario, and that nothing is written on refusal
- [x] 2.5 Verify with tests that updating and resaving a person and a structure leaves their responsibilities unchanged
- [x] 2.6 Document the subgraph, its constraints and the rule on deleting either end in the graph model section of `AGENTS.md`; verify names against the queries of 2.2

## 3. Events

- [x] 3.1 Add `responsibilities` to the person and structure event payloads through `ResponsibilityService`; verify with factory tests for the payload scenarios of `responsibility-events`, and update existing payload tests
- [x] 3.2 Add an optional `mode` to `signal_person_updated` and `signal_structure_updated`, and call them in `INTERACTIVE` after each create, update and delete; verify with service tests on signals, uids and mode, including none on refusal
- [x] 3.3 Document in `AGENTS.md` the payload field, the interactive mode and that clients must evaluate dates; verify against the payload tests

## 4. Command line

- [x] 4.1 Add the `responsibilities` group (`create`, `update`, `delete`, `show`, `list`, `positions list`, `positions refresh`) in `app/commands/responsibilities.py` and register it in `app/cli.py`; verify with Typer runner tests for the command line scenarios, the output of `positions refresh`, `--clear-start`, `--clear-end`, `--remove-label`, and exclusive options
- [x] 4.2 Add `people find` with Lucene escaping; verify with tests for its `agent-lookup` scenarios
- [x] 4.3 Add `structures find`; verify with tests for its `agent-lookup` scenarios
- [x] 4.4 Document the commands in the CLI section of `AGENTS.md`; verify each documented invocation against `--help`

## 5. Integration checks

- [x] 5.1 Run `APP_ENV=TEST pytest` and verify the full suite passes
- [x] 5.2 Run `pylint --rcfile=.pylintrc app/` and verify no E-level issue and no score regression
- [x] 5.3 Run `openspec validate add-responsibilities --strict` and verify it passes

## Workflow follow-up

- Extend the `crisalid-apollo` schema with `Responsibility` and `ResponsibilityPosition`, then SoVisu+ storage and access rules.
- Add the configuration directory mount and `RESPONSIBILITIES_CONFIG_FILE` to `crisalid-deployment`.
- Archive the change after review.

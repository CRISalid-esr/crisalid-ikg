# Tasks

Tests need the test Neo4j instance (see AGENTS.md). Run them with
`APP_ENV=TEST pytest <path>`. All fixtures are synthetic.

## 1. Message models and fixtures

- [x] 1.1 Copy the five example messages of the CDB contract (`contracts/projects_event/examples/*.json`) into `tests/data/projects/`, and add a pytest fixture loading each by name; verify the fixtures load in a trivial test
- [x] 1.2 Add the message models in `app/models/projects/` (identifier, literal, subject, embedded person and organisation discriminated on `entity`, contribution, funding, application, recursive project node, event envelope), forbidding unknown fields and with the enums of the schema; verify with `tests/test_models/test_project_models.py` that all five examples validate
- [x] 1.3 Add a validator rejecting any project, part, contribution, funding or application without exactly one `oscar` identifier, and expose that value as the entity's uid; verify with tests for a missing `oscar` identifier and for an unknown field
- [x] 1.4 Add `oscar` to `HarvestingSource`, `oscar` to `PersonIdentifierType`, and `oscar`, `vat`, `duns` to `OrganizationIdentifierType`; verify with tests that `from_str` returns them and that a `SourceOrganization` and a `SourcePerson` of source `oscar` build their uid

## 2. Graph schema

- [x] 2.1 Add uniqueness constraints on `uid` for `Project`, `Funding`, `FundingApplication` and `ProjectContribution`, and on `(type, value)` for `ProjectIdentifier` and `FundingIdentifier`, to `Neo4jSetup` and call them from `_create_constraints`; verify with a test in `tests/test_graph/` that the constraints exist after setup
- [x] 2.2 Add `project_name` and `project_description` to `Neo4jSetup._EMBEDDABLE_TYPES`; verify with the existing embeddable setup tests extended to these two types
- [x] 2.3 Document the project subgraph (nodes, relationships, ownership boundary, embeddable types) in the "Graph model" and "Embedding pipeline" sections of `AGENTS.md`; verify the section lists every relationship of design D5

## 3. Project DAO and queries

- [x] 3.1 Create `ProjectDAO` in `app/graph/neo4j/project_dao.py` and register it in `Neo4jDAOFactory`; verify the factory returns it for the project model
- [x] 3.2 Add the queries and DAO method writing a project and its parts: nodes merged by uid with labels `Project`, `WorkPackage`, `Task`, properties, `IS_PART_OF`, names, descriptions with the edge `type`, identifier nodes; verify with a DAO test on `updated_work_packages` (labels, nesting, absent optional fields, one text literal shared by two description kinds)
- [x] 3.3 Add the queries writing contributions (`Contribution:ProjectContribution`, `HAS_TARGET`, `HAS_CONTRIBUTION` from a given agent uid of any agent label, `ASSOCIATED_TO`); verify with a DAO test covering a person and an organisation agent, a contribution on a work package, and a contribution with and without a funding reference
- [x] 3.4 Add the queries writing fundings and applications (`FUNDED_BY`, numeric monetary amount and currency, funding identifiers, no funding name, `PROVIDES` with `position`, `REQUESTS`, `IS_REQUESTER_IN` and `IS_ADDRESSEE_OF` with `position`); verify with a DAO test on `created_tides`
- [x] 3.5 Make the write a single transaction that rebuilds the relationships of owned nodes and deletes owned nodes absent from the input, keeping the nodes still present; verify with a DAO test that removes one funding and one contribution, checks that the remaining nodes keep their element id, and checks that shared agents and literals are still there
- [x] 3.6 Add the query and DAO method deleting a project's owned subgraph, and a method reading and writing `message_hash`; verify with a DAO test that deletion leaves agents, literals and another project's nodes untouched, and that deleting a missing project is a no-op

## 4. Agent resolution

- [x] 4.1 Move the election of an authority state or root for a source organisation from `SourceContributorMappingService` to `AuthorityOrganizationService`, and make the former call it; verify the existing affiliation statement tests still pass
- [x] 4.2 Create `ProjectAgentResolver` in `app/services/projects/` with the organisation rule for a `local` identifier (directory structure, else error log and skip, other identifiers unused); verify with tests for a known and an unknown `local`, asserting no source or authority organisation is created
- [x] 4.3 Add the organisation rule without `local` (source organisation of source `oscar`, cluster, authority organisation, election); verify with tests for a funder with only an `oscar` key, an organisation sharing a `siret` with an existing source organisation (same state, names of both sources kept), a shared `vat`, and the same organisation resolved twice
- [x] 4.4 Add the person rule for `local` and `eppn` (internal persons only, `local` first, warning when the two disagree, else error log and skip); verify with tests for a login match, an eppn-only match, a disagreement, and an unknown person with no source or external person created
- [x] 4.5 Add the person rule without `local` and `eppn` (source person of source `oscar`, match on other identifiers with internal persons first, else the person already recorded, else a new external person; no name matching); verify with tests for a new external researcher, the same researcher resolved twice, an `orcid` shared with an existing external person, and a homonym of an internal person
- [x] 4.6 Cache resolutions per message, keyed by the agent's `oscar` key, and return a skipped marker distinct from an agent uid; verify with a test that an agent embedded as contributor and requester is resolved once

## 5. Project service and signals

- [x] 5.1 Add `project_created`, `project_updated`, `project_unchanged` and `project_deleted` to `app/signals.py`; verify they can be imported and sent in a test
- [x] 5.2 Create `ProjectService` in `app/services/projects/project_service.py` with the upsert flow of design D1 (resolve agents, write, signal created or updated from the graph outcome, send `literal_updated`); verify with one service test per upsert example asserting the subgraph and the signal, including `updated` for a missing project and `created` for an existing one
- [x] 5.3 Apply the skip rule in the service: no contribution for a skipped contributor, no edge for a skipped provider, addressee or requester, the rest written; verify with tests for a skipped contributor and a skipped requester
- [x] 5.4 Add the message hash (SHA-256 of `data` with sorted keys): skip an identical message with a `project_unchanged` signal, and clear the hash when an agent was skipped; verify with tests that the same message twice writes nothing the second time, whatever its event type, and that a project with a skipped agent links it once the agent exists
- [x] 5.5 Add deletion to the service with the `project_deleted` signal; verify with a test on `deleted_project` applied to an existing project and applied twice
- [x] 5.6 Verify contribution re-pointing with a service test: an external person's contribution moves to the directory person when the contributor gains a login, and the external person keeps no project contribution
- [x] 5.7 Add regression tests for `merge_external_people` and `unlink_source_people_from_person` with a person holding a document contribution and a project contribution; verify both contributions end on the surviving person, or are removed with it, as design "Risks" describes

## 6. AMQP consumer

- [x] 6.1 Add settings `amqp_projects_topic`, `amqp_projects_queue_name` and `amqp_directory_project_event_routing_key` with the defaults of design D2; verify they are readable from the test settings
- [x] 6.2 Create `AMQPProjectMessageProcessor` (decode, check the `projects_event` envelope, validate, dispatch `created` / `updated` / `unchanged` to the upsert and `deleted` to the deletion) and register it in `AMQPMessageProcessorFactory`; verify with processor tests in `tests/test_amqp/` for each event type and for an invalid message that raises and leaves the graph unchanged
- [x] 6.3 Bind the projects queue to the `directory` exchange with a dead-letter queue in `AMQPInterface`, add its routing key, and attach one worker (`parallelism=False`); verify with the existing AMQP interface tests extended to the projects topic
- [x] 6.4 Document the projects topic in the "Message-driven design" table and the signal list of `AGENTS.md`; verify the table has a Projects row naming the processor

## 7. Integration checks

- [x] 7.1 Run an end-to-end test publishing `created_tides`, then `updated_aborted_project`-style changes, then a deletion through the processor, with structures and people loaded first; verify the final graph holds no node of the project and all shared agents
- [x] 7.2 Run `APP_ENV=TEST pytest` and verify the whole suite passes
- [x] 7.3 Run `pylint --rcfile=.pylintrc app/` and verify there is no E-level issue and the score has not regressed
- [x] 7.4 Run `openspec validate oscar-projects-consumer --strict` and verify the change is valid

## 8. Review fixes

- [x] 8.1 Add source organisation DAO tests: two source organisations share a `siret`; changing it on one succeeds, that one holds only the new `siret` and the other keeps the old one; same setup with the identifier removed without a replacement; verify both fail before the fix with a Neo4j constraint error
- [x] 8.2 Add a project service test: a project message changes the `siret` of an Oscar organisation that shares the old one with a harvested organisation; verify `upsert_project` succeeds and fails before the fix
- [x] 8.3 In `update_source_organization.cypher`, delete only the `HAS_IDENTIFIER` relationship of dropped identifiers; verify the tests of 8.1 and 8.2 pass
- [x] 8.4 Run `APP_ENV=TEST pytest`, `pylint --rcfile=.pylintrc app/` and `openspec validate oscar-projects-consumer --strict`; verify the suite passes, the score has not regressed and the change is valid
- [x] 8.5 Add AMQP interface tests: with the inner queue at the threshold, `listen` receives a message on the projects topic, then on the structures topic; verify one worker remains and the message is queued, and that both tests fail before the fix because a second worker is attached
- [x] 8.6 Add an AMQP interface test on the people topic; verify a worker is still added at the threshold
- [x] 8.7 Remember the topics attached with `parallelism=False` in `AMQPInterface` and never attach an extra worker to them in `listen`; verify the tests of 8.5 and 8.6 pass
- [x] 8.8 Run `APP_ENV=TEST pytest`, `pylint --rcfile=.pylintrc app/` and `openspec validate oscar-projects-consumer --strict`; verify the suite passes, the score has not regressed and the change is valid

## 9. Project links on re-link and merge

Supersedes the "removed with it" behaviour checked by task 5.7.

- [x] 9.1 Add re-link tests: an external person recorded by a HAL and an Oscar source person — linking the Oscar one keeps the person and its document contribution and moves its project links; linking the HAL one leaves its project links; verify they fail before the fix
- [x] 9.2 Add a test with an external person recorded only by Oscar contributing to projects A and B: re-linking while processing A keeps B's contribution on the new person, and B sent again returns UNCHANGED with the contribution still there; verify it fails before the fix
- [x] 9.3 Add re-link tests: `IS_REQUESTER_IN` moves with its `position` and without duplicate when the new person already has it; several source people of the same old person linked in one call; a missing new person deletes nothing; verify those covering the bugs fail before the fix
- [x] 9.4 Add a `merge_people` test: `IS_REQUESTER_IN` moves with its `position`, without duplicates; verify it fails before the fix
- [x] 9.5 Rename and update `test_unlink_last_source_person_removes_contributions`: the project contribution moves to the new person and the document contribution is still removed
- [x] 9.6 Rewrite `unlink_source_people_from_person.cypher` with the rules of design D8, in the `link_to_person` transaction; verify the tests of 9.1, 9.2, 9.3 and 9.5 pass
- [x] 9.7 Move `IS_REQUESTER_IN` in `merge_external_people.cypher`; verify the test of 9.4 passes
- [x] 9.8 Run `tests/test_services/test_contribution_person_consistency.py`, `APP_ENV=TEST pytest`, `pylint --rcfile=.pylintrc app/` and `openspec validate oscar-projects-consumer --strict`; verify all pass and the score has not regressed

## 10. Funding moved to another project

- [x] 10.1 Add DAO tests: A written with a funding, B with the same funding, then A without it — the funding, its application and their providers, addressees and requesters remain, linked to B only; same start with A deleted; verify both fail before the fix because the funding is deleted
- [x] 10.2 Add a service test: after the first test's sequence, B's message sent again returns UNCHANGED and the funding is still there; verify it fails before the fix
- [x] 10.3 Add DAO tests: A without the funding then B with it — the funding is linked to B only; a funding moving between two parts of one project is linked to the new part only; writing B leaves A's other fundings untouched
- [x] 10.4 In `delete_project_owned_relationships.cypher`, also delete the incoming `FUNDED_BY` edges of the given fundings; verify the tests of 10.1, 10.2 and 10.3 pass
- [x] 10.5 Run `APP_ENV=TEST pytest`, `pylint --rcfile=.pylintrc app/` and `openspec validate oscar-projects-consumer --strict`; verify all pass and the score has not regressed

## Workflow follow-up

- Done: queue and dead-letter queue declared in crisalid-deployment, branch `ikg-projects-queue` (`docker/crisalid-bus/definitions.sample.json`, message catalog, projects documentation page).
- Done: `docs/intents/oscar-projects-consumer.md` notes where the proposal departs from it (`internal_description` is not filtered by IKG).
- Archive the change once reviewed and merged.

# Tasks

The tests need the test Neo4j instance on port 7688, started by the user.
All fixtures are synthetic.

## 1. Read and store people completely

- [ ] 1.1 Add a failing DAO test that reads through `get` a person with two names, two memberships and two employments, and confirm that it reproduces the incomplete read; if it does not, stop and review design.md
- [ ] 1.2 Rewrite `get_person_by_uid.cypher` to return one complete row for each person; verify that the test of 1.1 passes, and that people without names, identifiers, memberships or employments, and a missing person, are read as before
- [ ] 1.3 Verify with tests that event payloads hold both memberships and both employments, and that a read followed by a save, and the confirmation of an identifier, keep two names
- [ ] 1.4 Rewrite `create_person_names.cypher` with `FOREACH`; verify with update tests for a name with only first names, a name with only last names, and no `PersonName` left without person

## 2. Detect changes in the DAO

- [ ] 2.1 Correct `identifiers_are_identical` together with its caller; verify with unit tests for identical, reordered and different identifiers, and with service tests that a harvest is requested for a new identifier and not for the same ones
- [ ] 2.2 Limit the comparisons that decide the rewriting of edges to the structure uid, and to the institution uid and position code; verify with a test on two employments in one institution, one of them without position, and a test that dates and position titles cause no rewrite
- [ ] 2.3 Add the query that locks a person and run it before the first read of `_update_person_transaction`; verify with a test of two overlapping saves of the same person, and that a missing person still raises `NotFoundError`
- [ ] 2.4 Add the normalised comparison of the person read before and after the writes, and replace `UpdateStatus` with `person_changed` and `identifiers_changed`; verify with DAO tests for each compared field and for lists in another order

## 3. Choose the signals in the service

- [ ] 3.1 Separate the event and harvesting decisions in `update_person`; verify through the service, with the signals sent and their mode, every scenario of the requirements on the action, repeated saves, order and harvesting
- [ ] 3.2 Make `create_or_update_person` use `signal_person_updated` with `person_changed`; verify through the people message processor that a message of type `unchanged` sends one event with the right action, and never a harvest
- [ ] 3.3 Remove `person_identifiers_updated` from `app/signals.py`, `app/crisalid_ikg.py` and the signal list of `AGENTS.md`; verify that no reference remains in `app/`, `tests/` and `AGENTS.md`
- [ ] 3.4 Document in `AGENTS.md` what `updated` and `unchanged` mean for people, and that harvesting is decided separately; verify the text against the spec

## 4. Integration checks

- [ ] 4.1 Run `APP_ENV=TEST pytest` and verify the full suite passes
- [ ] 4.2 Run `pylint --rcfile=.pylintrc app/` and verify no E-level issue and no score regression
- [ ] 4.3 Run `openspec validate person-change-events --strict` and verify it passes

## Workflow follow-up

- State what `updated` and `unchanged` mean for people in the message catalog of `crisalid-deployment`.
- Archive the change after review.

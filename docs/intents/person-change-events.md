# Intent: Person change events

## Why
Clients of the `graph` exchange rely on the action of an event to know whether
they have something to do. For people, that action is wrong: IKG sends
`updated` only when the identifiers of a person change. A person who joins
another laboratory, changes employer or changes name is saved correctly, but
signalled as `unchanged`.

CRISalid open data ignores `unchanged` events, as their name invites to. It is
about to publish people with their memberships and employments: with the
current events, these would stay outdated until its next full pass.

## What
A person event says `updated` when the person has changed in the graph, and
`unchanged` when it has not. The harvesting of publications, which the same
code triggers today, keeps depending on identifiers only.

## Scope
- In:
  - the choice between `updated` and `unchanged` each time an existing person
    is saved: `PeopleService.update_person` and `create_or_update_person`,
    hence inbound directory messages, the HTTP route, and the `resave`
    commands;
  - what counts as a change: display name and its variants, names,
    identifiers, memberships, employments, `external` and `public_id`;
  - two fixes without which the comparison cannot be trusted: reading a person
    completely, and keeping partial names on update (see Known gaps).
- Out:
  - dates on memberships and employments. IKG receives them but does not store
    them (see Known gaps). This is a subject of its own, also needed before
    CRISalid open data can publish dated memberships;
  - responsibilities: they already send `updated` events of their own;
  - `created` and `deleted` events, and the format of the payloads;
  - structure and document events;
  - people whom the directory no longer lists, or signals as deleted;
  - external persons merged or modified by the processing of documents;
  - a list of the changed fields in the event. Clients read the state again;
  - cleaning up the `PersonName` nodes without person left by the lost names.

## Rules
- **Compare what is stored, before and after.** The person read from the graph
  before the write is compared with the person read after it, in the same
  transaction. The incoming message is never one of the two terms: it may hold
  data that IKG drops or rewrites, and would then differ each time (see Known
  gaps).
- Saving the same data twice gives `unchanged` the second time. This holds for
  a message with dates, with a membership of an unknown structure, or with
  names that IKG trims.
- The order of display name variants, names, identifiers, memberships and
  employments does not count, nor that of first and last names within a name.
- Two overlapping saves of the same person must not hide a change: the person is
  locked before the first read.
- When in doubt, `updated`: a needless event costs a read, a missing one leaves
  a client outdated.
- **Harvesting is a separate decision.** `publications_to_be_updated` is sent
  in the same cases as today: a change of membership, employment or name must
  never start a harvest. `create_or_update_person` still starts none.
- As a consequence, a confirmed identifier that comes back without its flags
  still starts a harvest, but the event becomes `unchanged`: nothing has changed
  in the graph.
- One save sends one person event, in the same mode as today (`batch`).

## Constraints
- Follow AGENTS.md: the DAO reports what changed, the service chooses the
  signal. Pylint must not regress.
- The two decisions (event and harvesting) are separate in the status returned
  by the DAO, so that one cannot follow the other by accident.
- Tests go through the service and check the signals sent, harvesting included.
  Nothing covers the choice between `updated` and `unchanged` today.
- All examples and fixtures are synthetic.

## Known gaps in IKG today
- **`PersonDAO.get` can return an incomplete person.** `get_person_by_uid`
  returns one row for each combination of name, membership and employment, and
  only the first is kept. Event payloads are truncated, and a second name is
  lost when a person is read then saved (`resave`, addition or confirmation of
  an identifier). Found by reading the code, to be reproduced by a test first.
- **Updating a person loses a name that has only first names or only last
  names.** `create_person_names` stops on the empty list before it links the
  name to the person. Creation is not affected.
- `UpdateStatus` has `memberships_changed`, which the service ignores,
  `names_changed`, always `None`, and nothing about employments, although
  their comparison is computed.
  - **Using `memberships_changed` as it is would be wrong.** It compares the
    stored memberships with those of the message. The stored ones have no dates:
    `create_membership` and `create_employment` do not write them, and
    `_hydrate` does not read them. Any membership received with a date is thus
    seen as changed on each message, and its edges are deleted and created
    again. The same goes for a membership of a structure that is not in the
    graph, which is skipped with an error in the logs, and for employments, even
    without dates: a position received has a title, a stored one does not.
- The comparison of employments fails with a `TypeError` for a person who has
  two employments in the same institution, one with a position and one
  without: the sort key mixes a string and `None`.
- `AgentIdentifierService.identifiers_are_identical` returns `True` when the
  identifiers are **different**. Its only caller stores the result in
  `identifiers_changed`, so the outcome is right, but the name invites a
  mistake. To be renamed or inverted, together with its caller.
- That comparison includes the `validated` and `authenticated` flags. Once a
  user has confirmed an identifier, a directory message without these flags is
  seen as a change of identifiers, and starts a harvest.

## Effect on clients
- CRISalid open data: receives the changes it needs. Nothing to change there.
- SoVisu+: none expected. Its `PersonWorker` does not look at the action, and
  reads the person again for `unchanged` events as well.
- The number of events does not change, only their action. Their memberships and
  employments become complete.
- Declared follow-up: the message catalog in `crisalid-deployment` should state
  what `updated` and `unchanged` mean for people.

## Open questions
- Should a confirmed identifier that comes back without its flags still start a
  harvest? This intent leaves it as it is. Fixing it would save harvests, but
  changes when they start.

## Settled questions
- Do the edges of memberships still need to be rewritten when only the message
  differs? No: they are compared on what is stored, the structure for
  memberships, the institution and position code for employments. A membership
  of an unknown structure still causes a rewrite, which is harmless.

# Design

## Context

See proposal.md - Why. Relevant current state:

- `PeopleService` sends `updated` only if `UpdateStatus.identifiers_changed`.
  `memberships_changed` is ignored, `names_changed` is always `None`, and
  employments are absent.
- These flags compare the stored person with the message. The message holds
  data that is never stored (dates, position titles, unknown structures), so
  they differ on every save for many people.
- `get_person_by_uid.cypher` keeps the name, membership and employment as
  grouping keys. It returns one row for each combination, and
  `_get_person_by_uid` keeps the first. This was found by reading the query,
  not by running it: task 1.1 starts by reproducing it.
- `create_person_names.cypher` chains `UNWIND` on first then last names. An
  empty list ends the row before `HAS_NAME` is created.
- `_update_person_transaction` reads the person before taking any lock, and
  ten workers process directory messages in parallel.
- `person_identifiers_updated` is sent only by `create_or_update_person`, and
  handled by the same function as `person_updated`.

## Goals / Non-Goals

**Goals:**
- One comparison, on hydrated `Person` objects, that a new stored field cannot
  silently escape.
- Two independent decisions in the status returned by the DAO.

**Non-Goals:**
- Avoiding every needless rewrite of edges.
- A general change detection shared with structures or documents.

## Decisions

### Compare two reads of the graph

`_update_person_transaction` reads the person before the writes and again after
them, in the same transaction, and compares the two in a normalised form.

The normalised form is the dump of the model, with its lists sorted by a key
that accepts missing values, including first and last names within a name.
Duplicates are kept. Starting from the whole model means that a field added to
`Person` and hydrated later, such as dates, is compared without further work.

Alternative: compare with the message after removing what is not stored.
Rejected: it duplicates the storage rules, and breaks when they change.
Alternative: a hash stored on the node, as for projects. Rejected: other
queries modify people and would leave it outdated.

Cost: one more read for each save.

### Status

`UpdateStatus` becomes:

| Field | Compares | Used for |
|---|---|---|
| `person_changed` | stored before / stored after | action of the event |
| `identifiers_changed` | stored before / message | harvesting |

`names_changed` and `memberships_changed` are removed. The service evaluates
the two fields in separate conditions. `update_person` still requests the
harvest before it sends the event. `create_or_update_person` ignores
`identifiers_changed`.

A confirmed identifier received without its flags keeps them in the graph:
`person_changed` is false and `identifiers_changed` is true. The harvest is
requested as today, but the event goes from `updated` to `unchanged`.

### One signal

`create_or_update_person` calls `signal_person_updated`. The
`person_identifiers_updated` signal and its wiring are removed. Its events were
sent in batch mode by default, so the mode does not change.

### Complete read

`get_person_by_uid.cypher` collects names, identifiers, memberships and
employments independently, and returns one row for each person, with the same
columns. This also avoids the product of the four lists. A missing person still
gives no row, hence `None`.

`find_person_by_identifier.cypher` groups correctly and is left as it is.

### Partial names

`create_person_names.cypher` uses nested `FOREACH`, as `create_person.cypher`
does, and creates `HAS_NAME` with the `PersonName`.

### Lock before the first read

A new query sets then removes a temporary property on the person, which takes a
write lock held until the end of the transaction. It runs before the first
read. Without it, two overlapping saves can both read the old state, and the
second can restore it while it reports no change.

If the person does not exist, it matches nothing and `NotFoundError` is raised
as today.

### Rewriting of edges

Edges are still deleted and created again only when needed, but the comparison
with the message is limited to what is stored: the structure uid for
memberships, the institution uid and position code for employments. A missing
position is sorted as an empty string, which fixes the `TypeError`.

A membership of an unknown structure still causes a rewrite on each save. It has
no effect on the event.

### `identifiers_are_identical`

It returns `True` when identifiers differ. It is corrected to match its name,
and its only caller negates it, in the same commit.

## Risks / Trade-offs

- [More `updated` events mean more work for clients] → intended. Their total
  number does not change.
- [Wave of `updated` events after deployment] → none expected, since both terms
  of the comparison use the corrected read. People who had lost a name get it
  back, with an `updated` event, when the directory sends it again.
- [Payloads take `first_name` and `last_name` from the first name read, and
  names have no stored order] → not new. The format is out of scope, and order
  is ignored by the comparison.
- [The lock serialises saves of the same person] → they already wait for each
  other at the first write.
- [Correcting `identifiers_are_identical` without its caller would invert
  harvesting] → tests check harvest signals in both directions.

## Migration Plan

Deploy the application: no schema or data change. To roll back, deploy the
previous version. Second names already lost cannot be recovered from the graph:
they come back with the next directory message that holds them.

# AGENTS.md
@AGENTS.local.md

## Git branches

- All development starts from a clean `dev-main`: no uncommitted change.
- The work itself is done on a feature branch created from `dev-main`, never directly on `dev-main` or `main`.
- Before changing anything, check the current branch. Go on only in two cases:
  - you are on a clean `dev-main`: create the feature branch, then work on it;
  - you are on a feature branch whose name matches the work at hand.
- In any other case, **stop** and ask the user: another branch, a feature branch about something else, a `dev-main` that is not clean.
- Commit only when the user tells you to.
- Never push. The user pushes and opens the pull request.

## Git commits

- Commit messages must be short and to the point. A short bullet lists, no detailed explanations.
- Do not add a `Co-Authored-By` trailer or any other signature to commits.
- Do not add Claude.md
- Always run pylint before committing:
  ```bash
  pylint --rcfile=.pylintrc app/
  ```
  The score must not regress. Fix all E-level (error) issues; fix or suppress C/W/R issues with inline `# pylint: disable=<code>` comments when the warning is a false positive or acceptable trade-off.

## Application architecture

**CRISalid IKG** is a Python/FastAPI middleware that manages an institutional knowledge graph about research — researchers, structures, scholarly output, projects, and related entities.

### What it does

It acts as a central graph integration layer: it ingests entity events from upstream services (directory, harvesters), deduplicates and merges data, and publishes lifecycle events downstream. Data is stored as a graph in Neo4j; business objects are handled in memory as Pydantic models.

### Layer overview

```
External services (directory, harvesters, …)
        │  RabbitMQ messages
        ▼
AMQP layer  (app/amqp/)
  ├─ AMQPInterface — connection management, exchange/queue declarations, listener startup
  ├─ Topic message processors — one per domain (people, publications, structures, user actions, harvesting events)
  │    each processor decodes JSON, validates, calls services
  └─ AMQP message factories — build and publish outbound lifecycle events
        │  service calls
        ▼
Service layer  (app/services/)
  ├─ One service class per domain: PeopleService, DocumentService, ResearchUnitService, …
  ├─ Orchestrates business logic (merge strategies, equivalence, metadata computation, …)
  ├─ Calls DAOs for persistence; calls other services for cross-domain logic
  └─ Emits blinker signals on completion
        │  DAO calls / signals
        ▼
DAO / graph layer  (app/graph/)
  ├─ Generic DAO and DAOFactory interfaces — backend-agnostic
  ├─ Neo4j implementation — Neo4jDAOFactory maps entity types to concrete DAOs
  │    (PersonDAO, DocumentDAO, SourceRecordDAO, ResearchUnitDAO, …)
  └─ DAOs execute async Cypher queries; return (uid, Status) where Status ∈ {CREATED, UPDATED, DELETED, UNCHANGED}
        │  Cypher
        ▼
Neo4j database
```

Neo4j is the **only** implemented graph backend. It is accessed **exclusively** through DAOs — never directly from services or routes.

### Message-driven design

Although the app runs as a FastAPI process, the primary driver of work is **AMQP** (RabbitMQ), not HTTP. The six inbound topic queues are:

| Topic | Processor | Responsibility |
|---|---|---|
| People | `AMQPPeopleMessageProcessor` | Directory service person events |
| Publications | `AMQPReferenceMessageProcessor` | Harvester reference/publication events |
| Structures | `AMQPStructureMessageProcessor` | Research unit events |
| User actions | `AMQPUserActionsMessageProcessor` | Graph-side task requests |
| Harvesting events | `AMQPHarvestingEventsMessageProcessor` | Harvesting state and result notifications |
| Projects | `AMQPProjectMessageProcessor` | Directory bridge `projects_event` messages (research projects from Oscar); one worker |

Each processor runs with configurable parallelism (default 10 workers). Inbound messages are placed on internal asyncio queues; workers pull from these queues and call services.

Outbound events are published by AMQP message factories, triggered by blinker signals (see below).

### Internal event / signal system

`app/signals.py` defines named **blinker** signals for every entity lifecycle:

- `person_created`, `person_updated`, `person_unchanged`, `person_deleted`
- `structure_created/updated/unchanged/deleted`, `institution_created/updated/unchanged/deleted`
- `document_created/updated/unchanged/deleted`, `document_created_from_sources`, `document_sources_changed`
- `source_record_created/updated`, `source_journal_created/updated/unchanged/deleted`
- `publications_to_be_updated`, `harvesting_state_event_received`, `harvesting_result_event_received`
- `project_created/updated/unchanged/deleted` (sent with `project_uid`; not republished on the `graph` exchange)

Signal handlers are registered at startup in `CrisalidIKG.__init__` (app/crisalid_ikg.py). Key listener wiring:

- `document_sources_changed` / `document_created_from_sources` → `DocumentService` (recompute metadata, OA colors)
- `source_record_created/updated` → `EquivalenceService` (deduplication clustering) + `SourceRecordIndex` (Elasticsearch)
- All lifecycle signals → `AMQPInterface` (republish as outbound events)

`signal_person_updated` and `signal_structure_updated` send batch messages unless given another `mode`. `ResponsibilityService` calls both with `MessageMode.INTERACTIVE` after each creation, update or deletion of a responsibility, so that a revoked right reaches clients quickly. There is no signal or event for responsibilities themselves.

Person and structure event payloads have a `responsibilities` list in their `fields`: `uid`, `start_date`, `end_date`, `source`, `position` (`code`, `generic_code`, `local_code`, `category`, `labels`), `labels`, and the uid of the other end (`organization_uid` in person events, `person_uid` in structure events). It holds past, current and future responsibilities, and only those directly on the structure. **No event is sent when a responsibility starts or ends by the passing of time: clients must evaluate the dates themselves, in particular before granting access.**

Person and structure event payloads also have a `public_id` key in their `fields`, in every event including `deleted`. It is `null` for external persons and units.

When an existing person is saved (`PeopleService.update_person` and `create_or_update_person`), exactly one person event is sent, in batch mode:

- `updated` if the person stored in the graph differs after the save: display name and its variants, names, identifiers with their flags, memberships, employments with their position, `external` or `public_id`. The order of lists does not count;
- `unchanged` otherwise, even if the received data differs from what is stored: dates of memberships and employments, for instance, are received but not stored.

`PersonDAO` locks the person, reads it before and after the writes in the same transaction, and reports `person_changed`. Never compare with the received data to choose the action.

Harvesting is a separate decision: `update_person` sends `publications_to_be_updated` only if the received identifiers, flags included, differ from the stored ones (`identifiers_changed`), whatever the action of the event. `create_or_update_person`, used for directory messages of type `unchanged`, never requests a harvest for an existing person.

Signals decouple processors from downstream business logic and allow multiple independent reactions to the same event.

### HTTP surface

The app exposes a small REST API (prefix `/api/v0/`) for querying entities:

- `/api/v0/person/` — people
- `/api/v0/organization/` — organizations
- `/api/v0/source_records/` — source records
- `/health/` — health check

HTTP is a secondary interface; it does not drive writes.

### CLI

`app/cli.py` is a **Typer** CLI with sub-commands grouped by domain:

```
people       — dispatch_event, dispatch_all, find
structures   — dispatch_event, dispatch_all, find
documents    — recompute_metadata, dispatch_event, repair-shared-authority-state
source_records / source_journals — maintenance commands
responsibilities — create, update, delete, show, list, positions list, positions refresh
public-ids   — assign, check, export, import
```

CLI commands bootstrap the full app lifecycle (`@with_app_lifecycle` decorator initialises Neo4j and AMQP connections) and then manually fire signals or call services. This is the main tool for admin and testing operations.

`documents repair-shared-authority-state [--dry-run] [--batch-size N]` repairs graphs written before authority organisation states without identifiers were keyed by their normalised name (issue #437), where all such organisations were merged into one state. It sets that state aside, fully recomputes the documents affiliated to it, removes the leftover affiliation statements, and deletes the state if it has no other relation (otherwise it reports them and keeps it). If a document fails to recompute, it removes no link and keeps the state, so that the next run retries the failed documents. It can be run again safely. Deploy the fix and run the repair before the Oscar projects DAG first runs, so that no project links to the shared state.

`people find` and `structures find` give the uids that other commands expect. The `responsibilities` group manages who holds which position in which structure:

```bash
python -m app.cli people find --name "doe"                       # internal persons only
python -m app.cli structures find --name "histoire" --type ResearchUnit
python -m app.cli structures find --identifier uai:0123456X --json

python -m app.cli responsibilities create --person-uid local-jdoe \
    --organization-identifier local:U123 --position D30 --start 2025-01-01
python -m app.cli responsibilities update UID --end 2026-08-31    # end of a mandate
python -m app.cli responsibilities update UID --clear-end --label "fr:Direction par intérim"
python -m app.cli responsibilities update UID --remove-label fr
python -m app.cli responsibilities delete UID                     # mistakes only
python -m app.cli responsibilities show UID
python -m app.cli responsibilities list --organization-type ResearchUnit --generic-code D30 --current
python -m app.cli responsibilities list --person-identifier orcid:0000-0002-1825-0097 --json
python -m app.cli responsibilities positions list
python -m app.cli responsibilities positions refresh              # apply the configuration file
```

A refused operation prints its reason on the standard error and exits with status 1. If a responsibility is written but one of its events raises an error, the command exits with status 2 and prints the `dispatch-event` commands that send it again. Do not run `create` again in that case. Failures the AMQP publisher only logs do not change the exit status.

The `public-ids` group manages the public identifiers of internal persons and organization units (see "Public identifiers" below, and `README.md` for the deployment and rebuild procedures):

```bash
python -m app.cli public-ids assign --dry-run                     # count missing ones
python -m app.cli public-ids assign --label Person --batch-size 500
python -m app.cli public-ids check                                # status 1 if any is missing
python -m app.cli public-ids export --output public_ids.csv       # confidential file
python -m app.cli public-ids import public_ids.csv --dry-run
python -m app.cli public-ids import public_ids.csv --replace      # after a rebuild
```

`import` writes all accepted values in one transaction, and exits with status 1 if it refused any. These commands send no event: run `people dispatch-all updated` and `structures dispatch-all updated` after `assign` or `import`.

### Neo4j setup

Schema setup runs once at startup via `Neo4jSetup.run()` (called from `setup_graph()` in `crisalid_ikg.py`). It creates all constraints inside a single write transaction using `CREATE CONSTRAINT IF NOT EXISTS`, so it is safe to run on every restart.

`Neo4jConnexion` is a thin async context manager — it opens a driver, yields it, then closes it. There is no long-lived connection singleton; each DAO operation acquires and releases a driver through this context manager.

Constraints are split into two tiers controlled by the `neo4j_edition` setting (default: `"community"`):

- **Community** — uniqueness constraints on `uid` for every node type (`Person`, `Document`, `SourceRecord`, `ResearchUnit`, `Institution`, `Journal`, `Concept`, …), uniqueness on the `public_id` of `Person` and `OrganizationUnit`, composite uniqueness on identifier `(type, value)` pairs, and uniqueness on `Literal (value, language, type)`.
- **Enterprise only** — additionally: `NOT NULL` constraints on `AgentIdentifier.type` and `.value`.

When adding a new node type or identifier type, a corresponding `CREATE CONSTRAINT` method must be added to `Neo4jSetup` and called from `_create_constraints`.

### Testing

Tests require a running Neo4j instance. The user starts it outside the IDE:

```bash
docker run --publish=7475:7474 --publish=7688:7687 --env=NEO4J_AUTH=none \
  -e NEO4J_apoc_export_file_enabled=true \
  -e NEO4J_apoc_import_file_enabled=true \
  -e NEO4J_apoc_import_file_use__neo4j__config=true \
  -e NEO4JLABS_PLUGINS='["apoc"]' \
  neo4j:5-community
```

Before running tests, check that the instance is reachable. If it is not running, stop and ask the user to start it — do not attempt to start it yourself.

```bash
# Run all tests
APP_ENV=TEST pytest

# Run specific tests
# Add `import pytest` and `@pytest.mark.current` to the target test functions, then:
APP_ENV=TEST pytest -m current
# Always run from the project root. 
# Always remove @pytest.mark.current before committing.
```

### Embedding pipeline

Embedding support is optional, controlled by `embedding_enabled` (default `False`). When enabled, selected `Literal` and `TextLiteral` nodes carry a `:Embeddable` label and a Neo4j vector index (`embeddable_embedding`) is maintained on their `embedding` property.

**Embeddable literal types** (defined in `Neo4jSetup._EMBEDDABLE_TYPES`):
`organization_long_label`, `organization_description`, `research_unit_name`, `research_unit_description`, `institution_name`, `institution_country_name`, `institution_state_name`, `institution_continent_name`, `concept_pref_label`, `concept_alt_label`, `concept_definition`, `document_title`, `document_abstract`, `authority_organization_state_name`, `project_name`, `project_description`

Non-embeddable types (e.g. `person_first_name`, `person_last_name`) never receive the `:Embeddable` label.

**Node lifecycle** — `embedding_status` property:
- `"pending"` — set `ON CREATE` in the MERGE query for embeddable nodes
- `"success"` — set after a vector is stored
- `"failed"` — set when the provider call fails, with `embedding_error` property

**Signal-driven path** — `literal_updated` (in `app/signals.py`) is emitted by `DocumentService`, `OrganizationUnitService`, and `AuthorityOrganizationLocationService` after writes that produce embeddable literals. `EmbeddingService.on_literals_pending` is connected to this signal at startup (only when `embedding_enabled=True`). It processes all `pending` nodes in batches.

**Bulk / CLI path** — `cli literals compute-embeddings` (in `app/commands/literals.py`) calls `EmbeddingService.compute_embeddings(statuses, types, model_exclude)` directly, with optional `--recreate-vector-indexes` to reset and rebuild the index with new dimensions.

**Key classes:**
- `EmbeddingService` (`app/services/embeddings/embedding_service.py`) — batching, hash-based skip logic (skips provider call if `embedding_hash == sha256(value)` and model matches), failure isolation
- `EmbeddableDAO` (`app/graph/neo4j/embeddable_dao.py`) — standalone (does NOT inherit from the DAO factory framework); methods: `get_pending_nodes`, `update_embeddings_batch`, `mark_failed`, `reset_all_for_migration`, `count_by_status`, `drop_vector_index`, `recreate_vector_index`
- `OpenAICompatibleProvider` (`app/services/embeddings/providers/openai_compatible.py`) — POSTs to `{EMBEDDING_API_URL}/v1/embeddings`; requires `EMBEDDING_API_URL` and `EMBEDDING_API_MODEL` settings
- `SentenceTransformerProvider` — stub, raises `NotImplementedError`

**Neo4j setup** — `Neo4jSetup.run()` runs three separate operations in sequence (they cannot share a transaction):
1. Schema constraints write transaction
2. Migration write transaction — adds `:Embeddable` label to existing nodes of embeddable types
3. Vector index creation (`CREATE VECTOR INDEX embeddable_embedding IF NOT EXISTS`) — uses `create_embeddable_vector_index.cypher`, shared by both setup and `EmbeddableDAO.recreate_vector_index`

### Key conventions

- All I/O (Neo4j, AMQP, HTTP clients) is **async/await**.
- Pydantic models are defined in `app/models/`; they are the only way data travels between layers.
- Keep the top level of `app/models/` clean: its Pydantic models match Neo4j nodes. Utility models that do not (search criteria, summaries, reports, import rows…) go in a subdirectory, e.g. `lookups/` or `public_identifiers/`.
- Settings are environment-specific subclasses in `app/settings/`; selected via `APP_ENV`.
- Elasticsearch indexing is optional (`es_enabled` setting) and is secondary to the graph.

---

## Graph model

### Organization structures

Research structures are stored as **OrganizationUnit** nodes. Every such node carries the `OrganizationUnit` label plus one or more specific labels that reflect its position in the taxonomy:

| Pydantic class | Neo4j labels | `generic_type` | Typical `national_type` |
|---|---|---|---|
| `Institution` | `OrganizationUnit:Institution` | `institution` | `UNIV`, `EPE`, `COMUE` |
| `InstitutionSubdivision` | `OrganizationUnit:InstitutionSubdivision` | `institution_subdivision` | `UFR`, `FAC` |
| `ResearchUnit` | `OrganizationUnit:Unit:ResearchUnit` | `unit` | `UMR`, `UAR`, `UR`, `IRL` |
| `SupportUnit` | `OrganizationUnit:Unit:SupportUnit` | `unit` | — |
| `AdministrativeUnit` | `OrganizationUnit:Unit:AdministrativeUnit` | `unit` | — |
| `UnitSubdivision` | `OrganizationUnit:UnitSubdivision` | `unit_subdivision` | — |
| `Team` | `OrganizationUnit:Team` | `team` | `TEAM`, `THEME` |

Each OrganizationUnit node stores:
- `uid` — primary key (e.g. `local-U123`)
- `public_id` — public identifier, internal units only (see "Public identifiers")
- `generic_type`, `national_type` — classification enums
- Labels (**HAS_LONG_LABEL**, **HAS_SHORT_LABEL**, **HAS_LOCAL_TYPE** → `Literal` nodes)
- Descriptions (**HAS_DESCRIPTION** → `TextLiteral` nodes)
- Identifiers (**HAS_IDENTIFIER** → `AgentIdentifier` nodes)

Inter-structure relationships:
- **PART_OF** — strong structural inclusion (e.g. a faculty inside a university), with optional `start_date` / `end_date` properties
- **MEMBER_OF** (between OrganizationUnit nodes) — supervision/membership, with optional `position` (`main_supervision`, `associated_supervision`, `participating_supervision`), `start_date`, `end_date`

### Persons

**Person** nodes are built from the institution's own people registry (`external: False`) or discovered as co-authors of publications (`external: True`).

Internal persons have a `public_id` (see "Public identifiers"). They are linked to:
- Research structures via **MEMBER_OF** → `OrganizationUnit` (`:ResearchUnit` label)
- Employing institutions via **EMPLOYED_AT** → `OrganizationUnit` (`:Institution` label); the relation carries an optional `position_code` property
- Their published works via **HARVESTED_FOR** ← `SourceRecord`

Identifiers are stored as **AgentIdentifier** nodes linked by **HAS_IDENTIFIER**. Person names are stored as **PersonName** nodes linked by **HAS_NAME**, each PersonName having **HAS_FIRST_NAME** and **HAS_LAST_NAME** edges to **Literal** nodes.

External persons (`external: True`) have only a `display_name` (and optionally `display_name_variants`); they carry no **MEMBER_OF** or **EMPLOYED_AT** relations — their affiliations appear only at the **Contribution** level (see below).

### Public identifiers

Every internal `Person` and `OrganizationUnit` has a `public_id`: a lowercase UUID version 4, unique by label, that can be published in place of the `uid`, which embeds a local identifier. A node is internal unless its `external` property is true.

- It is assigned by the write queries in Cypher, once `external` is set. **Any new query that creates an internal person or unit, or makes one internal, must fill a missing `public_id`** with the same `CASE` expression as `create_person.cypher`.
- It never changes. Only `public-ids import --replace` overwrites one.
- It is never taken from a message or a request: DAOs do not pass the `public_id` of the object to queries, and overwrite it with the value returned by the graph. Never use it to match or merge nodes.
- External nodes are given none. A person who was internal keeps theirs, but events send `null`.

### Source layer and documents

The harvesting process creates **SourceRecord** nodes, each linked to a Person by **HARVESTED_FOR**. SourceRecords are the raw bibliographic records as they appear in external databases (Hal, OpenAlex, ScanR, IdRef…). They carry a full source layer: **SourceContribution**, **SourceIdentifier**, **SourceIssue**, **SourceJournal**, etc. This layer is rarely needed unless the question specifically concerns how a reference appears in a given database.

From SourceRecords, a merging algorithm produces **Document** nodes, with specific sublabels: `Article`, `Book`, `BookChapter`, `ConferencePaper`, `Thesis`, etc.

Documents are linked to:
- **Concept** nodes via **HAS_SUBJECT** — treat with caution (see note below)
- **Concept:Topic** nodes via **HAS_TOPIC**, carrying `source` (`"openalex"` when propagated from the source records' own HAS_TOPIC edges, `"crisalid"` when computed by the Crisalid-taxi classifier), `score`, and for `crisalid` links `model` and `computed_at`. Documents also store `topics_input_hash` / `topics_model` / `topics_computed_at` (skip logic for Crisalid-taxi calls)
- **Literal** nodes via **HAS_TITLE** (type `"document_title"`) and **HAS_ABSTRACT** (type `"document_abstract"`)
- **Journal** nodes (for journal articles) via **PUBLISHED_IN**, which carries `issue`, `volume`, and `page` properties

> ⚠️ **Do not overweight concepts**: they are often assigned approximately, and many (e.g. "Theses and academic writings", "Sociology") are document-type or domain labels derived from automatic tagging with low informational value. To identify a researcher's themes, titles (**HAS_TITLE**) and abstracts (**HAS_ABSTRACT**) are more reliable.

### Contributions and co-authorship

Co-authors are represented by **Contribution** nodes linked to a Document by **HAS_CONTRIBUTION**, and to a Person by **HAS_CONTRIBUTION** (incoming from Person). Each Contribution carries:
- One or several **roles** from the Library of Congress vocabulary (e.g. `http://id.loc.gov/vocabulary/relators/aut` for author, `.../edt` for editor)
- For external co-authors: **HAS_AFFILIATION_STATEMENT** → **AuthorityOrganization**, representing the affiliation signature from the external database

### Authority organizations

External research structures (non-managed) are stored as **AuthorityOrganization** nodes via two subtypes:
- **AuthorityOrganizationState** — an organization at a point in time, with identifiers (RoR, IdRef, Hal) and a `display_name`
- **AuthorityOrganizationRoot** — groups states via **HAS_STATE** relations (handles renames, mergers, splits)

When a contribution affiliation cannot be resolved to a specific state, it links to the root instead. `display_name` is a direct property (no intermediate Literal node).

### Journals

**Journal** nodes are linked to `JournalArticle` documents via **PUBLISHED_IN**. A Journal carries `titles` (list of strings), `publisher`, and `issn_l` (linking ISSN). Individual ISSNs are stored as **JournalIdentifier** nodes linked by **HAS_IDENTIFIER**.

### Projects

Research projects come from Oscar, through the `projects_event` messages of the directory bridge. A message carries the full state of one top-level project.

| Node | Labels | Properties |
|---|---|---|
| Top-level project | `Project` | `uid`, `acronym`, `code`, `status`, `start_date`, `end_date`, `message_hash` |
| Work package / task | `Project:WorkPackage`, `Project:Task` | same, without `message_hash` |
| Contribution | `Contribution:ProjectContribution` | `uid`, `role`, `start_date`, `end_date` |
| Funding | `Funding` | `uid`, `status`, `start_date`, `end_date`, `monetary_amount_value` (number), `monetary_amount_currency` |
| Funding application | `FundingApplication` | `uid`, `status` |
| Identifiers | `ProjectIdentifier`, `FundingIdentifier` | `type`, `value` |

The `uid` of a project, part, contribution, funding and application is the value of its `oscar` identifier (e.g. `oscar:project:1042`).

Relationships:
- `(part)-[:IS_PART_OF]->(project or part)`
- `(project or part)-[:HAS_NAME]->(:Literal {type: "project_name"})`
- `(project or part)-[:HAS_DESCRIPTION {type}]->(:TextLiteral {type: "project_description"})`, with `type` ∈ `internal`, `public`, `generated` on the edge
- `(project or part)-[:HAS_IDENTIFIER]->(:ProjectIdentifier)`, `(funding)-[:HAS_IDENTIFIER]->(:FundingIdentifier)`
- `(agent)-[:HAS_CONTRIBUTION]->(:ProjectContribution)-[:HAS_TARGET]->(project or part)`
- `(:ProjectContribution)-[:ASSOCIATED_TO]->(:Funding)`
- `(project)-[:FUNDED_BY]->(:Funding)`
- `(organisation)-[:PROVIDES {position}]->(:Funding)`
- `(:FundingApplication)-[:REQUESTS]->(:Funding)`
- `(agent)-[:IS_REQUESTER_IN {position}]->(:FundingApplication)`
- `(organisation)-[:IS_ADDRESSEE_OF {position}]->(:FundingApplication)`

An agent is a `Person`, an `OrganizationUnit`, an `AuthorityOrganizationState` or an `AuthorityOrganizationRoot`.

**Ownership boundary**: parts, project contributions, fundings and applications belong to one top-level project and are rewritten or deleted with it. Persons, organization units, source persons and organizations, authority organizations, literals and identifier nodes are shared and never deleted with a project. Project contributions share the `Contribution` label with document contributions; queries on `:Contribution` that are not anchored on a document also see them.

### Responsibilities

A responsibility is a position held by an internal person in an internal organization unit, over an optional period.

| Node | Labels | Properties |
|---|---|---|
| Responsibility | `Involvement:Responsibility` | `uid` (UUID), `start_date`, `end_date` (both optional and inclusive), `source` (`cli`), `created_at`, `updated_at` |
| Position | `ResponsibilityPosition` | `code`, `generic_code`, `local_code` (local positions only), `category` (`organizational` or `access_control`) |

Relationships:
- `(:Person)-[:HAS_RESPONSIBILITY]->(:Responsibility)-[:HAS_TARGET]->(:OrganizationUnit)`
- `(:Responsibility)-[:HAS_POSITION]->(:ResponsibilityPosition)`
- `(:Responsibility)-[:HAS_LABEL]->(:Literal {type: "responsibility_label"})`: one-off labels, at most one per language, which take precedence over those of the position
- `(:ResponsibilityPosition)-[:HAS_LABEL]->(:Literal {type: "responsibility_position_label"})`

`Responsibility.uid` and `ResponsibilityPosition.code` are unique. `code` is `generic_code` or `generic_code/local_code`. The closed list of generic codes, their category and the kinds of organization they apply to are in `app/models/responsibility_positions.py`; labels and local positions come from configuration (see `README.md`). Not to be confused with `app/models/positions.py`, the statutory corps of employments.

- Responsibilities are not fields of the `Person` and `OrganizationUnit` models, so saving either leaves them unchanged. Go through `ResponsibilityService`.
- **Any query that deletes a `Person` or an `OrganizationUnit` must also delete the responsibilities attached to it.** `merge_external_people` is exempt: external persons hold none.
- Only the direct target is stored. Which organizations and people a responsibility covers is worked out by clients.

### Literals and TextLiterals

Almost all strings in the graph are stored as typed nodes rather than plain properties:
- **Literal** — has `value`, `language` (ISO 639-1 two-letter code, or `"und"` for undetermined), and `type` (e.g. `"organization_long_label"`, `"document_title"`, `"concept_pref_label"`)
- **TextLiteral** — same fields plus a `key` (hash-based deduplication key); used for longer text such as descriptions and abstracts


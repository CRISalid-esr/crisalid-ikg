# Intent: Oscar projects consumer

## Why
CRISalid directory bridge (CDB) now broadcasts research projects read from Oscar,
through crisalid-oscar-adapter (COA), as `projects_event` messages on the
`directory` exchange. Nothing consumes them yet: IKG must write projects, their
parts, contributions, fundings and funding applications into the graph.

## What
A new inbound AMQP consumer in IKG, on the model of the structures and people
consumers, that turns each `projects_event` message into the project subgraph
in Neo4j, keeps it in step with the source (created / updated / unchanged /
deleted), and links its persons and organisations to the agents already in the
graph.

## Scope
- In:
  - queue, binding and message processor for `event.projects.project.*.batch`;
  - Pydantic models, service, DAO and Cypher queries for projects, parts,
    contributions, fundings and funding applications;
  - matching of embedded persons and organisations with existing graph agents;
  - new identifier types: `oscar` (projects, fundings, persons, organisations),
    `vat` and `duns` (organisations);
  - attributes for the three project descriptions;
  - lifecycle signals for projects, if downstream consumers need them.
- Out:
  - changes to the message format (owned by CDB, see Inputs) by default. If
    the consumer design shows one is absolutely necessary, it can still be
    made in CDB: a separate change there, with a bump of the schema's format
    version;
  - calls for proposals and call axes (not in the source);
  - `subjects[]` of scheme `erc`: ignored by the consumer for now. ERC
    disciplines will first be preloaded into the graph as concepts; linking
    projects to them is a later, separate issue;
  - outbound project events on the `graph` exchange and SoVisu+ display,
    unless the design shows they are needed now;
  - any change to COA, and any change to CDB beyond a necessary format change.

## Inputs
- Message contract (normative), in the CDB repository
  ([crisalid-directory-bridge](https://github.com/CRISalid-esr/crisalid-directory-bridge)):
  - `contracts/projects_event/schema.json`, format version 0.1.0;
  - `contracts/projects_event/examples/*.json`: synthetic messages, reusable
    as consumer test fixtures;
  - `openspec/specs/projects-event-format/spec.md`: field-by-field rules and
    the mapping from COA;
  - `docs/intents/oscar-projects-dag.md`: the design discussion, including
    the "Expected mapping to the graph" table (informative).
- Message catalog: `map/message_catalog.qmd` of crisalid-deployment, section
  "Project events (`directory` exchange)".
- IKG graph model for projects (Confluence):
  https://www.esup-portail.org/wiki/spaces/ESUPCRISalid/pages/1676804099/Mod%C3%A9lisation+des+projets,
  with local copies of its two diagrams:
  - [UML class diagram of projects and fundings](projets_financements_uml_v2.png);
  - [graph model of Oscar projects (arrows.app)](modelisation_projets_OSCAR_v2.png).
- Existing IKG patterns to follow: `AMQPStructureMessageProcessor`,
  `OrganizationUnitService`, the structures and people DAOs and queries.

## Message, in short
One message per top-level project, carrying its full state (not a delta):

- project: `identifiers`, `kind`, `names` (tagged `und`), `acronym`, `code`,
  `status`, dates, `subjects` (schemes `erc`, `local`, `keyword`), and three
  descriptions (`public_description`, `internal_description`,
  `generated_description`) as language-tagged literal lists;
- `parts[]`: work packages and tasks, same shape, recursive;
- `contributions[]`: a person or organisation `contributor` with a `role`,
  dates, and for organisations the `funding` they were recorded on;
- `fundings[]`: status, dates, `monetary_amount`, `providers[]`, and one
  `application` with derived `status`, `addressees[]` and `requesters[]`.

Every entity carries exactly one identifier of type `oscar`, stable across
runs. Persons and organisations are embedded as source entities.

## Expected mapping to the graph (from the CDB intent, to be confirmed here)

| JSON path | Graph |
|---|---|
| `data` | `(:Project)` |
| `data.subjects[]` (scheme `erc`) | `-[:HAS_SUBJECT]->(:Concept:ErcDiscipline)`: later issue, once ERC is preloaded |
| `parts[]` (recursive) | `(:Project:WorkPackage\|Task)-[:IS_PART_OF]->(:Project)` |
| `contributions[]` | `(agent)-[:HAS_CONTRIBUTION]->(:Contribution:ProjectContribution)-[:HAS_TARGET]->(project or part)` |
| `fundings[]` | `(:Project)-[:FUNDED_BY]->(:Funding)` |
| `fundings[].providers[]` | `(:Organisation)-[:PROVIDES]->(:Funding)` |
| `fundings[].application` | `(:FundingApplication)-[:REQUESTS]->(:Funding)` |
| `application.requesters[]` | `(agent)-[:IS_REQUESTER_IN {position}]->(:FundingApplication)` |
| `application.addressees[]` | `(:Organisation)-[:IS_ADDRESSEE_OF {position}]->(:FundingApplication)` |

## Constraints
- Follow AGENTS.md: AMQP processor → service → DAO, Neo4j accessed only
  through DAOs, async Cypher in `app/graph/neo4j/queries`, pylint must not
  regress.
- Validate incoming messages with Pydantic models, as for the other consumers.
  The models are kept in step with the CDB JSON Schema (normative): tests run
  the CDB example messages through them.
- Full-state semantics: an `updated` message replaces the project subgraph;
  nested entities absent from it are removed. `unchanged` must be idempotent
  (CDB re-sends every project each run; messages may be duplicated).
- Never duplicate an existing person or research structure: embedded agents
  are matched by identifier first.
- `internal_description` must never be exposed by public-facing outputs.
  *Revised in the proposal:* IKG stores all three descriptions without
  filtering, the kind being on the `HAS_DESCRIPTION` edge; applications that
  expose the graph apply their own access control.
- All examples and fixtures are synthetic (reuse the CDB examples).

## Known gaps in IKG today
- No project, funding or application model, DAO, query or constraint.
- No ERC discipline concepts in the graph (to be preloaded first; `erc`
  subjects are out of this change).
- `OrganizationIdentifierType` lacks `oscar`, `vat`, `duns`;
  `PersonIdentifierType` lacks `oscar`.
- The structure processor handles `created`, `updated`, `unchanged` but not
  `deleted`; projects need `deleted`.
- No `crisalid-ikg-projects-batch` queue setting or routing key setting.

## Open questions (to settle in the design)
1. **Project identity.** UID from the `oscar` identifier
   (`oscar:project:1042`), as `local` is used for structures?
2. **Persons not in the graph.** A contributor with no matching person (e.g. an
   external researcher): create a person node (internal? external?), a source
   person, or keep the contribution without an agent link?
3. **Organisations not in the graph.** Funders and partners (foundations,
   foreign universities) are rarely research structures: create
   `AuthorityOrganization` nodes, new `Organisation` nodes, or attach to the
   institution registry?

   **Proposed direction:** two cases, decided by the presence of a `local`
   identifier.

   ```text
   embedded organisation
     a. it has a `local` identifier
        -> link directly to the research structure of the directory with that
           `local` identifier; no source organisation, no authority organisation
     b. otherwise
        -> SourceOrganization (source oscar, source_identifier oscar:organization:6410)
        -> get_cluster() -> get_or_create_authority_organization()
        -> link to the authority state / root
   ```

   Case a: for structures imported from LDAP, Oscar holds the LDAP
   `supannCodeEntite` (in `organization.code`, and `ldapsupanncodeentite`),
   which COA emits as a `local` identifier (Paris 1 mapping: e.g. LGP, `local`
   `U082`). CDB's LDAP structures use the same raw code as their `local`
   identifier, so the match is exact.

   Case b (funders, foreign partners, any organisation outside the directory):
   as for harvested organisations. Oscar's own description is kept as
   provenance, and an Oscar organisation sharing an identifier with a HAL or
   OpenAlex one joins the same cluster and resolves to the same authority
   organisation.

   Points for the design to settle:
   - **Source.** `SourceOrganization.source` is a `HarvestingSource` (`hal`,
     `openalex`, ...): Oscar needs a value there although it is not a harvester.
   - **Identifier types.** `OrganizationIdentifierType.from_str` drops unknown
     types: `vat` and `duns` must be added to take part in matching. The `oscar`
     key is the source organisation's `source_identifier`, not an identifier of
     the authority state (it is unique within one Oscar instance only).
   - **Directory match.** Case a relies on the institution's COA mapping
     filling `local` from the LDAP code; another institution may not. Should
     `nns` or `uai` also identify a directory structure, or only `local`?
   - **No matching structure.** A `local` that matches no structure (structure
     ignored in the directory, not loaded yet, or a non-LDAP internal code: COA
     types any `organization.code` that is neither a UAI nor an RNSR as
     `local`): log it and keep the contribution without a link, retry on a
     later message, or fall back to case b (with the `local` kept out of
     authority matching, as `local` values of different sources do not share
     a namespace)?
   - **Names.** Each source keeps its names on its own source organisation;
     how the authority state's names are rebuilt from its sources (the harvest
     path currently replaces them, `selected.set_names(desired.names)`) must not
     let Oscar and HAL or OpenAlex overwrite each other.
   - **Cost.** CDB re-sends every project as `unchanged` at each run (about
     1800 organisation roles): resolve again only when the Oscar source
     organisation changed.

   Authority organisations are not linked to the research structures of the
   directory, whatever their source (publications included). Linking them
   (e.g. `(:AuthorityOrganizationState)-[:SAME_AS]->(:OrganizationUnit)`) is a
   possible separate issue, out of this change.

   Persons follow the same two cases: a person of the directory matched by
   identifier (`eppn`, `local` login: see question 4), otherwise a
   `SourcePerson` and the existing person resolution (see question 2).
4. **Matching priority.** Which identifiers match a person (`eppn`, `local`,
   `orcid`, `oscar`) and an organisation (`nns`, `uai`, `siret`, `ror`,
   `oscar`), in which order? Note that `local` for a person is an Oscar login,
   which may differ from the `local` of the directory people messages.
5. **Deletion.** On a `deleted` project: delete the subgraph, or mark it
   (e.g. `deleted_at`) to keep history?
6. **Other subjects.** What to do with subjects of scheme `local` and
   `keyword` (no concept scheme either): literals on the project, or ignored
   like `erc` for now?
7. **Descriptions.** Graph attributes and indexing (embeddings?) for the three
   descriptions; how is `internal_description` protected downstream?
   *Answered in the proposal:* one `TextLiteral` per text, embeddable, with
   the kind as a `type` property of the edge; IKG does not filter
   `internal_description`, client applications do.
8. **Funding identity across projects.** One funding belongs to one project in
   COA; is a shared `Funding` node ever needed?
9. **Downstream events.** Do SoVisu+ or other consumers need project events on
   the `graph` exchange now, or later?
10. **Deployment.** Queue and dead-letter declarations in crisalid-deployment
    (`docker/crisalid-bus/definitions.sample.json`, message catalog queue
    inventory) are part of rolling this out.

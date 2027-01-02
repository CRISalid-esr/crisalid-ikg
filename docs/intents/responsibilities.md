# Intent: Responsibilities

## Why
IKG knows who is a member of a structure (`MEMBER_OF`) and who is employed by
an institution (`EMPLOYED_AT`), but not who runs them: unit directors, team
leaders, university presidents. These responsibilities are needed:

- to describe who holds which function in structures (who directs which
  laboratory, who is the head of a team, who is vice-president for research);
- to control access to sensitive information in client applications
  (SoVisu+, CRISalid-labo): a laboratory director, or a member of the central
  services given a "technical administrator" or "functional administrator"
  responsibility, sees data that others do not.

## What
A new kind of involvement, **Responsibility**, which links a person to an
organisation unit with a position, a period and labels, alongside memberships
and employments. It can be created, updated, deleted and searched through the
service layer, first from the command line, later from other sources.

## Modelling reference
The model follows CERIF2 (RDF), as it is being drafted, while staying more
compact where Neo4j's typed and attributed edges allow it.

- EuroCRIS discussion: https://github.com/EuroCRIS/CERIF-Core/issues/40
  ("How to represent institutional responsibilities").
- Outcome of the discussion:
  - EuroCRIS agrees on a new `Responsibility` entity, a sibling of
    `Employment` and `Membership` under `Involvement`;
  - a Responsibility is an independent involvement with its own date range.
    It is **not** linked to the membership or employment it relates to
    (`is-part-of`): overlaps can be deduced from the dates, and a link would
    break on partial overlaps (e.g. a new employment contract during a
    mandate);
  - the CERIF `Position` (title + code) carries the kind of responsibility.
    Whether reference lists of positions should be published as SKOS concept
    schemes is still open upstream (question 4 of the issue); IKG does not
    map its position codes to SKOS.
- Current Neo4j schema, for orientation:
  `crisalid-agents/agents/generic_agent/mcp_toolbox_unrestricted_prompt.md`.

## Scope
- In:
  - graph model, Pydantic models, service, DAO, Cypher queries and constraints
    for responsibilities and their positions;
  - a closed list of generic position codes in code, based on the BCN /
    SupAnn nomenclature, and an institution configuration file for local
    positions and labels in several languages;
  - CLI: create, update (position, dates, labels), delete, show, list
    responsibilities;
  - CLI convenience listings: responsibilities of a person, of an
    organisation, of a type of organisation (e.g. all laboratory directors),
    of a position, current or at a given date;
  - CLI lookup of persons and organisation units by name or identifier, so
    that the uid or identifier to pass to the responsibility commands can be
    found;
  - responsibilities in the outbound person and organisation events on the
    `graph` exchange (see Events).
- Out:
  - enforcement of access control: IKG stores responsibilities, client
    applications decide what they grant;
  - business rules on overlaps and cardinalities (two directors at once, a
    responsibility outside a membership period, etc.): none is applied;
  - import from the institutional LDAP directory or from CSV through the
    Airflow DAG (medium term), and from CRISalid-labo (long term). The design
    must make them possible without rework (see Constraints);
  - dedicated responsibility events on the `graph` exchange;
  - the Apollo GraphQL schema (`crisalid-apollo`), through which SoVisu+ reads
    the graph: declared follow-up, needed before SoVisu+ can use
    responsibilities;
  - SoVisu+ storage, access rules and display, which come after Apollo. This
    includes extending its perimeter rule (see Coverage);
  - audit trail of changes (no `Change` nodes);
  - dates on memberships and employments (see Known gaps);
  - changes to how memberships and employments are modelled.

## Positions

### Generic codes: the national nomenclature
Positions are based on the national nomenclature of generic roles: the BCN
nomenclature `N_FONCTION_ADMINISTRATIVE` ("Gestion du personnel" domain),
completed by SupAnn, whose LDAP attribute `supannRoleGenerique` carries the
same codes (see [rolegenerique.pdf](rolegenerique.pdf)). Codes are stored
without the LDAP scheme prefix (`D30`, not `{SUPANN}D30`).

This pays off for the later LDAP import (SupAnn directories carry these codes
in `supannRoleGenerique` and `supannRoleEntite`), and access rules are written
once for every institution.

The closed list in code is the subset useful to a university, not the whole
BCN nomenclature (which also has defects, e.g. `J63` used for two roles):

| Generic code | Role | Applies to | Category |
|---|---|---|---|
| `P00` | Président | `Institution` | organizational |
| `P10` | Vice-président | `Institution` | organizational |
| `P50` | Secrétaire général | `Institution` | organizational |
| `P51` | Secrétaire général adjoint | `Institution` | organizational |
| `P70` | Administrateur | `Institution` | organizational |
| `P71` | Administrateur provisoire | `Institution` | organizational |
| `D30` | Directeur | `Unit`, `InstitutionSubdivision`, `DoctoralSchool`, `Institution` | organizational |
| `D35` | Doyen | `InstitutionSubdivision` | organizational |
| `J60` | Directeur adjoint | `Unit`, `InstitutionSubdivision`, `DoctoralSchool`, `Institution` | organizational |
| `F10` | Chef de service | `Unit` | organizational |
| `J61` | Chef de service adjoint | `Unit` | organizational |
| `R00` | Responsable | `Team`, `Unit`, `UnitSubdivision` | organizational |
| `R40` | Responsable administratif | `Unit`, `InstitutionSubdivision`, `DoctoralSchool` | organizational |
| `H40` | Chargé de mission | any `OrganizationUnit` | organizational |
| `TECH_ADMIN` | Administrateur technique | any `OrganizationUnit` | access_control |
| `FUNC_ADMIN` | Administrateur fonctionnel / métier | any `OrganizationUnit` | access_control |

The positions needed now map to: unit director `D30`, deputy director `J60`,
manager (*gestionnaire*) `R40`, team leader `R00`, president `P00`,
vice-president `P10`.

- `P70` "Administrateur" is the (interim) head of an establishment, not an
  application administrator.
- The two **access-control** positions have no national code: they are
  CRISalid extensions, whose code format (not a letter followed by two
  digits) cannot collide with the nomenclature. They describe no real
  function in the organisation and may be "artificial", i.e. assigned to a
  member of the central services who has no other involvement with the
  target organisation. Like every responsibility, they always target one
  organisation unit (e.g. a functional administrator scoped to one faculty,
  or to the whole institution); there is no global scope.
- The generic codes, their category and the organisation kinds each applies
  to are defined in code. An institution cannot add generic codes.
- A position is refused on an organisation kind its generic code does not
  apply to (e.g. `P00` on a `Team`).
- Access control relies on the generic code only.

### Local codes: institution-specific variants
An institution may define, in its configuration file, local positions that
refine a generic one: a `local_code` under a `generic_code`, e.g. `P10` +
`VP_RECHERCHE` "Vice-président/Vice-présidente Recherche", `P10` + `VP_NUMERIQUE`
"Vice-président/Vice-présidente Numérique", `D30` + `DIR_LABO` "Directeur/Directrice de
laboratoire".

- A local position inherits everything from its generic code: category,
  applicable organisation kinds, access rules. It only adds a code and
  labels.
- Every generic code is a position in its own right, with or without local
  variants.
- Only one position may exist for a given generic code and local code.

### Labels
- Labels are free, language-tagged, and vary from one institution to another.
  Each position (generic or local) has labels: IKG ships default `fr` and
  `en` labels for the generic codes; the institution's file may override them
  and gives the labels of its local positions. They are **configuration**.
- Labels on a single responsibility are kept for one-off cases (e.g. a
  specific mission title under `H40`); recurring variants are local
  positions. They are **data**, edited from the CLI (later from the other
  sources), and override the position's labels when present.

### Configuration file
- IKG ships a default YAML file giving `fr` and `en` labels for every generic
  code. It always applies.
- An institution may add its own YAML file, placed in a configuration
  directory mounted in the Docker container (declared in crisalid-deployment)
  and referenced by the `RESPONSIBILITIES_CONFIG_FILE` setting. Its position
  entries apply on top of the defaults: an entry for a position that has
  default labels replaces all the labels of that position, any other entry
  adds a local position.
- Each position entry has a mandatory `generic_code`, always from the closed
  list (otherwise an error), an optional `local_code`, and labels. Two entries
  of a file with the same `generic_code` and `local_code` are an error.

```yaml
positions:
  - generic_code: P10
    local_code: VP_RECHERCHE
    labels:
      fr: "Vice-président/Vice-présidente Recherche"
      en: "Vice-President for Research"
```

- At startup, IKG loads the positions and their labels if the graph has none.
  If it has any, it does nothing.
- `responsibilities positions refresh` applies the configuration to the graph:
  it creates missing positions and makes the `HAS_LABEL` edges of the others
  match it (the shared `Literal` nodes themselves are kept). It is needed after
  a change to the file, or an IKG version that adds generic codes.
- Once a position (generic or local) is in the graph, IKG never removes it:
  a position absent from the configuration keeps its node, and removing one is a
  manual operation, with Cypher queries.
- The labels must be in the graph because clients (SoVisu+, MCP agents, raw
  Cypher) read the graph, not IKG's settings.
- The configuration is the only source of position labels: they are not editable from
  the CLI, which would be overwritten at the next refresh.

## Internal persons and organisations
Responsibilities are only defined on internal persons and internal
organisations.

- Neither the person nor the organisation may have `external` set to true.
- When an identifier matches both an internal and an external node, the
  internal one is used.

## Graph model

Memberships and employments are edges. A responsibility needs more than an
edge can carry (labels as `Literal` nodes, a uid for update and deletion,
several responsibilities between the same person and organisation over time),
so it is a node, as `ProjectContribution` is:

```text
(:Person)-[:HAS_RESPONSIBILITY]->(:Involvement:Responsibility {
      uid, start_date, end_date, source, created_at, updated_at })
(:Responsibility)-[:HAS_TARGET]->(:OrganizationUnit)
(:Responsibility)-[:HAS_POSITION]->(:ResponsibilityPosition {
      code, generic_code, local_code, category })
(:Responsibility)-[:HAS_LABEL]->(:Literal { type: "responsibility_label" })
(:ResponsibilityPosition)-[:HAS_LABEL]->(:Literal { type: "responsibility_position_label" })
```

- `uid`: always a generated UUID, whatever the source.
- Each responsibility has exactly one person, one organisation unit and one
  position.
- `ResponsibilityPosition.code`: unique key, `generic_code` alone (`P10`) or
  `generic_code/local_code` (`P10/VP_RECHERCHE`). A composite uniqueness
  constraint on (`generic_code`, `local_code`) would not apply to nodes whose
  `local_code` is null, hence this computed key with its own uniqueness
  constraint.
- `category` of a position, inherited from its generic code:
  `organizational` (a real function in the organisation: directors, managers,
  team leaders, president, vice-presidents) or `access_control` (technical
  and functional administrators).
- `source`: where the responsibility comes from (`cli`, later `ldap`, `csv`,
  `crisalid-labo`), so that a full-state import from one source only replaces
  its own responsibilities.
- `start_date`, `end_date`: optional. A responsibility is current at date D
  when it has no `start_date` or `start_date <= D`, and no `end_date` or
  `D <= end_date`: `end_date` is inclusive, and a responsibility with no
  `end_date` is current.

## Coverage
A responsibility records only the organisation it targets. The organisations
and people it covers are not stored: client applications work them out from
the graph, so that coverage follows every change of structure, membership or
employment.

- **Organisations**: the target itself, and every organisation from which a
  chain of `PART_OF` or `MEMBER_OF` links, of any length and in any order,
  goes up to the target. Both are needed: faculties are `PART_OF` their
  institution, but research units are `MEMBER_OF` it.
- **People**: members (`MEMBER_OF`) of any covered organisation, and people
  `EMPLOYED_AT` any covered institution.
- The rule is the same for every kind of target. An administrator of a COMUE
  covers its member universities and everything below them.
- The supervision type (`position` of `MEMBER_OF`) plays no role: a joint unit
  is covered for each of its supervising institutions.
- Only current links count, where the graph has their dates (see Known gaps).
- Coverage says what a responsibility reaches, not what it allows: that
  depends on the generic code of the position, in the client's access rules.

```cypher
MATCH (o:OrganizationUnit)-[:PART_OF|MEMBER_OF*0..]->
      (:OrganizationUnit {uid: $target_uid})
RETURN DISTINCT o      // date filter left out
```

## Events
Responsibilities are not published as events of their own: they are carried
in the existing person and organisation events on the `graph` exchange.
Creating, updating or deleting a responsibility republishes an `updated` event
for its person and for its organisation unit, whose payloads include their
responsibilities in their natural shape, reflecting the Neo4j model: uid,
dates, source, position (`code`, `generic_code`, `local_code`, `category`,
labels), responsibility labels, and the uid of the person or organisation at
the other end.

- SoVisu+ uses these events as a trigger only: it keeps the uid and reads the
  entity again through Apollo. It therefore needs the Apollo schema to expose
  responsibilities (follow-up).
- These events are sent as interactive messages, so that a revoked right
  reaches clients quickly.
- Payloads include past, current and future responsibilities. No event is
  sent when a responsibility starts or ends by the mere passing of time:
  clients must evaluate the dates themselves, in particular before granting
  access.

## Command line

All commands go through a `ResponsibilityService` (and the lookup services),
never through the DAO directly, so that the Airflow DAG consumer and
CRISalid-labo can reuse the same services.

Persons and organisations are identified either by uid
(`--person-uid`, `--organization-uid`) or by an identifier given as
`type:value` (`--person-identifier`: `local`, `eppn`, `orcid`, `idref`,
`idhals`...; `--organization-identifier`: `local`, `nns`, `uai`, `siret`,
`ror`...). Separate options are needed because uids already contain `-`
(`local-U123`). Names are not accepted as references (ambiguous); the lookup
commands serve to find the uid. An identifier that matches no node, or
several, is an error.

`delete` is for mistakes only; a mandate that ends is closed with
`update --end`, which keeps the history.

Indicative commands (names to settle in the design):

```text
responsibilities create  (--person-uid UID | --person-identifier TYPE:VALUE)
                         (--organization-uid UID | --organization-identifier TYPE:VALUE)
                         --position CODE     # P10 or P10/VP_RECHERCHE
                         [--start DATE] [--end DATE] [--label LANG:TEXT]...
responsibilities update  UID [--position CODE] [--start DATE|--clear-start]
                         [--end DATE|--clear-end] [--label LANG:TEXT]...
                         [--remove-label LANG]
responsibilities delete  UID
responsibilities show    UID
responsibilities list    [--person-uid UID | --person-identifier TYPE:VALUE]
                         [--organization-uid UID | --organization-identifier TYPE:VALUE]
                         [--organization-type LABEL] [--position CODE]
                         [--generic-code CODE]   # includes its local positions
                         [--category organizational|access_control]
                         [--current | --at DATE] [--json]
responsibilities positions list     # codes and labels, as they are in the graph
responsibilities positions refresh  # apply the configuration to the graph

people find      --name TEXT | --identifier TYPE:VALUE   [--json]
structures find  --name TEXT | --acronym TEXT | --identifier TYPE:VALUE
                 [--type LABEL] [--json]
```

Examples of convenience listings:

- responsibilities of a person:
  `list --person-identifier orcid:0000-0002-1825-0097`;
- all current laboratory directors:
  `list --organization-type ResearchUnit --generic-code D30 --current`;
- responsibilities in one unit: `list --organization-identifier local:U123`.

Output: a readable table by default, `--json` for scripting.

Lookup: persons are searched with the existing full-text index on
`display_name`. Organisation units are searched without a new index: by
case-insensitive substring of their long and short labels (`--name`), by
acronym (short label, `--acronym`), or by code or identifier
(`--identifier`, e.g. `local:U082`, `nns:...`).

## Constraints
- Follow AGENTS.md: CLI → service → DAO, Neo4j accessed only through DAOs,
  async Cypher in `app/graph/neo4j/queries`, new constraints and indexes in
  `Neo4jSetup`, pylint must not regress.
- History: every responsibility has its own period; nothing is overwritten
  when a mandate ends, a new responsibility is created for the next one.
- No business rule on overlaps or cardinalities. Only sanity checks: the
  position code exists and applies to the organisation kind, the person and
  the organisation exist and are internal, `start_date <= end_date` when both are given.
- Responsibilities are not owned by the person or structure messages: updating
  or resaving a person or a structure (which rewrites its `MEMBER_OF` and
  `EMPLOYED_AT` edges) must leave its responsibilities untouched.
- Deleting a person or an organisation unit deletes its responsibilities. IKG
  has no such deletion today (merges only remove external persons): the rule
  binds any deletion added later.
- Later sources (LDAP / CSV through Airflow, CRISalid-labo) must be able to
  upsert responsibilities idempotently. Since uids are always UUIDs, they
  will match existing responsibilities by content within their `source`; the
  matching rule is designed with those imports.
- All examples and fixtures are synthetic.

## Known gaps in IKG today
- No responsibility model, position list, query or constraint.
- `create_membership.cypher` and `create_employment.cypher` store no dates,
  although the `Membership` and `Employment` models carry them. Coverage
  cannot tell past members or employees from current ones until they do.
- No lookup command for persons or structures.
- Person and organisation events carry no responsibilities.
- `Position` (`app/models/positions.py`) is a hardcoded HCERES list of
  statutory corps for employments: it must not be confused with
  responsibility positions.

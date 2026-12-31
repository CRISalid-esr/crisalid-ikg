MATCH (person:Person {uid: $person_uid})
RETURN
  person,
  [(person)-[:HAS_IDENTIFIER]->(id:AgentIdentifier) | id] AS identifiers,
  [(person)-[:HAS_NAME]->(pn:PersonName) | {
    first_names: [(pn)-[:HAS_FIRST_NAME]->(fn:Literal {type: 'person_first_name'})
      | {value: fn.value, language: fn.language}],
    last_names:  [(pn)-[:HAS_LAST_NAME]->(ln:Literal {type: 'person_last_name'})
      | {value: ln.value, language: ln.language}]
  }] AS names,
  [(person)-[mb:MEMBER_OF]->(rs:ResearchUnit|SupportUnit|AdministrativeUnit|InstitutionSubdivision|DoctoralSchool|TeachingUnit|Team)
    | {research_unit: rs, membership: mb}] AS memberships,
  [(person)-[emp:EMPLOYED_AT]->(inst:Institution)
    | {institution: inst, position: emp}] AS employments

MATCH (p:Person {uid: $person_uid})
MATCH (o:OrganizationUnit {uid: $organization_uid})
MATCH (position:ResponsibilityPosition {code: $position_code})
WITH p, o, position, datetime() AS now
CREATE (r:Involvement:Responsibility {
  uid: $uid,
  source: $source,
  start_date: $start_date,
  end_date: $end_date,
  created_at: now,
  updated_at: now
})
CREATE (p)-[:HAS_RESPONSIBILITY]->(r)
CREATE (r)-[:HAS_TARGET]->(o)
CREATE (r)-[:HAS_POSITION]->(position)
FOREACH (label IN $labels |
  MERGE (l:Literal {value: label.value, language: label.language, type: 'responsibility_label'})
  MERGE (r)-[:HAS_LABEL]->(l)
)
RETURN r.uid AS uid

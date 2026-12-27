// The person, the organisation, the source and the creation date never change
MATCH (r:Responsibility {uid: $uid})-[old_position:HAS_POSITION]->(:ResponsibilityPosition)
MATCH (position:ResponsibilityPosition {code: $position_code})
SET r.start_date = $start_date,
    r.end_date = $end_date,
    r.updated_at = datetime()
DELETE old_position
CREATE (r)-[:HAS_POSITION]->(position)
WITH r
OPTIONAL MATCH (r)-[old_label:HAS_LABEL]->(:Literal)
WITH r, collect(old_label) AS old_labels
FOREACH (rel IN old_labels | DELETE rel)
FOREACH (label IN $labels |
  MERGE (l:Literal {value: label.value, language: label.language, type: 'responsibility_label'})
  CREATE (r)-[:HAS_LABEL]->(l)
)
RETURN r.uid AS uid

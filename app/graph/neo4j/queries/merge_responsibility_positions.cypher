// Create missing positions and align the labels of all given ones; literals are never deleted
UNWIND $positions AS position
MERGE (p:ResponsibilityPosition {code: position.code})
ON CREATE SET p.generic_code = position.generic_code,
              p.local_code = position.local_code,
              p.category = position.category
WITH p, position
OPTIONAL MATCH (p)-[obsolete:HAS_LABEL]->(l:Literal)
WHERE none(label IN position.labels WHERE label.value = l.value AND label.language = l.language)
WITH p, position, collect(obsolete) AS obsolete_relationships
FOREACH (rel IN obsolete_relationships | DELETE rel)
FOREACH (label IN position.labels |
  MERGE (new:Literal {value: label.value, language: label.language, type: 'responsibility_position_label'})
  MERGE (p)-[:HAS_LABEL]->(new)
)

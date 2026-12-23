// Projects and parts, merged by uid; the kind is held by the WorkPackage / Task labels
UNWIND $nodes AS node
MERGE (p:Project {uid: node.uid})
SET p.acronym = node.acronym,
    p.code = node.code,
    p.status = node.status,
    p.start_date = CASE WHEN node.start_date IS NOT NULL THEN date(node.start_date) ELSE null END,
    p.end_date = CASE WHEN node.end_date IS NOT NULL THEN date(node.end_date) ELSE null END
REMOVE p:WorkPackage:Task
FOREACH (_ IN CASE WHEN node.kind = 'work_package' THEN [1] ELSE [] END | SET p:WorkPackage)
FOREACH (_ IN CASE WHEN node.kind = 'task' THEN [1] ELSE [] END | SET p:Task)
WITH p, node
FOREACH (name IN node.names |
  MERGE (l:Literal:Embeddable {value: name.value, language: name.language, type: 'project_name'})
  ON CREATE SET l.embedding_status = 'pending'
  MERGE (p)-[:HAS_NAME]->(l)
)
FOREACH (description IN node.descriptions |
  MERGE (t:TextLiteral:Embeddable {key: description.key, type: 'project_description'})
  ON CREATE SET t.value = description.value,
                t.language = description.language,
                t.embedding_status = 'pending'
  MERGE (p)-[:HAS_DESCRIPTION {type: description.kind}]->(t)
)
FOREACH (identifier IN node.identifiers |
  MERGE (i:ProjectIdentifier {type: identifier.type, value: identifier.value})
  MERGE (p)-[:HAS_IDENTIFIER]->(i)
)

UNWIND $parts AS part
MATCH (child:Project {uid: part.uid})
MATCH (parent:Project {uid: part.parent_uid})
MERGE (child)-[:IS_PART_OF]->(parent)

CALL db.index.fulltext.queryNodes('person_fulltext_name', $query) YIELD node, score
WHERE NOT coalesce(node.external, false)
RETURN node.uid AS uid
ORDER BY score DESC, node.display_name, uid

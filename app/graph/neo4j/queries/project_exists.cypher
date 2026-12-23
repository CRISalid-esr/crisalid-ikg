MATCH (p:Project {uid: $project_uid})
RETURN p.uid AS uid

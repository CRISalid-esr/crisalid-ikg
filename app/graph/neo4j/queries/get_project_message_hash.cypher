MATCH (p:Project {uid: $project_uid})
RETURN p.message_hash AS message_hash

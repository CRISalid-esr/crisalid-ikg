MATCH (p:Project {uid: $project_uid})
SET p.message_hash = $message_hash

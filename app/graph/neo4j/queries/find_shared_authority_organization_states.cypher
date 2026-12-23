MATCH (o:AuthorityOrganizationState)
WHERE o.identifier_signature = $empty_signature
   OR o.identifier_signature STARTS WITH $set_aside_prefix
RETURN o.uid AS uid,
       o.normalized_name AS normalized_name,
       o.display_names AS display_names,
       o.identifier_signature STARTS WITH $set_aside_prefix AS set_aside
ORDER BY uid;

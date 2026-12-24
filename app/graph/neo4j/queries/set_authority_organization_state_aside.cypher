MATCH (o:AuthorityOrganizationState {uid: $uid})
SET o.normalized_name = null,
    o.identifier_signature = $set_aside_prefix + o.uid
RETURN o.uid AS uid;

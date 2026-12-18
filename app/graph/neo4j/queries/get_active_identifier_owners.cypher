// Persons other than $person_uid holding one of the given (type, value) identifiers
// through an active (non canceled) HAS_IDENTIFIER relationship.
UNWIND $identifiers AS identifier
MATCH (owner:Person)-[r:HAS_IDENTIFIER]->(:AgentIdentifier {type: identifier.type, value: identifier.value})
WHERE coalesce(r.canceled, false) = false
  AND owner.uid <> $person_uid
RETURN DISTINCT identifier.type AS type,
       identifier.value AS value,
       owner.uid AS owner_uid,
       coalesce(owner.external, false) AS external

// Writing a property takes a write lock, held until the end of the transaction
MATCH (p:Person {uid: $person_uid})
SET p._lock = true
REMOVE p._lock

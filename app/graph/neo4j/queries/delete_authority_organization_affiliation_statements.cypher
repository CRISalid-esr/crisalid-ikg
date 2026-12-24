MATCH (:AuthorityOrganization {uid: $uid})<-[r:HAS_AFFILIATION_STATEMENT]-(:Contribution)
DELETE r
RETURN count(r) AS deleted;

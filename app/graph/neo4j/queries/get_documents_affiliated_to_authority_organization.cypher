MATCH (:AuthorityOrganization {uid: $uid})<-[:HAS_AFFILIATION_STATEMENT]-(c:Contribution)
      <-[:HAS_CONTRIBUTION]-(d:Document)
RETURN count(DISTINCT c) AS contribution_count,
       collect(DISTINCT d.uid) AS document_uids;

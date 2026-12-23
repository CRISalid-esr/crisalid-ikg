// Project contributions, merged by uid, attached to their project or part
// and to the funding they were recorded on
UNWIND $contributions AS contribution
MATCH (target:Project {uid: contribution.target_uid})
MERGE (c:Contribution:ProjectContribution {uid: contribution.uid})
SET c.role = contribution.role,
    c.start_date = CASE WHEN contribution.start_date IS NOT NULL
                        THEN date(contribution.start_date) ELSE null END,
    c.end_date = CASE WHEN contribution.end_date IS NOT NULL
                      THEN date(contribution.end_date) ELSE null END
MERGE (c)-[:HAS_TARGET]->(target)
WITH c, contribution
OPTIONAL MATCH (f:Funding {uid: contribution.funding_uid})
FOREACH (_ IN CASE WHEN f IS NOT NULL THEN [1] ELSE [] END | MERGE (c)-[:ASSOCIATED_TO]->(f))

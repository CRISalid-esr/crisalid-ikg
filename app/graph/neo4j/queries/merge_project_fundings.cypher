// Fundings and their applications, merged by uid
UNWIND $fundings AS funding
MATCH (p:Project {uid: funding.node_uid})
MERGE (f:Funding {uid: funding.uid})
SET f.status = funding.status,
    f.start_date = CASE WHEN funding.start_date IS NOT NULL THEN date(funding.start_date) ELSE null END,
    f.end_date = CASE WHEN funding.end_date IS NOT NULL THEN date(funding.end_date) ELSE null END,
    f.monetary_amount_value = CASE WHEN funding.monetary_amount_value IS NOT NULL
                                   THEN toFloat(funding.monetary_amount_value) ELSE null END,
    f.monetary_amount_currency = funding.monetary_amount_currency
MERGE (p)-[:FUNDED_BY]->(f)
FOREACH (identifier IN funding.identifiers |
  MERGE (i:FundingIdentifier {type: identifier.type, value: identifier.value})
  MERGE (f)-[:HAS_IDENTIFIER]->(i)
)
MERGE (a:FundingApplication {uid: funding.application.uid})
SET a.status = funding.application.status
MERGE (a)-[:REQUESTS]->(f)

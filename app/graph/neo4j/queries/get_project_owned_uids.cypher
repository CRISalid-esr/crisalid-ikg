MATCH (project:Project {uid: $project_uid})
OPTIONAL MATCH (part:Project)-[:IS_PART_OF*1..]->(project)
WITH project, [project] + collect(DISTINCT part) AS nodes
UNWIND nodes AS node
OPTIONAL MATCH (contribution:ProjectContribution)-[:HAS_TARGET]->(node)
OPTIONAL MATCH (node)-[:FUNDED_BY]->(funding:Funding)
OPTIONAL MATCH (application:FundingApplication)-[:REQUESTS]->(funding)
RETURN [n IN collect(DISTINCT node) | n.uid] AS project_uids,
       [c IN collect(DISTINCT contribution) | c.uid] AS contribution_uids,
       [f IN collect(DISTINCT funding) | f.uid] AS funding_uids,
       [a IN collect(DISTINCT application) | a.uid] AS application_uids

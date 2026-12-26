MATCH (p:ResponsibilityPosition)
RETURN p.generic_code AS generic_code,
       p.local_code AS local_code,
       [(p)-[:HAS_LABEL]->(l:Literal) | l {.value, .language}] AS labels
ORDER BY p.code

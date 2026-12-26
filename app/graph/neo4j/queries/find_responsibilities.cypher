// All parameters are optional criteria; both ends are required
MATCH (p:Person)-[:HAS_RESPONSIBILITY]->(r:Responsibility)-[:HAS_TARGET]->(o:OrganizationUnit)
MATCH (r)-[:HAS_POSITION]->(position:ResponsibilityPosition)
WHERE ($uid IS NULL OR r.uid = $uid)
  AND ($person_uid IS NULL OR p.uid = $person_uid)
  AND ($organization_uid IS NULL OR o.uid = $organization_uid)
  AND ($organization_label IS NULL OR $organization_label IN labels(o))
  AND ($position_code IS NULL OR position.code = $position_code)
  AND ($generic_code IS NULL OR position.generic_code = $generic_code)
  AND ($category IS NULL OR position.category = $category)
  AND ($at IS NULL OR (
    (r.start_date IS NULL OR r.start_date <= $at) AND (r.end_date IS NULL OR $at <= r.end_date)))
RETURN r {.uid, .source, .start_date, .end_date, .created_at, .updated_at} AS responsibility,
       p {.uid, .display_name} AS person,
       o {.uid, .generic_type,
          long_labels: [(o)-[:HAS_LONG_LABEL]->(l:Literal) | l {.value, .language}],
          short_labels: [(o)-[:HAS_SHORT_LABEL]->(l:Literal) | l {.value, .language}]
       } AS organization,
       position {.generic_code, .local_code,
          labels: [(position)-[:HAS_LABEL]->(l:Literal) | l {.value, .language}]
       } AS position,
       [(r)-[:HAS_LABEL]->(l:Literal) | l {.value, .language}] AS labels
ORDER BY o.uid, position.code, r.start_date, p.uid, r.uid

// name: part of a long or short label; acronym: whole short label; case is ignored
MATCH (o:OrganizationUnit)-[rel:HAS_LONG_LABEL|HAS_SHORT_LABEL]->(l:Literal)
WHERE ($label IS NULL OR $label IN labels(o))
  AND (($name IS NOT NULL AND toLower(l.value) CONTAINS toLower($name))
    OR ($acronym IS NOT NULL AND type(rel) = 'HAS_SHORT_LABEL' AND toLower(l.value) = toLower($acronym)))
RETURN DISTINCT o.uid AS uid
ORDER BY uid

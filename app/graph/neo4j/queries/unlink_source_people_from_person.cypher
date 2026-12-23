// Nothing is unlinked, moved or deleted when the new person does not exist
MATCH (new:Person {uid: $person_to_preserve_uid})
UNWIND $source_person_uids AS source_person_uid
MATCH (:SourcePerson {uid: source_person_uid})<-[rel:RECORDED_BY]-(old:Person {external: true})
WHERE old.uid <> new.uid
DELETE rel
// Each old person is evaluated once, after all its RECORDED_BY edges concerned are removed
WITH new, collect(DISTINCT old) AS old_people
UNWIND old_people AS old

// Project links only come from Oscar source people: move them once none records the old person
CALL {
    WITH new, old
    WITH new, old
    WHERE NOT EXISTS { (old)-[:RECORDED_BY]->(:SourcePerson {source: 'oscar'}) }
    CALL {
        WITH new, old
        MATCH (old)-[hc:HAS_CONTRIBUTION]->(contribution:ProjectContribution)
        MERGE (new)-[:HAS_CONTRIBUTION]->(contribution)
        DELETE hc
    }
    CALL {
        WITH new, old
        MATCH (old)-[ri:IS_REQUESTER_IN]->(application:FundingApplication)
        MERGE (new)-[:IS_REQUESTER_IN {position: ri.position}]->(application)
        DELETE ri
    }
}

// Delete the old person with its document contributions once no source person records it
CALL {
    WITH old
    WITH old
    WHERE NOT EXISTS { (old)-[:RECORDED_BY]->(:SourcePerson) }
    CALL {
        WITH old
        MATCH (old)-[:HAS_CONTRIBUTION]->(contribution:Contribution)
        WHERE NOT contribution:ProjectContribution
        DETACH DELETE contribution
    }
    DETACH DELETE old
}

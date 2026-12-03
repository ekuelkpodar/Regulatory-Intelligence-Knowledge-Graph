// Neo4j import for the seed layer. NOT verified against a live Neo4j instance.
// Copy data/nodes.csv and data/edges.csv into the configured import directory first.
// Generic Entity nodes and ASSERTION relationships keep the predicate, scope and review
// status as properties, so no unqualified APPLIES_TO-style edge is materialized.

CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (n:Entity) REQUIRE n.id IS UNIQUE;

LOAD CSV WITH HEADERS FROM 'file:///nodes.csv' AS row
MERGE (n:Entity {id: row.id})
SET n.type = row.type, n.label = row.label, n.properties = row.properties;

LOAD CSV WITH HEADERS FROM 'file:///edges.csv' AS row
MATCH (s:Entity {id: row.source})
MATCH (t:Entity {id: row.target})
MERGE (s)-[r:ASSERTION {id: row.id}]->(t)
SET r.predicate = row.predicate, r.scope = row.scope,
    r.review_status = row.review_status, r.basis = row.basis;

// Example: what is an industry category potentially subject to?
MATCH (i:Entity {type: 'Industry', label: 'Medical devices'})-[r:ASSERTION {predicate: 'POTENTIALLY_SUBJECT_TO'}]->(inst)
RETURN inst.label, r.scope, r.review_status;

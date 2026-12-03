// Load the canonical property-graph export (python -m regkg export-graph --out <dir>).
// Copy nodes.csv and edges.csv to the Neo4j import directory first.
// Run once against Neo4j 5 community (2026-12-03, scripts/neo4j_check.sh): node and relationship
// counts matched the CSV files. Not tested on other versions or on large graphs.
// It loads approved content only. unapproved_*.csv are deliberately not loaded here.
// Dates on HAS_VERSION are observation dates, not effective dates.

CREATE CONSTRAINT regkg_canonical_id IF NOT EXISTS FOR (n:Canonical) REQUIRE n.id IS UNIQUE;

LOAD CSV WITH HEADERS FROM 'file:///nodes.csv' AS row
MERGE (n:Canonical {id: row.id})
SET n.label = row.label, n.name = row.name, n.properties = row.properties;

MATCH (n:Canonical {label: 'Part'}) SET n:Part;
MATCH (n:Canonical {label: 'Section'}) SET n:Section;
MATCH (n:Canonical {label: 'ProvisionVersion'}) SET n:ProvisionVersion;
MATCH (n:Canonical {label: 'ChangeEvent'}) SET n:ChangeEvent;
MATCH (n:Canonical {label: 'Assertion'}) SET n:Assertion;
MATCH (n:Canonical {label: 'FrDocument'}) SET n:FrDocument;

LOAD CSV WITH HEADERS FROM 'file:///edges.csv' AS row
WITH row WHERE row.type = 'PART_OF'
MATCH (a:Canonical {id: row.source}), (b:Canonical {id: row.target})
MERGE (a)-[:PART_OF]->(b);

LOAD CSV WITH HEADERS FROM 'file:///edges.csv' AS row
WITH row WHERE row.type = 'HAS_VERSION'
MATCH (a:Canonical {id: row.source}), (b:Canonical {id: row.target})
MERGE (a)-[r:HAS_VERSION]->(b) SET r.properties = row.properties;

LOAD CSV WITH HEADERS FROM 'file:///edges.csv' AS row
WITH row WHERE row.type = 'CHANGE_REPORTED_FOR'
MATCH (a:Canonical {id: row.source}), (b:Canonical {id: row.target})
MERGE (a)-[:CHANGE_REPORTED_FOR]->(b);

LOAD CSV WITH HEADERS FROM 'file:///edges.csv' AS row
WITH row WHERE row.type = 'ASSERTION_SUBJECT'
MATCH (a:Canonical {id: row.source}), (b:Canonical {id: row.target})
MERGE (a)-[r:ASSERTION_SUBJECT]->(b) SET r.properties = row.properties;

LOAD CSV WITH HEADERS FROM 'file:///edges.csv' AS row
WITH row WHERE row.type = 'GROUNDED_IN'
MATCH (a:Canonical {id: row.source}), (b:Canonical {id: row.target})
MERGE (a)-[r:GROUNDED_IN]->(b) SET r.properties = row.properties;

LOAD CSV WITH HEADERS FROM 'file:///edges.csv' AS row
WITH row WHERE row.type = 'SUPERSEDES_ASSERTION'
MATCH (a:Canonical {id: row.source}), (b:Canonical {id: row.target})
MERGE (a)-[:SUPERSEDES_ASSERTION]->(b);

LOAD CSV WITH HEADERS FROM 'file:///edges.csv' AS row
WITH row WHERE row.type = 'CITES'
MATCH (a:Canonical {id: row.source}), (b:Canonical {id: row.target})
MERGE (a)-[r:CITES]->(b) SET r.properties = row.properties;

// Claims about an amending document (approved only): the document quoted and the provision amended.
LOAD CSV WITH HEADERS FROM 'file:///edges.csv' AS row
WITH row WHERE row.type = 'QUOTES_DOCUMENT'
MATCH (a:Canonical {id: row.source}), (b:Canonical {id: row.target})
MERGE (a)-[r:QUOTES_DOCUMENT {properties: row.properties}]->(b);

LOAD CSV WITH HEADERS FROM 'file:///edges.csv' AS row
WITH row WHERE row.type = 'ASSERTION_OBJECT'
MATCH (a:Canonical {id: row.source}), (b:Canonical {id: row.target})
MERGE (a)-[r:ASSERTION_OBJECT]->(b) SET r.properties = row.properties;

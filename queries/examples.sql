-- Sample queries for data/regulatory_kg.sqlite (seed layer).
-- Results express potential applicability only; they are not legal determinations.

-- 1. Instruments an industry category is potentially subject to, with scope and review status.
SELECT i.label AS industry, inst.label AS instrument, e.scope, e.review_status
FROM edges e
JOIN nodes i ON i.id = e.source
JOIN nodes inst ON inst.id = e.target
WHERE e.predicate = 'POTENTIALLY_SUBJECT_TO' AND i.label = 'Healthcare';

-- 2. Instruments per authority.
SELECT a.label AS authority, COUNT(*) AS instruments
FROM edges e JOIN nodes a ON a.id = e.source
WHERE e.predicate = 'OVERSEES_OR_PUBLISHES'
GROUP BY a.label ORDER BY instruments DESC, a.label;

-- 3. Instruments shared by more than one industry category (cross-sector overlap).
SELECT inst.label AS instrument, COUNT(DISTINCT e.source) AS industries
FROM edges e JOIN nodes inst ON inst.id = e.target
WHERE e.predicate = 'POTENTIALLY_SUBJECT_TO'
GROUP BY inst.label HAVING industries > 1;

-- 4. Analyst-inferred risk themes by number of associated instruments.
SELECT r.label AS risk, COUNT(*) AS instruments
FROM edges e JOIN nodes r ON r.id = e.target
WHERE e.predicate = 'ADDRESSES_RISK'
GROUP BY r.label ORDER BY instruments DESC, r.label;

-- 5. Review-status distribution over the flattened mapping table.
SELECT review_status, COUNT(*) FROM industry_obligations GROUP BY review_status;

-- 6. Integrity: edges whose endpoints are missing (expect zero rows).
SELECT e.id FROM edges e
LEFT JOIN nodes s ON s.id = e.source LEFT JOIN nodes t ON t.id = e.target
WHERE s.id IS NULL OR t.id IS NULL;

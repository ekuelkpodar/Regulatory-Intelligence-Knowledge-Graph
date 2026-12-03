#!/usr/bin/env bash
# Load a property-graph export into a throwaway local Neo4j container and compare counts with the CSV.
#
#   scripts/neo4j_check.sh var/corpus/graph
#
# Needs Docker and the neo4j:5-community image. Starts a container with authentication off, bound to
# no host port, and removes it afterwards. Local verification only; not a deployment.
set -euo pipefail
GRAPH_DIR="${1:?usage: scripts/neo4j_check.sh <dir written by: python -m regkg export-graph>}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAME="regkg-neo4j-check-$$"
IMPORT="$(mktemp -d)"
trap 'docker rm -f "$NAME" >/dev/null 2>&1 || true; rm -rf "$IMPORT"' EXIT

cp "$GRAPH_DIR/nodes.csv" "$GRAPH_DIR/edges.csv" "$IMPORT/"      # approved content only
chmod -R a+rwX "$IMPORT"
docker run -d --name "$NAME" -e NEO4J_AUTH=none -v "$IMPORT:/var/lib/neo4j/import" neo4j:5-community >/dev/null
for _ in $(seq 1 60); do
  docker logs "$NAME" 2>&1 | grep -q "Started\." && break
  sleep 3
done
docker logs "$NAME" 2>&1 | grep -q "Started\." || { echo "Neo4j did not start" >&2; exit 1; }
docker cp "$ROOT/queries/neo4j_canonical.cypher" "$NAME:/tmp/load.cypher"
docker exec "$NAME" cypher-shell -f /tmp/load.cypher >/dev/null

NODES="$(docker exec "$NAME" cypher-shell --format plain 'MATCH (n:Canonical) WITH n.label AS l, count(*) AS k RETURN l + "=" + toString(k) AS c ORDER BY c;' | tail -n +2 | tr -d '"' | sort | tr '\n' ' ')"
EDGES="$(docker exec "$NAME" cypher-shell --format plain 'MATCH ()-[r]->() WITH type(r) AS t, count(*) AS k RETURN t + "=" + toString(k) AS c ORDER BY c;' | tail -n +2 | tr -d '"' | sort | tr '\n' ' ')"
EXPECTED="$(python3 - "$GRAPH_DIR" <<'PY'
import collections, csv, sys
d = sys.argv[1]
n = collections.Counter(r["label"] for r in csv.DictReader(open(f"{d}/nodes.csv", encoding="utf-8", newline="")))
e = collections.Counter(r["type"] for r in csv.DictReader(open(f"{d}/edges.csv", encoding="utf-8", newline="")))
print(" ".join(sorted(f"{k}={v}" for k, v in n.items())) + " |" + " " + " ".join(sorted(f"{k}={v}" for k, v in e.items())))
PY
)"
ACTUAL="$(echo "$NODES" | sed 's/ $//') | $(echo "$EDGES" | sed 's/ $//')"
echo "csv:   $EXPECTED"
echo "neo4j: $ACTUAL"
[ "$EXPECTED" = "$ACTUAL" ] && echo "MATCH" || { echo "MISMATCH" >&2; exit 1; }

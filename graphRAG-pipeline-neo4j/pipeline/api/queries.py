"""Findings read from the graph as data (the agent tools in retrievals/findings.py return prompt text)."""
from typing import Optional

_FILTER = """
MATCH (f:Finding)
WHERE ($prefix IS NULL OR f.file STARTS WITH $prefix)
  AND ($file IS NULL OR f.file = $file)
  AND ($severity IS NULL OR f.severity = $severity)
  AND ($kind IS NULL OR f.kind = $kind)
  AND ($status = 'all' OR f.status = $status)
"""

COUNT_QUERY = _FILTER + "RETURN count(f) AS total"

PAGE_QUERY = _FILTER + """
RETURN f {.id, .severity, .kind, .category, .cwe, .confidence, .file, .symbol, .start_line, .end_line,
          .detector, .status, .title, .fix} AS finding
ORDER BY CASE f.severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 WHEN 'low' THEN 3 ELSE 4 END,
         f.file, f.start_line, f.id
SKIP $offset LIMIT $limit
"""

DETAIL_QUERY = """
MATCH (f:Finding {id: $id})
OPTIONAL MATCH (f)-[:FOUND_IN]->(c:Chunk)
RETURN f {.id, .severity, .kind, .category, .cwe, .confidence, .file, .symbol, .start_line, .end_line,
          .detector, .status, .title, .fix, .explanation, .scenario, .evidence, .dismissed_reason} AS finding,
       c.text AS code
LIMIT 1
"""


def find(graph, source: Optional[str], file: Optional[str], severity: Optional[str], kind: Optional[str],
         status: str, limit: int, offset: int) -> dict:
    params = {
        # The trailing slash keeps "owner/repo" from also matching "owner/repo-two".
        "prefix": f"{source.strip('/')}/" if source else None,
        "file": file, "severity": severity, "kind": kind, "status": status,
    }
    total = graph.query(COUNT_QUERY, params)[0]["total"]
    rows = graph.query(PAGE_QUERY, {**params, "limit": limit, "offset": offset})
    return {"total": total, "items": [row["finding"] for row in rows]}


def detail(graph, finding_id: str) -> Optional[dict]:
    rows = graph.query(DETAIL_QUERY, {"id": finding_id})
    if not rows:
        return None
    finding = {k: v for k, v in rows[0]["finding"].items() if v is not None}
    return {**finding, "code": rows[0]["code"]}

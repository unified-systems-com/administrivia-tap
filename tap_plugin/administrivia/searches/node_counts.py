"""Live node counts across every node type, as `module` Search runners (`req-administrivia-v0-landing-node-counts`).

WORKAROUND(unified-systems-com/tap#1418): Gryphon rejects an aggregate over an unlabelled node scan
(`MATCH (n) RETURN n.entity_type AS t, COUNT(n) AS c` fails with "An aggregate over a node-only scan
needs a labelled node"), and spelling one labelled query per type would hardcode the type list. The
owner chose a module runner over building the capability first (owner ruling 2026-11-29, cares-config
Q27; req-grid-search-canonical-read-2). When tap#1418 lands, both Searches become Gryphon and this
module is deleted.

The read is the one Gryphon's own labelless scan makes (`tap_grid.gryphon.executor`, the spine-only
branch): the spine relation from `tap_grid.gryphon.read_scope` under `DEFAULT_SCOPE` (live rows only,
req-grid-search-canonical-read-5), restricted to the registered node types (`edge` excluded), on the
caller's `db_alias`. It writes nothing. `layer` is accepted and has no effect: the result is rows only.

A type with no live entity has no row. That is the GROUP BY itself, not a display filter: the
landing page shows only types that have entities (owner ruling 2026-11-29, cares-config Q27, (e)).
"""

from __future__ import annotations

from typing import Any

from django.db.models import Count

from tap_grid.gryphon import read_scope
from tap_grid.models import Search
from tap_grid.registry import list_entity_types

# `edge` is a registered BaseModel type but not a node: the labelless scan excludes it the same way.
_EDGE_TYPE = "edge"


def _node_types() -> list[str]:
    return [entity_type for entity_type in list_entity_types() if entity_type != _EDGE_TYPE]


def _counts_by_type(db_alias: str) -> list[dict[str, Any]]:
    """`[{entity_type, nodes}]`, live nodes per node type that has at least one, largest first, ties by name."""
    grouped = (
        read_scope.node_relation(read_scope.DEFAULT_SCOPE, None, db_alias=db_alias)
        .filter(entity_type__in=_node_types())
        .values("entity_type")
        .annotate(nodes=Count("pk"))
        .order_by("-nodes", "entity_type")
    )
    return [{"entity_type": row["entity_type"], "nodes": int(row["nodes"])} for row in grouped]


def _envelope(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {"nodes": [], "edges": [], "rows": rows, "info": {"row_count": len(rows)}, "warnings": []}


def node_type_counts(search: Search, inputs: dict[str, Any], *, db_alias: str, layer: str = "full") -> dict[str, Any]:
    """One row per node type with live entities: `entity_type`, `nodes`. Ordered by `nodes` descending, then type.

    req-administrivia-v0-landing-node-counts-1
    """
    return _envelope(_counts_by_type(db_alias))


def node_totals(search: Search, inputs: dict[str, Any], *, db_alias: str, layer: str = "full") -> dict[str, Any]:
    """Exactly one row: `nodes` (live nodes of every node type) and `node_types` (types with at least one).

    Computed from the same grouped read as `node_type_counts`, so the strip and the chart cannot disagree.

    req-administrivia-v0-landing-node-counts-2
    """
    rows = _counts_by_type(db_alias)
    return _envelope([{"nodes": sum(row["nodes"] for row in rows), "node_types": len(rows)}])

"""The /administrivia landing dashboard: its bundle, its node-count runners, and every panel rendering real data.

The bundle is imported for real (`grift_import`) and every panel is fetched through the real panel endpoint, so a
search the panel config does not match, a runner that is not registered, or a config the panel type rejects fails
here rather than on the page. Assertions are by PRESENCE (a figure, a row, a dataset entry), never by the absence
of an error marker.

Roster discipline: no sibling plugin is named. The grid these tests read is what the bundle itself writes (pages,
panels, searches, their batch and the USES_* edges between them), plus core-only nodes made here.

Spec: specs/spec-administrivia-v0.md req-administrivia-v0-landing-*.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import replace
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from tap_plugin.administrivia.searches.node_counts import node_totals, node_type_counts

from tap.pytest_harness import make_admin_client
from tap_grid.caller_context import get_caller_context, set_caller_context
from tap_grid.models import Search

pytestmark = pytest.mark.django_db(transaction=True, databases=["default", "search_readonly"])

_BUNDLE = Path(__file__).resolve().parents[1] / "grift" / "grid-landing.grift.json"
_PAGE_SLUG = "/administrivia"
# The v0.2.0 landing this release retires (req-administrivia-v0-landing-retired).
_RETIRED_NODES = {
    "019dd143-3e8f-73e4-b0fa-e77c78c39c18",  # search: All Grid Entities
    "019dd143-3e8f-73e4-b0fa-e77d65cd238d",  # search: All Grid Edges
    "019dd143-3e8f-73e4-b0fa-e77e9fc402ae",  # layout: Grid Overview
    "019dd143-3e8f-73e4-b0fa-e77fa29d8d65",  # panel: Grid Overview (the "show everything" graph)
    "019dd143-3e8f-73e4-b0fa-e7806fa99ee8",  # panel: All Entities (the nodes table)
}


def _doc() -> dict[str, Any]:
    return json.loads(_BUNDLE.read_text())  # type: ignore[no-any-return]


def _batch() -> dict[str, Any]:
    batches = _doc()["batches"]
    assert len(batches) == 1
    return batches[0]  # type: ignore[no-any-return]


def _nodes(entity_type: str) -> list[dict[str, Any]]:
    return [n for n in _batch()["nodes"] if n["entity"]["entity_type"] == entity_type]


def _import() -> None:
    from tap_grid.grift import grift_import

    result = grift_import(_doc())
    assert result.success, [str(e) for e in result.errors]


def _fresh_batch_scope() -> None:
    # Keep the harness's batch label (req-grid-service-batch-label-required); only the batch id is new.
    ctx = get_caller_context()
    assert ctx is not None
    set_caller_context(replace(ctx, batch_id=str(uuid.uuid4())))


def _client() -> Any:
    return make_admin_client(username=f"landing-{uuid.uuid4().hex[:8]}")


def _panel_html(client: Any, key: str) -> str:
    panel = next(n for n in _nodes("panel") if n["node"]["slug"] == f"administrivia-landing-{key}")
    response = client.get(f"/panel/{panel['node']['slug']}--{panel['entity']['entity_id']}/")
    assert response.status_code == 200
    return str(response.content.decode())


def _chart_option(html: str) -> dict[str, Any]:
    raw = re.search(r'data-tap-chart-option="([^"]*)"', html)
    assert raw, html[:2000]
    return json.loads(unescape(raw.group(1)))  # type: ignore[no-any-return]


def _chart_dataset(html: str) -> dict[str, Any]:
    return _chart_option(html)["dataset"]  # type: ignore[no-any-return]


class _ScriptBodies(HTMLParser):
    """Collect the text of every <script> element, as the browser's HTML parser reads it."""

    def __init__(self) -> None:
        super().__init__()
        self.bodies: list[str] = []
        self._inside = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script":
            self._inside = True
            self.bodies.append("")

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._inside = False

    def handle_data(self, data: str) -> None:
        if self._inside:
            self.bodies[-1] += data


def _script_bodies(html: str) -> list[str]:
    parser = _ScriptBodies()
    parser.feed(html)
    return parser.bodies


def _table_rows(html: str) -> list[dict[str, Any]]:
    """The embedded projection rows of a raw-mode table panel (the JSON payload script that carries `_url`)."""
    for raw in _script_bodies(html):
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        if isinstance(data, list) and data and isinstance(data[0], dict) and "field" not in data[0]:
            return data
    raise AssertionError("no row payload in the table fragment")


def _run(search: Search) -> dict[str, Any]:
    from tap_grid.search import execute_search

    return execute_search(search, inputs={})  # type: ignore[no-any-return]


def _module_search(runner: str) -> Search:
    return Search(
        name=runner,
        search_type="module",
        root="node",
        definition={"runner_key": f"tap_plugin.administrivia.searches.node_counts:{runner}"},
    )


# ---------------------------------------------------------------------------------------------------------------
# The bundle
# ---------------------------------------------------------------------------------------------------------------


class TestBundle:
    @pytest.mark.spec("req-administrivia-v0-landing-retired-1")
    def test_the_show_everything_graph_and_the_tables_are_gone(self) -> None:
        upserted = {n["entity"]["entity_id"] for n in _batch()["nodes"]}
        assert not upserted & _RETIRED_NODES
        views = {n["node"]["view"] for n in _nodes("panel")}
        assert "tap_viz/panels/graph_panel.html" not in views
        assert "layout" not in {n["entity"]["entity_type"] for n in _batch()["nodes"]}
        # Every table on the page is bound to a projection search, never the all-entities ORM scan.
        assert all(n["node"]["search_type"] != "orm" for n in _nodes("search"))

    @pytest.mark.spec("req-administrivia-v0-landing-retired-2")
    def test_the_retirement_is_declared_and_applied(self) -> None:
        from tap_grid.models import Entity

        deletes = _batch()["deletes"]
        assert {d["entity_id"] for d in deletes["nodes"]} == _RETIRED_NODES
        assert all(d["reason"] for d in deletes["nodes"] + deletes["edges"])
        # A retired id that is live on the grid is tombstoned by the import.
        _fresh_batch_scope()
        Search.objects.create(
            entity=Entity.objects.create(id="019dd143-3e8f-73e4-b0fa-e77c78c39c18", entity_type="search", name="All Grid Entities"),
            name="All Grid Entities",
            search_type="orm",
            root="node",
            definition={"filters": {}},
        )
        _import()
        assert Entity.objects.get(id="019dd143-3e8f-73e4-b0fa-e77c78c39c18").deleted_at is not None

    @pytest.mark.spec("req-administrivia-v0-landing-page-1")
    def test_every_slot_is_wired_and_every_edge_names_a_slot(self) -> None:
        (page,) = _nodes("page")
        assert page["node"]["slug"] == _PAGE_SLUG
        slots = {row["panel-id"] for col in page["node"]["layout"]["columns"].values() for row in col["rows"].values()}
        hotlinks = {
            e["edge"]["properties"]["hotlink"]["value"]
            for e in _batch()["edges"]
            if e["edge"]["edge_type"] == "USES_PANEL"
        }
        assert slots == hotlinks
        panel_ids = {n["entity"]["entity_id"] for n in _nodes("panel")}
        bound = {e["edge"]["from_entity_id"] for e in _batch()["edges"] if e["edge"]["edge_type"] == "USES_SEARCH"}
        # Every panel but the text notes reads a search.
        assert panel_ids - bound == {n["entity"]["entity_id"] for n in _nodes("panel") if n["node"]["view"].endswith("text_panel.html")}

    @pytest.mark.spec("req-administrivia-v0-landing-owner-rulings-1")
    def test_the_owner_numbers_are_in_the_bundle(self) -> None:
        searches = {n["node"]["name"]: n["node"] for n in _nodes("search")}
        panels = {n["node"]["slug"]: n["node"]["config"] for n in _nodes("panel")}
        assert searches["Administrivia — most-referenced nodes"]["definition"]["query"][-1] == "LIMIT 10"
        assert panels["administrivia-landing-shapes"]["default_page_size"] == 25
        for key in ("node-type-chart", "edge-type-chart"):
            config = panels[f"administrivia-landing-{key}"]
            assert "limit" not in config, "every type is drawn: no top-N on the bar charts"
        edge_types = searches["Administrivia — edges by type"]["definition"]["query"]
        assert not any(line.startswith("LIMIT") for line in edge_types)

    @pytest.mark.spec("req-administrivia-v0-landing-node-counts-3")
    def test_module_searches_name_the_missing_gryphon_capability(self) -> None:
        modules = [n["node"] for n in _nodes("search") if n["node"]["search_type"] == "module"]
        assert len(modules) == 2
        for search in modules:
            assert "unified-systems-com/tap#1418" in search["description"]
            assert "req-grid-search-canonical-read-3" in search["description"]


# ---------------------------------------------------------------------------------------------------------------
# The node-count runners (WORKAROUND(unified-systems-com/tap#1418))
# ---------------------------------------------------------------------------------------------------------------


class TestNodeCounts:
    @pytest.mark.spec("req-administrivia-v0-landing-node-counts-1")
    def test_counts_per_type_only_types_with_nodes_and_no_edges(self) -> None:
        _import()
        rows = _run(_module_search("node-type-counts"))["rows"]
        by_type = {r["entity_type"]: r["nodes"] for r in rows}
        assert by_type["panel"] == len(_nodes("panel"))
        assert by_type["search"] >= len(_nodes("search"))
        assert by_type["page"] >= 1
        assert "edge" not in by_type
        assert all(n > 0 for n in by_type.values()), "a type with no live node has no row"
        assert [r["nodes"] for r in rows] == sorted((r["nodes"] for r in rows), reverse=True)

    @pytest.mark.spec("req-administrivia-v0-landing-node-counts-1")
    def test_retired_nodes_are_not_counted(self) -> None:
        from tap_grid.services import delete_node

        _import()
        before = {r["entity_type"]: r["nodes"] for r in _run(_module_search("node-type-counts"))["rows"]}
        _fresh_batch_scope()
        victim = Search.objects.create(name="to retire", search_type="gryphon", root="node", definition={"query": "MATCH (n:page)"})
        assert {r["entity_type"]: r["nodes"] for r in _run(_module_search("node-type-counts"))["rows"]}["search"] == before["search"] + 1
        assert delete_node(str(victim.entity_id), reason="operator").success
        after = {r["entity_type"]: r["nodes"] for r in _run(_module_search("node-type-counts"))["rows"]}
        assert after["search"] == before["search"]

    @pytest.mark.spec("req-administrivia-v0-landing-node-counts-2")
    def test_totals_agree_with_the_per_type_rows(self) -> None:
        _import()
        per_type = _run(_module_search("node-type-counts"))["rows"]
        (total,) = _run(_module_search("node-totals"))["rows"]
        assert total == {"nodes": sum(r["nodes"] for r in per_type), "node_types": len(per_type)}

    def test_runners_are_registered_under_the_bundle_keys(self) -> None:
        from tap_grid.registry import get_search_runner

        for search in _nodes("search"):
            if search["node"]["search_type"] == "module":
                assert get_search_runner(search["node"]["definition"]["runner_key"]) in (node_type_counts, node_totals)


# ---------------------------------------------------------------------------------------------------------------
# The page as a browser asks for it: every panel through the real endpoint, with data
# ---------------------------------------------------------------------------------------------------------------


class TestRender:
    @pytest.mark.spec("req-administrivia-v0-landing-page-1")
    def test_the_page_routes_and_mounts_every_panel(self) -> None:
        _import()
        html = _client().get(_PAGE_SLUG).content.decode()
        for panel in _nodes("panel"):
            assert f"/panel/{panel['node']['slug']}--{panel['entity']['entity_id']}/" in html

    @pytest.mark.spec("req-administrivia-v0-landing-strip-1")
    def test_the_headline_strip_shows_figures(self) -> None:
        _import()
        client = _client()
        panel_count = len(_nodes("panel"))
        nodes_html = _panel_html(client, "nodes")
        assert "tap-statcard" in nodes_html and "Nodes" in nodes_html
        edges_html = _panel_html(client, "edges")
        assert re.search(r">\s*[1-9][\d,]*\s*<", edges_html), "edge total is a positive figure"
        batches_html = _panel_html(client, "batches")
        assert "closed" in batches_html
        last = _panel_html(client, "last-write")
        assert "data-tap-" in last or "<time" in last, "the age carries the instant for the browser"
        assert "plugins.administrivia" in last
        types_html = _panel_html(client, "node-types")
        assert "Node types" in types_html
        assert panel_count > 0

    @pytest.mark.spec("req-administrivia-v0-landing-distribution-1")
    def test_bar_charts_carry_every_type_with_entities(self) -> None:
        _import()
        client = _client()
        nodes = _chart_dataset(_panel_html(client, "node-type-chart"))
        assert nodes["dimensions"] == ["entity_type", "nodes"]
        names = [r["entity_type"] for r in nodes["source"]]
        assert {"page", "panel", "search", "batch"} <= set(names)
        assert all(r["nodes"] > 0 for r in nodes["source"])
        edges = _chart_dataset(_panel_html(client, "edge-type-chart"))
        assert {r["edge_type"] for r in edges["source"]} >= {"USES_PANEL", "USES_SEARCH"}
        assert all(r["edges"] > 0 for r in edges["source"])

    @pytest.mark.spec("req-administrivia-v0-landing-most-referenced-1")
    def test_most_referenced_rows_link_to_the_object_page(self) -> None:
        _import()
        html = _panel_html(_client(), "most-referenced")
        assert 'data-tap-table-mode="raw"' in html
        rows = _table_rows(html)
        assert 1 <= len(rows) <= 10
        assert [r["inbound"] for r in rows] == sorted((r["inbound"] for r in rows), reverse=True)
        for row in rows:
            assert row["_url"] == f"/object/{row['entity_type']}/node--{row['entity_id']}/"

    @pytest.mark.spec("req-administrivia-v0-landing-writers-1")
    def test_writers_stack_batches_by_source_and_status(self) -> None:
        _import()
        option = _chart_option(_panel_html(_client(), "writers"))
        sources = [r["source"] for r in option["dataset"]["source"]]
        assert "plugins.administrivia" in sources
        assert "closed" in [series["name"] for series in option["series"]]

    @pytest.mark.spec("req-administrivia-v0-landing-shapes-1")
    def test_relationship_shapes_are_rows_of_from_edge_to(self) -> None:
        _import()
        html = unescape(_panel_html(_client(), "shapes"))
        assert 'data-tap-table-mode="raw"' in html
        assert '"from_type": "page"' in html and '"edge_type": "USES_PANEL"' in html and '"to_type": "panel"' in html

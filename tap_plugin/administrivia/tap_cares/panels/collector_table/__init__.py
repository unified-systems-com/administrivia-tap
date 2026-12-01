"""CARES Collector Table panel — homepage view of registered collectors.

Renders the collectors table for the CARES homepage and handles the HTMX
Run / Self-test POSTs, one pair per run configuration, that trigger
`tap_cares.services.run_collection` with that configuration.

Spec: tap_cares/specs/spec-tap-cares-administrivia.md
  req-tap-cares-administrivia-collector-table
  req-tap-cares-administrivia-manual-run
  req-tap-cares-administrivia-htmx-trigger
tap_cares/specs/spec-tap-cares-run-configuration.md
  req-tap-cares-runconfig-web-3 (Run and Self-test per configuration)

Data loading is via the Django ORM in v0 because we aggregate the latest
CollectionJob per Collector (last status, last_run_at, last summary),
which is awkward to express in gryphon as of v0. Tracked as a future
gryphon-traversable query when the aggregation primitives land.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, ClassVar

from django.http import HttpResponse
from django.shortcuts import render
from tap_plugin.administrivia.tap_cares.run_configurations import (
    component_configurability,
    configuration_choices,
    create_url,
    start_run,
)
from tap_plugin.administrivia.tap_cares.run_view import run_fields

from tap_cares.exceptions import CollectorNotFoundError
from tap_cares.models import (
    CollectionJob,
    Collector,
)
from tap_cares.registry import get_collector

if TYPE_CHECKING:
    from django.http import HttpRequest

    from tap_web.models import Panel

logger = logging.getLogger(__name__)


def _scope_from_registry_key(registry_key: str) -> str:
    """Extract the scope half from a fully-qualified scope:key registry value."""
    if ":" not in registry_key:
        return ""
    return registry_key.split(":", 1)[0]


def _runner_available(registry_key: str) -> bool:
    """True if the collector_registry currently has a runner for this key."""
    try:
        get_collector(registry_key)
    except CollectorNotFoundError:
        return False
    return True


def _row_for_collector(collector: Collector) -> dict[str, Any]:
    """Build one table-row dict for the collector listing.

    Aggregates the latest CollectionJob per collector via the HAS_COLLECTION_JOB edge —
    we look up the edge set to find connected jobs and pick the most recently
    enqueued one. Empty/none for never-run collectors.
    """
    from tap_grid.models import Edge

    job_ids = list(
        Edge.objects.filter(
            from_entity_id=collector.entity_id,
            edge_type="HAS_COLLECTION_JOB",
        ).values_list("to_entity_id", flat=True)
    )

    latest = None
    if job_ids:
        latest = CollectionJob.objects.filter(entity_id__in=job_ids).order_by("-enqueued_at").first()

    latest_finished = None
    if latest is not None:
        latest_finished = (
            CollectionJob.objects.filter(
                entity_id__in=job_ids,
                finished_at__isnull=False,
            )
            .order_by("-finished_at")
            .first()
        )

    return {
        "entity_id": str(collector.entity_id),
        "name": collector.name,
        "description": collector.description,
        "registry_key": collector.collector_registry,
        "source_plugin": _scope_from_registry_key(collector.collector_registry),
        "available": _runner_available(collector.collector_registry),
        # The latest run's outcome (queued or running while in flight), and the latest finished run's
        # outcome read from its conclusion (req-tap-cares-run-conclusion), via the shared run view.
        "current": run_fields(latest) if latest is not None else None,
        "last_run": run_fields(latest_finished) if latest_finished is not None else None,
        "last_run_at": latest_finished.finished_at if latest_finished is not None else None,
        "last_summary": run_fields(latest_finished)["summary"] if latest_finished is not None else "",
        "is_running": bool(latest is not None and run_fields(latest)["is_running"]),
        # Run and Self-test are per configuration (req-tap-cares-runconfig-web-3); a
        # not-configurable collector's one entry is its seeded configuration.
        "configurations": configuration_choices(collector),
        "configurable": component_configurability(collector.collector_registry) == "configurable",
        "create_url": create_url(collector.collector_registry),
    }


def _build_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per-row state into the summary strip values.

    Per req-tap-cares-administrivia-homepage-3.
    """
    total = len(rows)
    available = sum(1 for r in rows if r["available"])
    missing = total - available
    running = sum(1 for r in rows if r["is_running"])
    # Failed last: the last finished run failed or was abandoned. Partial last: it finished but
    # concluded partial. Last success: the newest finished run that concluded complete.
    failed_last = sum(1 for r in rows if r["last_run"] and r["last_run"]["is_failed"])
    partial_last = sum(1 for r in rows if r["last_run"] and r["last_run"]["is_partial"])
    last_success_at = max(
        (r["last_run_at"] for r in rows if r["last_run"] and r["last_run"]["is_good"] and r["last_run_at"] is not None),
        default=None,
    )
    return {
        "total": total,
        "available": available,
        "missing": missing,
        "running": running,
        "failed_last": failed_last,
        "partial_last": partial_last,
        "last_success_at": last_success_at,
    }


class CollectorTablePanelType:
    slug = "cares_collector_table"
    label = "CARES Collector Table"
    view = "administrivia/panels/collector_table.html"
    css: ClassVar[list[str]] = ["administrivia/css/cares_collector_table.css"]
    js: ClassVar[list[str]] = ["administrivia/js/cares_run_key.js"]
    editor_view = ""
    config_defaults: ClassVar[dict[str, Any]] = {}

    @classmethod
    def get_view_context(cls, panel: Panel, request: HttpRequest) -> dict[str, Any]:
        collectors = list(Collector.objects.select_related("entity").order_by("name"))
        rows = [_row_for_collector(c) for c in collectors]
        summary = _build_summary(rows)
        return {
            "collector_rows": rows,
            "collector_summary": summary,
        }

    @classmethod
    def handle_post(cls, panel: Panel, request: HttpRequest) -> HttpResponse:
        """Handle the per-configuration Run / Self-test button POST (req-tap-cares-runconfig-web-3).

        Form fields:
          action="run" | "self_test"
          collector_entity_id=<uuid>
          run_configuration_entity_id=<uuid>
          idempotency_key=<minted by the browser, static/administrivia/js/cares_run_key.js>

        Both actions go through `run_collection` with the chosen configuration (sole CollectionJob
        creator, req-tap-cares-collector-job-model-18): `run` opens a `full` job, `self_test` a
        `self_test_only` one (req-tap-cares-collector-self-test-16). There is no per-collector Run
        any more (amending req-tap-cares-administrivia-manual-run). The table's 5s self-poll
        surfaces the resulting lifecycle state.

        Current Deviation (v0): this handler calls `run_collection` directly; see
        req-tap-cares-collector-run-collection and req-tap-cares-administrivia-manual-run.
        """
        run_message = ""
        run_error = ""
        collector_entity_id = request.POST.get("collector_entity_id", "")
        if not collector_entity_id:
            run_error = "Missing collector_entity_id."
        else:
            try:
                collector = Collector.objects.get(entity_id=collector_entity_id)
            except Collector.DoesNotExist:
                run_error = f"Collector '{collector_entity_id}' not found."
            else:
                run_message, run_error = start_run(
                    collector,
                    configuration_entity_id=request.POST.get("run_configuration_entity_id", ""),
                    action=request.POST.get("action", ""),
                    idempotency_key=request.POST.get("idempotency_key", ""),
                    source="administrivia.collector_table",
                )

        # Re-render the full panel so the row reflects the new lifecycle state.
        ctx = cls.get_view_context(panel, request)
        ctx["run_message"] = run_message
        ctx["run_error"] = run_error
        return render(request, cls.view, {"panel": panel, **ctx})

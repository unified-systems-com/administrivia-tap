"""CARES Run Detail panel — single-CollectionJob deep-dive view.

Renders one CollectionJob identified by ?entity_id=<uuid>. Sections:
  - Run header (collector name, status, conclusion and its reason, durations, summary)
  - Scopes: each unit of work the run declared, with its terminal status and reason
  - Counts strip (info / warn / error / grift batches); diagnostic counts are the report's exact ones
  - Structured diagnostic sections (info, warn, error) with site / code / message / data, from the
    report's stored sample, marked when the sample was capped

Everything about how the run went is read from the sealed run report and the conclusion
(req-tap-cares-run-report, req-tap-cares-run-conclusion, in tap_cares/specs/spec-tap-cares-run.md).

Spec: tap_cares/specs/spec-tap-cares-administrivia.md
  req-tap-cares-administrivia-run-observability

The page is reached by clicking through from a CARES Collector Detail run-history
row; the row passes ?entity_id=<job_uuid>. No write actions; this is a read-only
deep-dive surface.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar

from tap_plugin.administrivia.tap_cares.run_configurations import configuration_cells
from tap_plugin.administrivia.tap_cares.run_view import report_view, run_fields

from tap_cares.models import CollectionJob, Collector
from tap_grid.batch import batch_summary, produced_batches

if TYPE_CHECKING:
    from django.http import HttpRequest

    from tap_web.models import Panel

# This panel lives in the same plugin (administrivia) as the batch detail page,
# so it owns this route directly — core stays neutral about plugin slugs.
_BATCH_PAGE_SLUG = "/administrivia/batch"


def _batch_cards(batch_ids: list[Any]) -> list[dict[str, Any]]:
    """Turn raw batch entity_id strings into rich, linked batch cards.

    Uses the shared ``tap_grid.batch.batch_summary`` (with_counts=False — a run's
    batch list can be several rows and the counts require per-batch graph scans)
    so the representation matches the batch-summary panel and the batch viewer.
    A batch id with no backing row still renders as a link so the reference is
    never lost.
    """
    cards: list[dict[str, Any]] = []
    for bid in batch_ids:
        url = f"{_BATCH_PAGE_SLUG}?batch_entity_id={bid}"
        summary = batch_summary(bid, with_counts=False)
        if summary is None:
            cards.append({"entity_id": str(bid), "name": str(bid), "status": "", "url": url})
        else:
            summary["url"] = url
            cards.append(summary)
    return cards


def _format_duration(started_at: Any, finished_at: Any) -> str | None:
    if not (started_at and finished_at):
        return None
    delta = finished_at - started_at
    total_seconds = delta.total_seconds()
    if total_seconds < 1:
        return f"{int(total_seconds * 1000)} ms"
    if total_seconds < 60:
        return f"{total_seconds:.2f} s"
    return f"{int(total_seconds // 60)}m {int(total_seconds % 60)}s"


def _collector_for(job: CollectionJob) -> Collector | None:
    """Resolve the Collector that produced `job` via the HAS_COLLECTION_JOB inverse."""
    from tap_grid.models import Edge

    collector_id = (
        Edge.objects.filter(to_entity_id=job.entity_id, edge_type="HAS_COLLECTION_JOB")
        .values_list("from_entity_id", flat=True)
        .first()
    )
    if not collector_id:
        return None
    return Collector.objects.filter(entity_id=collector_id).first()


def _build_context(job_entity_id: str) -> dict[str, Any]:
    if not job_entity_id:
        return {"job": None, "detail_error": "No entity_id provided. Open this page via a run-history row."}

    try:
        job = CollectionJob.objects.get(entity_id=job_entity_id)
    except CollectionJob.DoesNotExist:
        return {"job": None, "detail_error": f"CollectionJob '{job_entity_id}' not found."}

    collector = _collector_for(job)
    report = report_view(job)
    # Produced batches are a graph relationship now (CollectionJob
    # --PRODUCED_BATCH--> Batch), not an embedded field (req-grid-edge-produced-batch).
    grift = produced_batches(job.entity_id)
    imported = grift["imported"]
    skipped = grift["skipped"]
    levels = report["levels"]

    return {
        "job": {
            "entity_id": str(job.entity_id),
            "name": job.name,
            **run_fields(job),
            "enqueued_at": job.enqueued_at,
            "task_started_at": job.task_started_at,
            "started_at": job.started_at,
            "finished_at": job.finished_at,
            "duration": _format_duration(job.task_started_at or job.started_at, job.finished_at),
            "task_result_id": job.task_result_id,
            "failure_kind": job.failure_kind,
            "failure": job.failure,
            # The configuration and revision this run used (req-tap-cares-runconfig-web-4).
            "configuration": configuration_cells([job])[str(job.entity_id)],
        },
        "report": report,
        "collector": (
            {
                "entity_id": str(collector.entity_id),
                "name": collector.name,
                "registry_key": collector.collector_registry,
            }
            if collector is not None
            else None
        ),
        "counts": {
            "info": levels["info"]["total"],
            "warn": levels["warn"]["total"],
            "error": levels["error"]["total"],
            "grift_imported": len(imported),
            "grift_skipped": len(skipped),
        },
        "info_entries": levels["info"]["entries"],
        "warn_entries": levels["warn"]["entries"],
        "error_entries": levels["error"]["entries"],
        "dropped": {level: levels[level]["dropped"] for level in levels},
        "grift_imported": _batch_cards(imported),
        "grift_skipped": _batch_cards(skipped),
        "detail_error": "",
    }


class RunDetailPanelType:
    slug = "cares_run_detail"
    label = "CARES Run Detail"
    view = "administrivia/panels/run_detail.html"
    css: ClassVar[list[str]] = [
        "administrivia/css/cares_run_detail.css",
        "administrivia/css/cares_run_configuration.css",
        "tap_web/css/batch-card.css",
    ]
    js: ClassVar[list[str]] = []
    editor_view = ""
    config_defaults: ClassVar[dict[str, Any]] = {}

    @classmethod
    def get_view_context(cls, panel: Panel, request: HttpRequest) -> dict[str, Any]:
        entity_id = request.GET.get("entity_id", "")
        return _build_context(entity_id)

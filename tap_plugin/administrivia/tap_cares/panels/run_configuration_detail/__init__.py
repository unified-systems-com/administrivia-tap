"""CARES Run Configuration Detail panel: one configuration, its revisions, and the runs that used it.

Renders the configuration identified by ?entity_id=<uuid>; an optional &history_id=<n> pins the
revision a job-table link named (req-tap-cares-runconfig-web-4). Sections:
  - identity: name, description, the component it configures, configurability, schema version
  - the seeded warning when `seeded_by` is set (req-tap-cares-runconfig-web-6)
  - validity flags: invalid, contradictory, awaits migration, newer than the code
  - settings and the secret REF (never envelope contents, req-tap-cares-runconfig-model-5)
  - revision history, and the runs that used it with the revision each used

Spec: tap_cares/specs/spec-tap-cares-run-configuration.md req-tap-cares-runconfig-web-1, -4, -6;
tap_cares/specs/spec-tap-cares-administrivia.md req-tap-cares-administrivia-configuration-page.

Every rule shown here (validity, migration, the run record) is computed by `tap_cares`
(`configuration_state`, `configuration_revisions`, `runs_of_configuration`); this panel only
shapes them for the template. Read-only: edits go through the edit page.
"""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any, ClassVar

from tap_plugin.administrivia.tap_cares.run_configurations import (
    CONFIGURATION_EDIT_PAGE,
    configuration_url,
    create_url,
    seeded_warning,
)

from tap_cares.models import CollectionJob, CollectionJobStatus, RunConfiguration

if TYPE_CHECKING:
    from django.http import HttpRequest

    from tap_web.models import Panel

logger = logging.getLogger(__name__)

# Rows per page of the runs-that-used-it table: owner ruling 2026-11-29 (cares-config Q29).
RUNS_PAGE_SIZE = 25


def _pretty(value: Any) -> str:
    return json.dumps(value, indent=2, sort_keys=True, default=str)


def _component_link(state: Any) -> dict[str, Any]:
    """The component a configuration configures, linked where Administrivia has its page."""
    from tap_cares.models import Collector

    key = state.component_registry_key
    if state.component_kind == "collector":
        collector = Collector.objects.filter(collector_registry=key).first()
        if collector is not None:
            return {
                "kind": "collector",
                "registry_key": key,
                "name": collector.name,
                "url": f"/administrivia/cares/collector?entity_id={collector.entity_id}",
            }
    # Emitters have no Administrivia page yet (req-tap-cares-v0-emitter-14, Backlog).
    return {"kind": state.component_kind or "", "registry_key": key or "", "name": key or "", "url": ""}


def _flags(state: Any) -> list[dict[str, str]]:
    """The validity flags core computed (req-tap-cares-runconfig-web-1), worst first."""
    flags: list[dict[str, str]] = []
    if state.contradictory:
        flags.append(
            {
                "tone": "err",
                "label": "Contradictory",
                "text": "Its configurability contradicts what the component now declares, so it refuses to run "
                "(req-tap-cares-runconfig-mode-switch-2).",
            }
        )
    if state.newer_than_code:
        flags.append(
            {
                "tone": "err",
                "label": "Newer than the code",
                "text": f"Stored at schema version {state.stored_schema_version}, above the component's "
                f"{state.current_schema_version}; it is invalid and is not rewritten.",
            }
        )
    if state.component_unavailable:
        flags.append(
            {
                "tone": "err",
                "label": "Component unavailable",
                "text": "The component it configures is not registered in this process, so its settings "
                "cannot be checked.",
            }
        )
    if not state.valid and not (state.contradictory or state.newer_than_code or state.component_unavailable):
        flags.append({"tone": "err", "label": "Invalid", "text": "It refuses to run until its settings are fixed."})
    if state.awaits_migration:
        flags.append(
            {
                "tone": "warn",
                "label": "Awaits migration",
                "text": f"Stored at schema version {state.stored_schema_version}; the component is at "
                f"{state.current_schema_version}. The settings shown are migrated in memory; the next run "
                "writes the migrated revision.",
            }
        )
    return flags


def _revision_rows(config: RunConfiguration, pinned: int | None) -> list[dict[str, Any]]:
    """Revision history, newest first. A revision's ordinal is its place by `history_id`
    (req-tap-cares-runconfig-model: version N is the Nth history row ordered by history_id)."""
    from tap_cares.services import configuration_revisions

    rows: list[dict[str, Any]] = []
    for ordinal, row in enumerate(configuration_revisions(config), start=1):
        user = getattr(row, "history_user", None)
        rows.append(
            {
                "history_id": row.history_id,
                "version": ordinal,
                "history_date": row.history_date,
                "history_type": {"+": "created", "~": "changed", "-": "deleted"}.get(row.history_type, row.history_type),
                "actor": getattr(user, "username", "") if user is not None else "",
                "batch_id": str(row.batch_id) if getattr(row, "batch_id", None) else "",
                "name": row.name,
                "settings": row.settings,
                "settings_pretty": _pretty(row.settings),
                "secret_ref": row.secret_ref,
                "schema_version": row.schema_version,
                "url": configuration_url(config.entity_id, row.history_id),
                "pinned": pinned is not None and row.history_id == pinned,
            }
        )
    rows.reverse()
    return rows


def _run_rows(config: RunConfiguration, page_number: str = "", history_id: str = "") -> dict[str, Any]:
    """One page of this configuration's runs, refusals included, newest first, each with its revision.

    `runs_of_configuration` returns them unpaged; the page shows `RUNS_PAGE_SIZE` at a time
    (owner ruling 2026-11-29, cares-config Q29). An out-of-range or malformed page number shows
    the nearest real page rather than an error.
    """
    from django.core.paginator import Paginator

    from tap_cares.services import runs_of_configuration

    page = Paginator(runs_of_configuration(config), RUNS_PAGE_SIZE).get_page(page_number or 1)
    base = configuration_url(config.entity_id, history_id or None)
    rows: list[dict[str, Any]] = []
    for job in page.object_list:
        history_id = job.run_configuration_history_id
        rows.append(
            {
                "entity_id": str(job.entity_id),
                "name": job.name,
                "status": job.status,
                "status_display": job.get_status_display(),
                "is_successful": job.status == CollectionJobStatus.SUCCESSFUL.value,
                "is_failed": job.status == CollectionJobStatus.FAILED.value,
                "is_running": job.status == CollectionJobStatus.RUNNING.value,
                "run_mode": job.run_mode if isinstance(job, CollectionJob) else "",
                "enqueued_at": job.enqueued_at,
                "finished_at": job.finished_at,
                "summary": job.summary,
                "refused": bool(getattr(job, "refusal_reason", "")),
                "history_id": history_id,
                "version": job.run_configuration_version,
                "revision_url": configuration_url(config.entity_id, history_id) if history_id else "",
                # Collection jobs have the run detail page; emission jobs have none yet.
                "url": f"/administrivia/cares/run?entity_id={job.entity_id}" if isinstance(job, CollectionJob) else "",
            }
        )
    return {
        "rows": rows,
        "number": page.number,
        "num_pages": page.paginator.num_pages,
        "count": page.paginator.count,
        "start": page.start_index(),
        "end": page.end_index(),
        "previous_url": f"{base}&runs_page={page.previous_page_number()}" if page.has_previous() else "",
        "next_url": f"{base}&runs_page={page.next_page_number()}" if page.has_next() else "",
    }


def build_context(entity_id: str, history_id: str = "", runs_page: str = "") -> dict[str, Any]:
    """Everything the configuration page renders, or a `detail_error` saying why it cannot."""
    from tap_cares.services import configuration_state

    if not entity_id:
        return {"configuration": None, "detail_error": "No entity_id provided. Open this page from a configuration."}
    config = RunConfiguration.all_objects.select_related("entity").filter(entity_id=entity_id).first()
    if config is None:
        return {"configuration": None, "detail_error": f"Run configuration '{entity_id}' not found."}
    pinned: int | None = None
    if history_id:
        try:
            pinned = int(history_id)
        except ValueError:
            return {"configuration": None, "detail_error": f"history_id {history_id!r} is not a revision number."}

    state = configuration_state(config)
    revisions = _revision_rows(config, pinned)
    pinned_row = next((r for r in revisions if r["pinned"]), None)
    if pinned is not None and pinned_row is None:
        return {
            "configuration": None,
            "detail_error": f"Run configuration '{entity_id}' has no revision with history_id {pinned}.",
        }
    retired = config.entity.deleted_at is not None
    return {
        "configuration": {
            "entity_id": str(config.entity_id),
            "name": config.name,
            "description": config.description,
            "not_configurable": state.not_configurable,
            "configurability": state.configurability,
            "schema_id": config.schema_id,
            "stored_schema_version": state.stored_schema_version,
            "current_schema_version": state.current_schema_version,
            "secret_ref": state.secret_ref,
            "max_concurrent_runs": config.max_concurrent_runs,
            "valid": state.valid,
            "problems": [{"field": f, "message": m} for f, m in state.problems],
            "flags": _flags(state),
            "settings_pretty": _pretty(state.settings),
            "retired": retired,
            "component": _component_link(state),
            "edit_url": (
                ""
                if state.not_configurable or retired
                else f"{CONFIGURATION_EDIT_PAGE}?entity_id={config.entity_id}"
            ),
            "url": configuration_url(config.entity_id),
        },
        "seeded": seeded_warning(state.seeded_by, not_configurable=state.not_configurable),
        "create_url": "" if state.not_configurable else create_url(state.component_registry_key),
        "pinned_revision": pinned_row,
        "revisions": revisions,
        "runs": _run_rows(config, runs_page, history_id),
        "detail_error": "",
    }


class RunConfigurationDetailPanelType:
    slug = "cares_run_configuration_detail"
    label = "CARES Run Configuration Detail"
    view = "administrivia/panels/run_configuration_detail.html"
    css: ClassVar[list[str]] = [
        "administrivia/css/cares_collector_detail.css",
        "administrivia/css/cares_run_configuration.css",
    ]
    js: ClassVar[list[str]] = []
    editor_view = ""
    config_defaults: ClassVar[dict[str, Any]] = {}

    @classmethod
    def get_view_context(cls, panel: Panel, request: HttpRequest) -> dict[str, Any]:
        try:
            return build_context(
                request.GET.get("entity_id", ""),
                request.GET.get("history_id", ""),
                request.GET.get("runs_page", ""),
            )
        except Exception:  # noqa: BLE001 - one failed read must not take the page down, nor leak its detail
            logger.exception("[5b2a] run configuration page failed to load")
            return {
                "configuration": None,
                "detail_error": "Could not load the configuration. The server log has the detail (site 5b2a).",
            }

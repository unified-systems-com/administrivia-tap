"""CARES Run Configuration List panel: every configuration of every collector and emitter.

Columns (req-tap-cares-runconfig-web-1, -5): component, name, description, configurability,
schema version, valid, and the status columns: last successful run, last run's status, current
failure streak. Every value is computed by `tap_cares`: `configuration_states` (validity, the
component, migrate-before-validate per req-tap-cares-runconfig-schema-migration-7) and
`run_status` (the streak rule, where an `overlap_refused` job counts in neither the failures nor
the streak). This panel re-derives none of it.

Data loading: owner ruling 2026-11-29 (cares-config Q26): Gryphon cannot express validity, the
failure streak or admission limits, so the panel calls tap_cares service functions
(req-grid-search-canonical-read-3).

Spec: tap_cares/specs/spec-tap-cares-administrivia.md req-tap-cares-administrivia-configuration-list.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, ClassVar

from tap_plugin.administrivia.tap_cares.run_configurations import (
    CONFIGURATION_CREATE_PAGE,
    configuration_url,
)
from tap_plugin.administrivia.tap_cares.run_view import outcome_pill

from tap_cares.models import RunConfiguration

if TYPE_CHECKING:
    from django.http import HttpRequest

    from tap_web.models import Panel

logger = logging.getLogger(__name__)


def build_rows() -> list[dict[str, Any]]:
    """One row per live configuration, ordered by component then name."""
    from tap_cares.services import configuration_states, run_status

    configs = list(RunConfiguration.objects.select_related("entity").order_by("name"))
    if not configs:
        return []
    states = configuration_states(configs)
    statuses = run_status(configs)
    rows: list[dict[str, Any]] = []
    for config in configs:
        state = states[config.entity_id]
        status = statuses.get(config.entity_id)
        rows.append(
            {
                "entity_id": str(config.entity_id),
                "url": configuration_url(config.entity_id),
                "name": config.name,
                "description": config.description,
                "component_kind": state.component_kind,
                "component": state.component_registry_key,
                "not_configurable": state.not_configurable,
                "schema_version": state.stored_schema_version,
                "valid": state.valid,
                "flag": (
                    "contradictory"
                    if state.contradictory
                    else "newer than code"
                    if state.newer_than_code
                    else "awaits migration"
                    if state.awaits_migration
                    else ""
                ),
                "problems": "; ".join(f"{f}: {m}" if f else m for f, m in state.problems),
                "seeded_by": state.seeded_by,
                "last_success_at": status.last_success_at if status is not None else None,
                "last_success_job_id": str(status.last_success_job_id) if status and status.last_success_job_id else "",
                # The last run's outcome from core's summary, which carries its conclusion: a run
                # that closed `complete` may have concluded partial (req-tap-cares-run-conclusion-9).
                "last_run": (
                    outcome_pill(
                        status.last_run_status,
                        status.last_run_conclusion or "",
                        status.last_run_conclusion_reason or "",
                    )
                    if status is not None and status.last_run_status
                    else None
                ),
                "last_run_job_id": str(status.last_run_job_id) if status and status.last_run_job_id else "",
                "failure_streak": status.failure_streak if status is not None else 0,
            }
        )
    rows.sort(key=lambda r: (r["component"] or "", r["name"] or ""))
    return rows


class RunConfigurationListPanelType:
    slug = "cares_run_configuration_list"
    label = "CARES Run Configurations"
    view = "administrivia/panels/run_configuration_list.html"
    css: ClassVar[list[str]] = [
        "administrivia/css/cares_collector_table.css",
        "administrivia/css/cares_run_configuration.css",
    ]
    js: ClassVar[list[str]] = []
    editor_view = ""
    config_defaults: ClassVar[dict[str, Any]] = {}

    @classmethod
    def get_view_context(cls, panel: Panel, request: HttpRequest) -> dict[str, Any]:
        try:
            rows = build_rows()
        except Exception:  # noqa: BLE001 - say so on the page, keep the detail in the server log
            logger.exception("[e2a7] run configuration list failed to load")
            return {
                "config_rows": [],
                "list_error": "Could not load run configurations. The server log has the detail (site e2a7).",
            }
        return {"config_rows": rows, "create_page": CONFIGURATION_CREATE_PAGE, "list_error": ""}

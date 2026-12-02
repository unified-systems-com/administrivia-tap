"""Run configurations on the CARES Administrivia surface: the shared adapter.

Spec: tap_cares/specs/spec-tap-cares-run-configuration.md `req-tap-cares-runconfig-web`
(the rules) and tap_cares/specs/spec-tap-cares-administrivia.md (the pages). Every CARES rule
this surface shows (status and failure streak, validity, the admission limit, the run itself)
is computed by `tap_cares`; this module only shapes what those functions return for the
templates, and turns a browser POST into a `run_collection` call. It holds no CARES rule.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from tap_cares.models import CollectionJobRunMode
from tap_cares.run_report import summary_of
from tap_cares.runs import RunStatus

logger = logging.getLogger(__name__)

CONFIGURATION_PAGE = "/administrivia/cares/configuration"
CONFIGURATION_EDIT_PAGE = "/administrivia/cares/configuration/edit"
CONFIGURATION_CREATE_PAGE = "/administrivia/cares/configuration/new"

# The browser mints the key (static/administrivia/js/cares_run_key.js: 16 random bytes as hex).
# The server checks only that it is a token of URL-safe characters that fits the column
# (`CollectionJob.idempotency_key` is a 255-character field), so free text never reaches the index.
_KEY_SHAPE = re.compile(r"^[A-Za-z0-9_-]{1,255}$")


def configuration_url(entity_id: Any, history_id: Any = None) -> str:
    """The configuration page, pinned to a revision when `history_id` is given (-web-4)."""
    url = f"{CONFIGURATION_PAGE}?entity_id={entity_id}"
    if history_id:
        url += f"&history_id={history_id}"
    return url


def component_configurability(registry_key: str) -> str:
    """What the registered class declares: "configurable", "not_configurable", or "" when unknown.

    Read from the class's own declaration through core's check (req-tap-cares-runconfig-schema),
    never inferred from the configurations that happen to exist.
    """
    from tap_cares.registry import collector_registry, emitter_registry
    from tap_cares.run_configuration import check_declaration

    cls = collector_registry.get_optional(registry_key) or emitter_registry.get_optional(registry_key)
    if cls is None:
        return ""
    try:
        return str(check_declaration(cls).configurability)
    except Exception:  # noqa: BLE001 - a refused declaration has no configurability to show
        return ""


def create_url(registry_key: str) -> str:
    """The create page for a configurable component, named by its registry key."""
    from urllib.parse import urlencode

    return f"{CONFIGURATION_CREATE_PAGE}?{urlencode({'component': registry_key})}"


def configuration_choices(component: Any) -> list[dict[str, Any]]:
    """One entry per live configuration of `component`, for the Run controls (-web-3).

    `admission_blocker` is advisory display only (it takes no lock): Run is disabled while it
    names a blocking run, and the authoritative refusal stays with `run_collection`.
    """
    from tap_cares.run_record import configurations_of
    from tap_cares.services import admission_blocker

    choices: list[dict[str, Any]] = []
    for config in configurations_of(component):
        blocker = admission_blocker(config)
        choices.append(
            {
                "entity_id": str(config.entity_id),
                "name": config.name,
                "not_configurable": config.configurability == "not_configurable",
                "url": configuration_url(config.entity_id),
                "blocked": blocker is not None,
                "blocking_job_id": str(blocker.blocking_job_id) if blocker is not None else "",
                "blocking_summary": blocker.summary() if blocker is not None else "",
            }
        )
    return choices


def configuration_cells(jobs: list[Any]) -> dict[str, dict[str, Any]]:
    """The configuration column for a job table, keyed by job entity id (-web-4).

    Names come from the configuration as it stands (a retired one included, so an old run still
    names what it ran); the link pins the revision the run recorded. A refused run bound no
    revision (`run_configuration_history_id` is null, -concurrency-10) and says so.
    """
    from tap_cares.services import configurations_by_id

    ids = {j.run_configuration_id for j in jobs if getattr(j, "run_configuration_id", None)}
    named = configurations_by_id(ids) if ids else {}
    cells: dict[str, dict[str, Any]] = {}
    for job in jobs:
        config_id = getattr(job, "run_configuration_id", None)
        if not config_id:
            cells[str(job.entity_id)] = {"present": False}
            continue
        history_id = job.run_configuration_history_id
        found = named.get(config_id)
        cells[str(job.entity_id)] = {
            "present": True,
            "entity_id": str(config_id),
            "name": (
                "Not configurable"
                if found is not None and found.configurability == "not_configurable"
                else (found.name if found is not None else str(config_id))
            ),
            "retired": found is not None and found.deleted_at is not None,
            "version": job.run_configuration_version,
            "history_id": history_id,
            "bound": history_id is not None,
            "url": configuration_url(config_id, history_id),
        }
    return cells


def start_run(
    collector: Any,
    *,
    configuration_entity_id: str,
    action: str,
    idempotency_key: str,
    source: str,
) -> tuple[str, str]:
    """Run or self-test one configuration of `collector`; return (message, error) for the flash.

    `action` is "run" or "self_test". A Run must carry the browser's idempotency key, so a
    double-click opens one run (-concurrency-8); a request without one is refused here rather
    than silently run unkeyed. The configuration is passed to `run_collection` by id, which
    refuses one that does not configure `collector` (-selection-2). A start refused at the limit
    comes back as a closed job naming the blocking run (-concurrency-7), and the flash says so.
    """
    from tap_auth.errors import AuthzError
    from tap_cares.run_record import OVERLAP_REFUSED, RunConfigurationSelectionError
    from tap_cares.services import run_collection

    if action not in {"run", "self_test"}:
        return "", f"Unknown action {action!r}."
    if not configuration_entity_id:
        return "", "Missing run configuration: pick the configuration to run."
    if not idempotency_key:
        return "", "This Run request carries no idempotency key. Reload the page and press Run again."
    if not _KEY_SHAPE.match(idempotency_key):
        return "", "This Run request's idempotency key is malformed. Reload the page and press Run again."
    is_self_test = action == "self_test"
    try:
        job = run_collection(
            collector,
            run_configuration=configuration_entity_id,
            run_mode=CollectionJobRunMode.SELF_TEST_ONLY if is_self_test else CollectionJobRunMode.FULL,
            manual_run=True,
            manual_run_source=f"{source}.self_test" if is_self_test else source,
            idempotency_key=idempotency_key,
        )
    except (RunConfigurationSelectionError, AuthzError) as exc:
        # Refusals written for the operator: which configuration to name, which capability is missing.
        return "", f"Not started: {exc}"
    except Exception:  # noqa: BLE001 - anything else stays in the server log, never on the page
        logger.exception("[7c1e] run_collection failed for collector %s", collector.entity_id)
        return "", "Failed to enqueue the run. The server log has the detail (site 7c1e)."
    if job.refusal_reason == OVERLAP_REFUSED:
        return "", f"Not started: {summary_of(job) or job.failure}"
    if is_self_test:
        return (
            f"Self-test queued for '{collector.name}' (job {job.get_status_display()}). "
            "Open the collector page for full results.",
            "",
        )
    # A run that closed before the call returned, failed (a misconfigured start, say), reports why
    # in its sealed report (req-tap-cares-run-report).
    if job.status == RunStatus.FAILED.value and (summary_of(job) or job.failure):
        return "", f"Run of '{collector.name}' failed: {summary_of(job) or job.failure}"
    return f"Triggered '{collector.name}'. Latest job: {job.get_status_display()}.", ""


def schedule_target(schedule: Any) -> dict[str, Any]:
    """What a schedule's `SCHEDULED_TARGET` resolves to, for display.

    Under run configurations a schedule targets one `RunConfiguration`, never a collector
    (req-tap-cares-runconfig-selection-1, `Schedule` edge version 3); the collector is the one that
    configuration `CONFIGURES`, or the emitter: an emitter schedule is a legitimate target
    (`cares.schedule_emitters`, req-tap-cares-runconfig-capabilities), never a misconfiguration.
    Resolved by tap_cares's `schedule_target`, the scheduler's own resolver, so the `problem` line is
    the one every failed fire records.

    `collector` is the Collector row (the schedule pages link its detail page). `emitter` is a
    display dict (name, registry key, whether its class is registered here): no emitter page exists
    yet (req-tap-cares-v0-emitter-14, Backlog), so it is shown unlinked.
    """
    from tap_cares.models import Collector, Emitter
    from tap_cares.registry import emitter_registry
    from tap_cares.services import schedule_target as resolve

    config, component, problem = resolve(schedule)
    return {
        "configuration": (
            {
                "entity_id": str(config.entity_id),
                "name": config.name,
                "not_configurable": config.configurability == "not_configurable",
                "url": configuration_url(config.entity_id),
            }
            if config is not None
            else None
        ),
        "collector": component if isinstance(component, Collector) else None,
        "emitter": (
            {
                "entity_id": str(component.entity_id),
                "name": component.name,
                "registry_key": component.emitter_registry,
                "available": emitter_registry.get_optional(component.emitter_registry) is not None,
            }
            if isinstance(component, Emitter)
            else None
        ),
        "problem": problem,
    }


def schedule_runs(schedule: Any) -> tuple[list[Any], int]:
    """A schedule's triggered runs of either kind, and how many of them occupy a slot now.

    Walks `Schedule -HAS_FIRED-> ScheduleFire -TRIGGERED_JOB-> CollectionJob` and
    `-TRIGGERED_EMISSION-> EmissionJob` (req-tap-cares-scheduler-concurrency-2, req-tap-cares-v0-emitter).
    Occupancy is core's own predicates, `occupying_statuses` for collections and
    `live_emission_jobs` for emissions (req-tap-cares-runconfig-concurrency-6), so the count is the
    one the scheduler's overlap guard reads; nothing here re-derives it.
    """
    from tap_cares.models import CollectionJob
    from tap_cares.run_record import live_emission_jobs, occupying_statuses
    from tap_grid.models import Edge

    fire_ids = list(
        Edge.objects.filter(from_entity_id=schedule.entity_id, edge_type="HAS_FIRED").values_list(
            "to_entity_id", flat=True
        )
    )
    job_ids = list(
        Edge.objects.filter(
            from_entity_id__in=fire_ids, edge_type__in=("TRIGGERED_JOB", "TRIGGERED_EMISSION")
        ).values_list("to_entity_id", flat=True)
    )
    active = CollectionJob.objects.filter(entity_id__in=job_ids, status__in=occupying_statuses()).count()
    active += live_emission_jobs().filter(entity_id__in=job_ids).count()
    return job_ids, int(active)


def job_for_fire(fire_entity_id: str) -> Any:
    """The run a TRIGGERED fire produced, of either kind (`TRIGGERED_JOB` or `TRIGGERED_EMISSION`)."""
    from tap_cares.models import CollectionJob, EmissionJob
    from tap_grid.models import Edge

    edge = (
        Edge.objects.filter(from_entity_id=fire_entity_id, edge_type__in=("TRIGGERED_JOB", "TRIGGERED_EMISSION"))
        .values_list("edge_type", "to_entity_id")
        .first()
    )
    if edge is None:
        return None
    model = CollectionJob if edge[0] == "TRIGGERED_JOB" else EmissionJob
    return model.objects.filter(entity_id=edge[1]).first()


def seeded_warning(seeded_by: str, *, not_configurable: bool = False) -> dict[str, Any] | None:
    """The seeded-configuration warning (req-tap-cares-runconfig-web-6), or None when unseeded.

    `seeded_by` is data the seed set (req-tap-cares-runconfig-model-7): an open list whose
    conventions are `plugin:<slug>` and `boot_profile:<name>`. A value outside them is named as it
    is, never guessed at.
    """
    if not seeded_by:
        return None
    kind, _, name = seeded_by.partition(":")
    source = {"plugin": f"the {name} plugin's seed", "boot_profile": f"the {name} boot profile"}.get(
        kind, f"the seed {seeded_by!r}"
    )
    if not_configurable:
        # No edit and no second configuration exist for it (req-tap-cares-runconfig-not-configurable-2,
        # -3), so the "create your own" advice does not apply: say what changes it instead.
        text = f"This configuration is written by {source} ({seeded_by}); it changes only when that seed changes."
        return {"seeded_by": seeded_by, "source": source, "lead": text, "text": text}
    lead = (
        f"This configuration is written by {source} ({seeded_by}). The next boot writes it again and "
        "overwrites any edit made here. To keep your own settings, "
    )
    return {"seeded_by": seeded_by, "source": source, "lead": lead, "text": f"{lead}create a new configuration."}

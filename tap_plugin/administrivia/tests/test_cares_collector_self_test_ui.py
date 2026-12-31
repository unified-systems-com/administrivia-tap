"""Administrivia CARES self-test UI tests (async self_test_only contract).

The Self-test button no longer runs a synchronous self-test and renders the
result inline. It POSTs `action=self_test`, which goes through
`run_collection(run_mode="self_test_only")` (the sole CollectionJob creator).
The table shows a queued flash; the detail page renders readiness from the
latest persisted `CollectionJob.self_test` and HTMX-polls that block.

Spec: tap_cares/specs/spec-tap-cares-administrivia.md
  req-tap-cares-administrivia-collector-readiness-{1,7,8,9,10}
  tap_cares/specs/spec-tap-cares-collector.md req-tap-cares-collector-self-test-16
"""

from __future__ import annotations

import uuid
from typing import Any, ClassVar

import pytest
from django.template.loader import render_to_string
from django.test import RequestFactory
from tap_plugin.administrivia.tap_cares.panels.collector_detail import (
    CollectorDetailPanelType,
)
from tap_plugin.administrivia.tap_cares.panels.collector_table import (
    CollectorTablePanelType,
)

from tap_cares import NOT_CONFIGURABLE
from tap_cares.collectors import (
    CollectorBase,
    CollectorConfig,
    CollectorReadinessStatus,
    CollectorSelfTestResult,
    check_fail,
)
from tap_cares.models import CollectionJob, CollectionJobRunMode, Collector
from tap_cares.registry import collector_registry, reconcile_collector_nodes, register_collector
from tap_cares.services import run_collection
from tap_web.models import Panel


class UnconfiguredCollector(CollectorBase):
    # TAP 0.6.0: every run has a run configuration (req-tap-cares-runconfig-selection-2), so the
    # fixture declares itself like a real collector with nothing to configure. Its self-test still
    # reports UNCONFIGURED readiness: that is the collector's own state, not the run configuration.
    RUN_CONFIGURATION = NOT_CONFIGURABLE
    OVERLAP_WITHIN_CONFIGURATION: ClassVar[bool] = False
    OVERLAP_ACROSS_CONFIGURATIONS: ClassVar[bool] = False

    @classmethod
    def self_test(cls, config: CollectorConfig) -> CollectorSelfTestResult:
        return CollectorSelfTestResult.from_checks(
            [
                check_fail(
                    "CONFIG_PRESENT",
                    "The test collector is not configured.",
                    readiness_status=CollectorReadinessStatus.UNCONFIGURED,
                )
            ],
            summary="The test collector is not configured yet.",
        )

    def run(self, ctx: Any) -> None:
        # The run convention (req-tap-cares-run-conclusion-2): a run declares its scopes or that it
        # has none; this test collector collects nothing.
        ctx.report.declare_no_scopes()


@pytest.fixture
def isolate_collector_registry():
    saved = collector_registry.all()
    collector_registry._reset_for_testing()
    yield
    collector_registry._reset_for_testing(saved)


def _register() -> Collector:
    register_collector(
        key="unconfigured",
        cls=UnconfiguredCollector,
        scope="tap_plugin.administrivia.tests",
        name="Unconfigured test collector",
        description="Fixture collector for self-test UI.",
    )
    reconcile_collector_nodes()  # materialize the on-grid node (register is read-only)
    collector = Collector.objects.get(collector_registry="tap_plugin.administrivia.tests:unconfigured")
    _seed_configuration(collector)
    return collector


def _seed_configuration(collector: Collector) -> None:
    """Write the not-configurable run configuration a plugin's seed would ship for `collector`.

    Same shape and write path as a seed (`plugin_seed_scope`, the registry scope as the plugin),
    so run_collection selects it exactly as it would in production.
    """
    from tap_auth.actors import BOOTLOADER, acting_as, get_builtin_actor
    from tap_grid.caller_context import CallerContext
    from tap_grid.seed_scope import plugin_seed_scope
    from tap_grid.service_types import WriteOperation
    from tap_grid.services import write_batch

    key = collector.collector_registry
    config_id = uuid.uuid7()
    actor = get_builtin_actor(BOOTLOADER)
    ops = [
        WriteOperation(
            verb="create_node",
            type_slug="run_configuration",
            entity_id=config_id,
            payload={
                "name": key,
                "configurability": "not_configurable",
                "settings": {},
                "reconcile_authority": False,
                "reconcile_budget": 0,
            },
        ),
        WriteOperation(
            verb="create_edge", from_target=config_id, to_target=collector.entity_id, edge_type="CONFIGURES"
        ),
    ]
    with acting_as(actor), plugin_seed_scope(key.split(":", 1)[0]):
        result = write_batch(
            ops,
            caller_context=CallerContext(user=actor),
            batch_name=f"test seed: {key}",
            batch_description="The run configuration a plugin's seed would ship (administrivia tests)",
        )
    assert result.success, [r.errors for r in result.results]


def _configuration_id(collector: Collector) -> str:
    """The collector's one run configuration: Run and Self-test are per configuration now."""
    from tap_cares.run_record import configurations_of

    (config,) = configurations_of(collector)
    return str(config.entity_id)


@pytest.mark.django_db
def test_table_self_test_button_queues_self_test_only_job(isolate_collector_registry):
    collector = _register()
    panel = Panel.objects.create(
        slug="cares-collector-table",
        name="CARES Collectors",
        view=CollectorTablePanelType.view,
    )
    request = RequestFactory().post(
        f"/panel/{panel.slug}--{panel.entity_id}/",
        {
            "action": "self_test",
            "collector_entity_id": str(collector.entity_id),
            "run_configuration_entity_id": _configuration_id(collector),
            "idempotency_key": "table-self-test-key",
        },
    )

    response = CollectorTablePanelType.handle_post(panel, request)
    content = response.content.decode()

    assert response.status_code == 200
    # Queued flash, not an inline synchronous result. (The collector name is
    # HTML-escaped in the rendered flash, so assert on quote-free substrings.)
    assert "Self-test queued for" in content
    assert "Unconfigured test collector" in content
    assert "Open the collector page for full results" in content
    # The synchronous result block is gone from the table.
    assert "returned unconfigured" not in content
    # Table still renders with the action buttons.
    assert "Actions" in content
    assert "Self-test" in content
    assert "Run" in content

    # A self_test_only CollectionJob was created via run_collection.
    job = CollectionJob.objects.order_by("-enqueued_at").first()
    assert job is not None
    assert job.run_mode == CollectionJobRunMode.SELF_TEST_ONLY
    assert job.manual_run is True
    assert job.manual_run_source == "administrivia.collector_table.self_test"


@pytest.mark.django_db
def test_detail_self_test_button_queues_self_test_only_job(isolate_collector_registry):
    collector = _register()
    panel = Panel.objects.create(
        slug="cares-collector-detail",
        name="CARES Collector Detail",
        view=CollectorDetailPanelType.view,
    )
    request = RequestFactory().post(
        f"/panel/{panel.slug}--{panel.entity_id}/?entity_id={collector.entity_id}",
        {
            "action": "self_test",
            "collector_entity_id": str(collector.entity_id),
            "run_configuration_entity_id": _configuration_id(collector),
            "idempotency_key": "detail-self-test-key",
        },
    )

    response = CollectorDetailPanelType.handle_post(panel, request)
    content = response.content.decode()

    assert response.status_code == 200
    assert "Self-test queued for" in content
    assert "Unconfigured test collector" in content

    job = CollectionJob.objects.order_by("-enqueued_at").first()
    assert job is not None
    assert job.run_mode == CollectionJobRunMode.SELF_TEST_ONLY
    assert job.manual_run_source == "administrivia.collector_detail.self_test"


@pytest.mark.django_db(transaction=True)
def test_detail_renders_persisted_self_test_and_polls(isolate_collector_registry):
    """End-to-end: a self_test_only run persists self_test; the detail page
    renders that persisted readiness (no live self_test_collector call) and
    the self-test block carries the scoped HTMX poll."""
    collector = _register()

    # ImmediateBackend + transaction=True: phase-1 self-test runs, readiness is
    # unconfigured (non-runnable) so the job ends FAILED with self_test
    # persisted (req-tap-cares-collector-self-test-10).
    run_collection(collector, run_mode=CollectionJobRunMode.SELF_TEST_ONLY)

    panel = Panel.objects.create(
        slug="cares-collector-detail",
        name="CARES Collector Detail",
        view=CollectorDetailPanelType.view,
    )
    request = RequestFactory().get(f"/panel/{panel.slug}--{panel.entity_id}/?entity_id={collector.entity_id}")
    ctx = CollectorDetailPanelType.get_view_context(panel, request)

    readiness = ctx["collector"]["readiness"]
    assert readiness["known"] is True
    assert readiness["status"] == "unconfigured"
    assert readiness["runnable"] is False
    assert readiness["checked_at"]
    assert any(c["code"] == "CONFIG_PRESENT" for c in readiness["checks"])

    html = render_to_string(CollectorDetailPanelType.view, {"panel": panel, **ctx})
    # Self-test block is present, scoped-polls itself, hosts the relocated
    # Self-test button (action=self_test), and the Run button is its own form.
    assert 'id="cares-self-test-block"' in html
    assert 'hx-trigger="every 5s"' in html
    assert 'hx-select="#cares-self-test-block"' in html
    assert 'name="action" value="self_test"' in html
    # Run is per run configuration (req-tap-cares-runconfig-web-3): with the collector's one
    # configuration, the header Run acts on it.
    assert 'name="action" value="run"' in html
    assert f'name="run_configuration_entity_id" value="{_configuration_id(collector)}"' in html
    assert "CONFIG_PRESENT" in html

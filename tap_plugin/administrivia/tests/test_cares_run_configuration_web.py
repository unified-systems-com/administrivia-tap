"""The CARES run-configuration web surfaces hosted by Administrivia.

Spec: tap_cares/specs/spec-tap-cares-run-configuration.md req-tap-cares-runconfig-web-1..-6
(the rules) and tap_cares/specs/spec-tap-cares-administrivia.md (the pages). The rules shown
(status, streak, validity, the limit) are tap_cares's; these tests pin that the pages call them,
show them, and route every write through the service.
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta
from typing import Any, ClassVar, cast

import pytest
from django.template.loader import render_to_string
from django.test import RequestFactory
from tap_plugin.administrivia.tap_cares.panels.collector_detail import CollectorDetailPanelType
from tap_plugin.administrivia.tap_cares.panels.collector_table import CollectorTablePanelType
from tap_plugin.administrivia.tap_cares.panels.run_configuration_detail import RunConfigurationDetailPanelType
from tap_plugin.administrivia.tap_cares.panels.run_configuration_editor import RunConfigurationEditorPanelType
from tap_plugin.administrivia.tap_cares.panels.run_configuration_list import RunConfigurationListPanelType
from tap_plugin.administrivia.tap_cares.panels.run_detail import RunDetailPanelType
from tap_plugin.administrivia.tap_cares.run_configurations import schedule_target, seeded_warning

from tap_cares import NOT_CONFIGURABLE
from tap_cares.collectors import CollectorBase, CollectorConfig, CollectorSelfTestResult, check_pass
from tap_cares.emitters.base import NO_SELF_TEST, EmitterBase
from tap_cares.models import CollectionJob, Collector, Emitter, RunConfiguration
from tap_cares.registry import collector_registry, reconcile_collector_nodes, register_collector
from tap_cares.services import create_run_configuration, run_collection
from tap_web.models import Panel

SCOPE = "tap_plugin.administrivia.tests.runconfig"
CONF = f"{SCOPE}:conf"
FIXED = f"{SCOPE}:fixed"
SCHEMA: dict[str, Any] = {
    "$id": "https://example.invalid/administrivia-test/conf.schema.json",
    "type": "object",
    "properties": {"regions": {"type": "array", "items": {"type": "string"}, "minItems": 1}},
    "required": ["regions"],
    "additionalProperties": False,
}


class _Ready:
    @classmethod
    def self_test(cls, config: CollectorConfig) -> CollectorSelfTestResult:
        return CollectorSelfTestResult.from_checks([check_pass("READY", "ready")], summary="ready")

    def run(self, ctx: Any) -> None:
        # The run convention (req-tap-cares-run-conclusion-2): a run declares its scopes or that it
        # has none; this test collector collects nothing.
        ctx.report.declare_no_scopes()


class ConfigurableCollector(_Ready, CollectorBase):
    CONFIG_SCHEMA: ClassVar[dict[str, Any]] = SCHEMA
    CONFIG_SCHEMA_VERSION: ClassVar[int] = 1
    OVERLAP_WITHIN_CONFIGURATION: ClassVar[bool] = False
    OVERLAP_ACROSS_CONFIGURATIONS: ClassVar[bool] = True
    SECRET_KINDS: ClassVar[dict[str, Any]] = {"administrivia_test_token": None}


class FixedCollector(_Ready, CollectorBase):
    RUN_CONFIGURATION = NOT_CONFIGURABLE
    OVERLAP_WITHIN_CONFIGURATION: ClassVar[bool] = False
    OVERLAP_ACROSS_CONFIGURATIONS: ClassVar[bool] = False


@pytest.fixture
def collectors():
    saved = collector_registry.all()
    collector_registry._reset_for_testing()
    for key, cls in (("conf", ConfigurableCollector), ("fixed", FixedCollector)):
        register_collector(key=key, cls=cls, scope=SCOPE, name=f"rc {key}", description="administrivia web test")
    reconcile_collector_nodes()
    rows = cast("list[Collector]", list(Collector.objects.filter(collector_registry__startswith=SCOPE)))
    yield {c.collector_registry.split(":")[1]: c for c in rows}
    collector_registry._reset_for_testing(saved)


def _seed_fixed(collector: Collector, *, seeded_by: str = "") -> uuid.UUID:
    """The not-configurable configuration its plugin's seed ships, by the seed's own write path."""
    from tap_auth.actors import BOOTLOADER, acting_as, get_builtin_actor
    from tap_grid.caller_context import CallerContext
    from tap_grid.seed_scope import plugin_seed_scope
    from tap_grid.service_types import WriteOperation
    from tap_grid.services import write_batch

    config_id = uuid.uuid7()
    # A collector configuration states both reconcile settings; core fills neither in
    # (req-tap-cares-runconfig-reconcile-2). These are the values that never end anything.
    payload: dict[str, Any] = {
        "name": "fixed",
        "configurability": "not_configurable",
        "settings": {},
        "reconcile_authority": False,
        "reconcile_budget": 0,
    }
    if seeded_by:
        payload["seeded_by"] = seeded_by
    actor = get_builtin_actor(BOOTLOADER)
    with acting_as(actor), plugin_seed_scope(SCOPE):
        result = write_batch(
            [
                WriteOperation(verb="create_node", type_slug="run_configuration", entity_id=config_id, payload=payload),
                WriteOperation(
                    verb="create_edge", from_target=config_id, to_target=collector.entity_id, edge_type="CONFIGURES"
                ),
            ],
            caller_context=CallerContext(user=actor),
            batch_name="administrivia test seed",
            batch_description="the not-configurable configuration a plugin seed ships",
        )
    assert result.success, [r.errors for r in result.results]
    return config_id


def _make(name: str = "eu", regions: list[str] | None = None, **kw: Any) -> RunConfiguration:
    kw.setdefault("reconcile_authority", False)
    kw.setdefault("reconcile_budget", 0)
    return create_run_configuration(component=CONF, name=name, settings={"regions": regions or ["eu-west-1"]}, **kw)


def _panel(panel_type: Any, slug: str, config: dict[str, Any] | None = None) -> Panel:
    return Panel.objects.create(slug=slug, name=slug, view=panel_type.view, config=config or {})


def _post(panel: Panel, data: dict[str, str], query: str = "") -> Any:
    return RequestFactory().post(f"/panel/{panel.slug}--{panel.entity_id}/{query}", data)


def _get(panel: Panel, query: str = "") -> Any:
    return RequestFactory().get(f"/panel/{panel.slug}--{panel.entity_id}/{query}")


def _html(panel_type: Any, panel: Panel, ctx: dict[str, Any]) -> str:
    return render_to_string(panel_type.view, {"panel": panel, **ctx})


# --- web-3: Run per configuration on the landing page ------------------------------------------


@pytest.mark.django_db
class TestRunPerConfiguration:
    @pytest.mark.spec("req-tap-cares-runconfig-web-3")
    def test_each_configuration_gets_run_and_self_test_and_no_per_collector_run(self, collectors):
        a, b = _make("eu"), _make("us", ["us-east-1"])
        _seed_fixed(collectors["fixed"])
        panel = _panel(CollectorTablePanelType, "cares-table")
        html = _html(CollectorTablePanelType, panel, CollectorTablePanelType.get_view_context(panel, _get(panel)))
        for cfg in (a, b):
            assert html.count(f'name="run_configuration_entity_id" value="{cfg.entity_id}"') == 2  # Run + Self-test
        assert 'value="run_collector"' not in html  # the per-collector Run is gone
        assert "Not configurable" in html  # the fixed collector's one row
        assert "data-cares-run-key" in html

    @pytest.mark.spec("req-tap-cares-runconfig-web-3")
    def test_run_calls_run_collection_with_that_configuration(self, collectors):
        _make("eu")
        b = _make("us", ["us-east-1"])
        panel = _panel(CollectorTablePanelType, "cares-table")
        CollectorTablePanelType.handle_post(
            panel,
            _post(
                panel,
                {
                    "action": "run",
                    "collector_entity_id": str(collectors["conf"].entity_id),
                    "run_configuration_entity_id": str(b.entity_id),
                    "idempotency_key": "k" * 32,
                },
            ),
        )
        job = CollectionJob.objects.get(idempotency_key="k" * 32)
        assert job.run_configuration_id == b.entity_id
        assert job.manual_run_source == "administrivia.collector_table"

    @pytest.mark.spec("req-tap-cares-runconfig-concurrency-8")
    def test_same_key_twice_opens_one_run(self, collectors):
        cfg = _make()
        panel = _panel(CollectorTablePanelType, "cares-table")
        data = {
            "action": "run",
            "collector_entity_id": str(collectors["conf"].entity_id),
            "run_configuration_entity_id": str(cfg.entity_id),
            "idempotency_key": "0123456789abcdef0123456789abcdef",
        }
        CollectorTablePanelType.handle_post(panel, _post(panel, data))
        CollectorTablePanelType.handle_post(panel, _post(panel, data))
        assert CollectionJob.objects.filter(run_configuration_id=cfg.entity_id).count() == 1

    @pytest.mark.spec("req-tap-cares-runconfig-web-3")
    def test_a_run_without_a_key_is_refused_and_opens_nothing(self, collectors):
        cfg = _make()
        panel = _panel(CollectorTablePanelType, "cares-table")
        response = CollectorTablePanelType.handle_post(
            panel,
            _post(
                panel,
                {
                    "action": "run",
                    "collector_entity_id": str(collectors["conf"].entity_id),
                    "run_configuration_entity_id": str(cfg.entity_id),
                },
            ),
        )
        assert "carries no idempotency key" in response.content.decode()
        assert not CollectionJob.objects.filter(run_configuration_id=cfg.entity_id).exists()

    @pytest.mark.spec("req-tap-cares-runconfig-web-3")
    def test_self_test_is_per_configuration(self, collectors):
        cfg = _make()
        panel = _panel(CollectorTablePanelType, "cares-table")
        CollectorTablePanelType.handle_post(
            panel,
            _post(
                panel,
                {
                    "action": "self_test",
                    "collector_entity_id": str(collectors["conf"].entity_id),
                    "run_configuration_entity_id": str(cfg.entity_id),
                    "idempotency_key": "selftest-key-0001",
                },
            ),
        )
        job = CollectionJob.objects.get(run_configuration_id=cfg.entity_id)
        assert job.run_mode == "self_test_only"
        assert job.manual_run_source == "administrivia.collector_table.self_test"

    @pytest.mark.spec("req-tap-cares-runconfig-concurrency-8")
    def test_run_is_disabled_at_the_limit_and_names_the_blocking_run(self, collectors, monkeypatch):
        from tap_cares import services
        from tap_cares.run_record import AdmissionRefusal

        cfg = _make()
        blocking = uuid.uuid7()
        monkeypatch.setattr(services, "admission_blocker", lambda c, **kw: AdmissionRefusal(blocking, "within"))
        panel = _panel(CollectorTablePanelType, "cares-table")
        html = _html(CollectorTablePanelType, panel, CollectorTablePanelType.get_view_context(panel, _get(panel)))
        row = html.split(f'value="{cfg.entity_id}"')[2]  # after the Run form's configuration input
        assert "disabled" in row.split("</button>")[0]
        assert f"/administrivia/cares/run?entity_id={blocking}" in html

    @pytest.mark.spec("req-tap-cares-runconfig-web-3")
    def test_detail_page_runs_its_single_configuration(self, collectors):
        config_id = _seed_fixed(collectors["fixed"])
        panel = _panel(CollectorDetailPanelType, "cares-detail")
        CollectorDetailPanelType.handle_post(
            panel,
            _post(
                panel,
                {
                    "action": "run",
                    "collector_entity_id": str(collectors["fixed"].entity_id),
                    "run_configuration_entity_id": str(config_id),
                    "idempotency_key": "detail-key-0001",
                },
                f"?entity_id={collectors['fixed'].entity_id}",
            ),
        )
        assert CollectionJob.objects.get(idempotency_key="detail-key-0001").run_configuration_id == config_id


# --- web-4: the configuration column on job tables ---------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestConfigurationColumn:
    @pytest.mark.spec("req-tap-cares-runconfig-web-4")
    def test_run_history_links_the_revision_each_run_used(self, collectors):
        cfg = _make()
        job = run_collection(collectors["conf"], run_configuration=cfg)
        job.refresh_from_db()
        assert job.run_configuration_history_id is not None
        panel = _panel(CollectorDetailPanelType, "cares-detail")
        ctx = CollectorDetailPanelType.get_view_context(panel, _get(panel, f"?entity_id={collectors['conf'].entity_id}"))
        html = _html(CollectorDetailPanelType, panel, ctx)
        assert (
            f"/administrivia/cares/configuration?entity_id={cfg.entity_id}&amp;history_id={job.run_configuration_history_id}"
            in html
        )
        assert f"v{job.run_configuration_version}" in html

    @pytest.mark.spec("req-tap-cares-runconfig-web-4")
    def test_run_detail_shows_the_configuration(self, collectors):
        cfg = _make()
        job = run_collection(collectors["conf"], run_configuration=cfg)
        panel = _panel(RunDetailPanelType, "cares-run")
        ctx = RunDetailPanelType.get_view_context(panel, _get(panel, f"?entity_id={job.entity_id}"))
        assert ctx["job"]["configuration"]["entity_id"] == str(cfg.entity_id)
        assert ctx["job"]["configuration"]["bound"] is True


# --- web-1 / web-6: the configuration page -----------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestConfigurationPage:
    @pytest.mark.spec("req-tap-cares-runconfig-web-1")
    def test_page_shows_settings_ref_revisions_and_runs_with_their_revisions(self, collectors):
        cfg = _make("eu")
        first = run_collection(collectors["conf"], run_configuration=cfg)
        from tap_cares.services import update_run_configuration

        # An envelope not loaded at save time is not refused there (req-tap-cares-runconfig-credential);
        # its scope is the component's plugin's own (req-tap-cares-runconfig-credential-7).
        update_run_configuration(cfg.entity_id, settings={"regions": ["eu-central-1"]}, secret_ref=f"{SCOPE}:creds")
        panel = _panel(RunConfigurationDetailPanelType, "cares-config")
        ctx = RunConfigurationDetailPanelType.get_view_context(panel, _get(panel, f"?entity_id={cfg.entity_id}"))
        assert ctx["detail_error"] == ""
        html = _html(RunConfigurationDetailPanelType, panel, ctx)
        assert "eu-central-1" in html  # current settings
        assert f"{SCOPE}:creds" in html  # the ref, never the envelope
        assert len(ctx["revisions"]) >= 2
        first.refresh_from_db()
        run = next(r for r in ctx["runs"]["rows"] if r["entity_id"] == str(first.entity_id))
        assert first.run_configuration_history_id is not None
        assert run["history_id"] == first.run_configuration_history_id
        assert run["history_id"] in {r["history_id"] for r in ctx["revisions"]}
        assert "Edit configuration" in html

    @pytest.mark.spec("req-tap-cares-administrivia-configuration-page-5")
    def test_runs_table_pages_at_25(self, collectors):
        """Owner ruling 2026-11-29 (cares-config Q29): 25 runs a page, newest first."""
        from tap_plugin.administrivia.tap_cares.panels import run_configuration_detail as detail

        cfg = _make("eu")
        jobs = [run_collection(collectors["conf"], run_configuration=cfg) for _ in range(27)]
        assert detail.RUNS_PAGE_SIZE == 25
        panel = _panel(RunConfigurationDetailPanelType, "cares-config")
        first = RunConfigurationDetailPanelType.get_view_context(panel, _get(panel, f"?entity_id={cfg.entity_id}"))
        assert (len(first["runs"]["rows"]), first["runs"]["count"], first["runs"]["num_pages"]) == (25, 27, 2)
        assert first["runs"]["next_url"].endswith("&runs_page=2") and first["runs"]["previous_url"] == ""
        second = RunConfigurationDetailPanelType.get_view_context(
            panel, _get(panel, f"?entity_id={cfg.entity_id}&runs_page=2")
        )
        assert len(second["runs"]["rows"]) == 2
        shown = {r["entity_id"] for r in first["runs"]["rows"]} | {r["entity_id"] for r in second["runs"]["rows"]}
        assert shown == {str(j.entity_id) for j in jobs}
        html = _html(RunConfigurationDetailPanelType, panel, first)
        assert "Page 1 of 2" in html and "Older" in html

    @pytest.mark.spec("req-tap-cares-runconfig-web-4")
    def test_pinned_revision_shows_the_settings_the_run_used(self, collectors):
        cfg = _make("eu")
        job = run_collection(collectors["conf"], run_configuration=cfg)
        job.refresh_from_db()
        from tap_cares.services import update_run_configuration

        update_run_configuration(cfg.entity_id, settings={"regions": ["ap-south-1"]})
        panel = _panel(RunConfigurationDetailPanelType, "cares-config")
        ctx = RunConfigurationDetailPanelType.get_view_context(
            panel, _get(panel, f"?entity_id={cfg.entity_id}&history_id={job.run_configuration_history_id}")
        )
        assert ctx["pinned_revision"]["settings"] == {"regions": ["eu-west-1"]}

    @pytest.mark.spec("req-tap-cares-runconfig-web-1")
    def test_not_configurable_reads_not_configurable_and_offers_no_edit(self, collectors):
        config_id = _seed_fixed(collectors["fixed"])
        panel = _panel(RunConfigurationDetailPanelType, "cares-config")
        ctx = RunConfigurationDetailPanelType.get_view_context(panel, _get(panel, f"?entity_id={config_id}"))
        html = _html(RunConfigurationDetailPanelType, panel, ctx)
        assert "Not configurable" in html
        assert "runs without settings" in html
        assert "Edit configuration" not in html
        assert ctx["configuration"]["edit_url"] == ""

    @pytest.mark.spec("req-tap-cares-runconfig-web-6")
    def test_seeded_warning_names_the_source_on_the_page(self, collectors):
        cfg = _make("eu", seeded_by="plugin:administrivia_test")
        panel = _panel(RunConfigurationDetailPanelType, "cares-config")
        html = _html(
            RunConfigurationDetailPanelType,
            panel,
            RunConfigurationDetailPanelType.get_view_context(panel, _get(panel, f"?entity_id={cfg.entity_id}")),
        )
        assert "plugin:administrivia_test" in html
        assert "next boot" in html
        assert "create a new configuration" in html


def test_seeded_warning_names_conventions_and_keeps_unknown_values_verbatim() -> None:
    assert "the demo boot profile" in seeded_warning("boot_profile:demo")["text"]
    assert "the x plugin's seed" in seeded_warning("plugin:x")["text"]
    assert "'something-else'" in seeded_warning("something-else")["text"]
    assert seeded_warning("") is None
    # A not-configurable configuration can be neither edited nor joined by a second one.
    assert "create a new configuration" not in seeded_warning("plugin:x", not_configurable=True)["text"]


# --- web-2 / web-6: create and edit hosting ----------------------------------------------------


@pytest.mark.django_db
class TestEditor:
    @pytest.mark.spec("req-tap-cares-runconfig-web-6")
    def test_edit_form_of_a_seeded_configuration_warns_and_still_saves(self, collectors):
        cfg = _make("eu", seeded_by="boot_profile:demo")
        panel = _panel(RunConfigurationEditorPanelType, "cares-edit", {"mode": "edit"})
        query = f"?entity_id={cfg.entity_id}"
        ctx = RunConfigurationEditorPanelType.get_view_context(panel, _get(panel, query))
        html = _html(RunConfigurationEditorPanelType, panel, ctx)
        assert "boot_profile:demo" in html and "next boot" in html
        data = _form_data(ctx["form"])
        data["name"] = "eu renamed"
        response = RunConfigurationEditorPanelType.handle_post(panel, _post(panel, data, query))
        assert response.status_code == 204, response.content.decode()[:2000]
        assert response["HX-Redirect"].startswith(f"/administrivia/cares/configuration?entity_id={cfg.entity_id}")
        assert RunConfiguration.objects.get(entity_id=cfg.entity_id).name == "eu renamed"

    @pytest.mark.spec("req-tap-cares-runconfig-web-2")
    def test_create_saves_through_the_service_and_opens_the_page(self, collectors):
        panel = _panel(RunConfigurationEditorPanelType, "cares-new", {"mode": "create"})
        query = f"?component={CONF}"
        ctx = RunConfigurationEditorPanelType.get_view_context(panel, _get(panel, query))
        data = _form_data(ctx["form"])
        data["name"] = "made in the browser"
        # The create form offers no initial choice for either reconcile setting; the person picks.
        data["reconcile_authority"] = "false"
        data["reconcile_budget"] = "0"
        data.update(_regions_field(ctx["form"], "us-west-2"))
        response = RunConfigurationEditorPanelType.handle_post(panel, _post(panel, data, query))
        assert response.status_code == 204, response.content.decode()[:2000]
        created = RunConfiguration.objects.get(name="made in the browser")
        assert created.settings == {"regions": ["us-west-2"]}

    @pytest.mark.spec("req-tap-cares-runconfig-web-2")
    def test_a_service_refusal_shows_on_its_field(self, collectors, monkeypatch):
        from tap_cares.services import run_configuration as service

        def refuse(*a: Any, **kw: Any) -> Any:
            raise service.RunConfigurationRefused([("secret_ref", "names an envelope of a kind it does not declare")])

        monkeypatch.setattr(service, "create_run_configuration", refuse)
        import tap_cares.services as services_pkg

        monkeypatch.setattr(services_pkg, "create_run_configuration", refuse)
        panel = _panel(RunConfigurationEditorPanelType, "cares-new", {"mode": "create"})
        query = f"?component={CONF}"
        ctx = RunConfigurationEditorPanelType.get_view_context(panel, _get(panel, query))
        data = _form_data(ctx["form"])
        data["name"] = "refused"
        data["reconcile_authority"] = "false"
        data["reconcile_budget"] = "0"
        data.update(_regions_field(ctx["form"], "us-west-2"))
        response = RunConfigurationEditorPanelType.handle_post(panel, _post(panel, data, query))
        assert response.status_code == 200
        assert "names an envelope of a kind it does not declare" in response.content.decode()
        assert not RunConfiguration.objects.filter(name="refused").exists()

    @pytest.mark.spec("req-tap-cares-runconfig-web-1")
    def test_not_configurable_has_no_edit_form(self, collectors):
        config_id = _seed_fixed(collectors["fixed"])
        panel = _panel(RunConfigurationEditorPanelType, "cares-edit", {"mode": "edit"})
        ctx = RunConfigurationEditorPanelType.get_view_context(panel, _get(panel, f"?entity_id={config_id}"))
        assert "form" not in ctx
        assert "Not configurable" in ctx["editor_error"]

    def test_an_instance_must_declare_its_mode(self, collectors):
        panel = _panel(RunConfigurationEditorPanelType, "cares-edit-nomode", {})
        ctx = RunConfigurationEditorPanelType.get_view_context(panel, _get(panel))
        assert "config.mode" in ctx["editor_error"]


def _form_data(form: Any) -> dict[str, str]:
    """A POST body carrying each bound field's initial value, as a browser would send it."""
    data: dict[str, str] = {}
    for name, field in form.fields.items():
        value = form.initial.get(name, field.initial)
        if value is None or isinstance(value, (list, dict)):
            continue
        data[name] = str(value)
    return data


def _regions_field(form: Any, region: str) -> dict[str, str]:
    """The one settings field this schema draws (an array of strings), filled with one region."""
    names = [n for n in form.fields if n.startswith("settings__regions") or n == "settings_json"]
    assert names, list(form.fields)
    name = names[0]
    if name == "settings_json":
        return {name: json.dumps({"regions": [region]})}
    return {name: region}


# --- web-1 / web-5: the list ------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestList:
    @pytest.mark.spec("req-tap-cares-runconfig-web-1")
    @pytest.mark.spec("req-tap-cares-runconfig-web-5")
    def test_list_shows_every_configuration_with_core_status(self, collectors):
        cfg = _make("eu")
        fixed_id = _seed_fixed(collectors["fixed"])
        run_collection(collectors["conf"], run_configuration=cfg)
        panel = _panel(RunConfigurationListPanelType, "cares-configs")
        ctx = RunConfigurationListPanelType.get_view_context(panel, _get(panel))
        rows = {r["entity_id"]: r for r in ctx["config_rows"]}
        assert {str(cfg.entity_id), str(fixed_id)} <= set(rows)
        eu = rows[str(cfg.entity_id)]
        assert (eu["component"], eu["schema_version"], eu["valid"]) == (CONF, 1, True)
        assert eu["last_run"] and eu["last_run"]["outcome"] and eu["failure_streak"] == 0
        assert rows[str(fixed_id)]["not_configurable"] is True
        html = _html(RunConfigurationListPanelType, panel, ctx)
        assert "Failure streak" in html and "Not configurable" in html


# --- schedules target a configuration -----------------------------------------------------------


@pytest.mark.django_db
def test_schedule_target_resolves_through_the_configuration(collectors):
    from tap_cares.services.scheduler import create_schedule

    cfg = _make("eu")
    schedule = create_schedule(name="nightly eu", cron_expression="0 3 * * *", run_configuration=cfg)
    resolved = schedule_target(schedule)
    assert resolved["configuration"]["entity_id"] == str(cfg.entity_id)
    assert resolved["collector"].entity_id == collectors["conf"].entity_id
    assert resolved["problem"] == ""


# --- schedules that target an emitter's configuration ------------------------------------------
# An emitter schedule is legitimate (cares.schedule_emitters, req-tap-cares-runconfig-capabilities):
# the pages show the emitter, unlinked, never a misconfiguration; its runs are EmissionJobs reached by
# TRIGGERED_EMISSION and count toward the schedule's active runs.

EMITTER_KEY = f"{SCOPE}:outbound"


class ScheduledEmitter(EmitterBase):
    EMITTER_VERSION: ClassVar[int] = 1
    DEADLINE: ClassVar[timedelta] = timedelta(minutes=5)
    SECRET_KIND: ClassVar[str] = "administrivia_test_token"
    SECRET_SCHEMA: ClassVar[str] = "tap_plugin.administrivia.tests:outbound_secret.schema.json"
    RUN_CONFIGURATION = NOT_CONFIGURABLE
    OVERLAP_WITHIN_CONFIGURATION: ClassVar[bool] = False
    OVERLAP_ACROSS_CONFIGURATIONS: ClassVar[bool] = False
    SELF_TEST: ClassVar[Any] = NO_SELF_TEST

    def emit(self, ctx: Any) -> None:  # pragma: no cover - a dry run that fails at start never calls it
        return None


@pytest.fixture
def emitter_schedule():
    """A registered emitter, its seeded not-configurable configuration, and a schedule on it."""
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Group

    from tap_auth.actors import BOOTLOADER, acting_as, get_builtin_actor
    from tap_cares.registry import emitter_registry, reconcile_emitter_nodes, register_emitter
    from tap_cares.services.scheduler import create_schedule
    from tap_grid.caller_context import CallerContext
    from tap_grid.seed_scope import plugin_seed_scope
    from tap_grid.service_types import WriteOperation
    from tap_grid.services import write_batch

    saved = emitter_registry.all()
    emitter_registry._reset_for_testing()
    register_emitter(key="outbound", cls=ScheduledEmitter, scope=SCOPE, name="rc outbound", description="test")
    actor = get_builtin_actor(BOOTLOADER)
    with acting_as(actor):
        reconcile_emitter_nodes()
    emitter = Emitter.objects.get(emitter_registry=EMITTER_KEY)
    config_id = uuid.uuid7()
    with acting_as(actor), plugin_seed_scope(SCOPE):
        result = write_batch(
            [
                WriteOperation(
                    verb="create_node",
                    type_slug="run_configuration",
                    entity_id=config_id,
                    payload={"name": EMITTER_KEY, "configurability": "not_configurable", "settings": {}},
                ),
                WriteOperation(verb="create_edge", from_target=config_id, to_target=emitter.entity_id, edge_type="CONFIGURES"),
            ],
            caller_context=CallerContext(user=actor),
            batch_name="administrivia test seed: emitter",
            batch_description="the not-configurable configuration a plugin seed ships",
        )
    assert result.success, [r.errors for r in result.results]
    admin, _ = get_user_model().objects.get_or_create(username="u_admin_schedules")
    admin.groups.add(Group.objects.get(name="tap_admin"))
    with acting_as(admin):
        schedule = create_schedule(
            name="hourly outbound",
            cron_expression="0 * * * *",
            run_configuration=RunConfiguration.objects.get(entity_id=config_id),
            caller_context=CallerContext(user=admin),
        )
    yield {"schedule": schedule, "emitter": emitter, "config_id": config_id}
    emitter_registry._reset_for_testing(saved)


@pytest.mark.django_db
class TestEmitterSchedules:
    @pytest.mark.spec("req-tap-cares-administrivia-schedule-table-2")
    def test_target_is_the_emitter_not_a_problem(self, emitter_schedule):
        resolved = schedule_target(emitter_schedule["schedule"])
        assert resolved["problem"] == "" and resolved["collector"] is None
        assert resolved["emitter"] == {
            "entity_id": str(emitter_schedule["emitter"].entity_id),
            "name": "rc outbound",
            "registry_key": EMITTER_KEY,
            "available": True,
        }

    @pytest.mark.spec("req-tap-cares-administrivia-schedule-table-2")
    def test_table_row_shows_an_unlinked_emitter_and_is_not_misconfigured(self, emitter_schedule):
        from tap_plugin.administrivia.tap_cares.panels.schedule_table import ScheduleTablePanelType

        panel = _panel(ScheduleTablePanelType, "cares-schedules")
        ctx = ScheduleTablePanelType.get_view_context(panel, _get(panel))
        (row,) = [r for r in ctx["schedule_rows"] if r["entity_id"] == str(emitter_schedule["schedule"].entity_id)]
        assert row["misconfigured"] is False and row["target_emitter"]["registry_key"] == EMITTER_KEY
        html = _html(ScheduleTablePanelType, panel, ctx)
        assert "rc outbound" in html and 'class="tap-cares-schedules__kind">emitter<' in html
        assert "tap-cares-schedules__row--misconfig" not in html
        assert "no component" not in html and "no target" not in html

    @pytest.mark.spec("req-tap-cares-administrivia-schedule-detail-4")
    def test_detail_target_block_names_the_emitter(self, emitter_schedule):
        from tap_plugin.administrivia.tap_cares.panels.schedule_detail import ScheduleDetailPanelType

        panel = _panel(ScheduleDetailPanelType, "cares-schedule")
        query = f"?entity_id={emitter_schedule['schedule'].entity_id}"
        ctx = ScheduleDetailPanelType.get_view_context(panel, _get(panel, query))
        assert ctx["target"] is None and ctx["target_emitter"]["name"] == "rc outbound"
        html = _html(ScheduleDetailPanelType, panel, ctx)
        assert "<dt>Emitter</dt>" in html and EMITTER_KEY in html
        assert "Every fire will fail" not in html


@pytest.mark.django_db(transaction=True)
@pytest.mark.spec("req-tap-cares-administrivia-schedule-detail-4")
def test_an_emission_fire_reaches_fire_history_and_the_active_run_count(emitter_schedule, monkeypatch):
    """The scheduler's own tick fires the emitter; the fire's run is an EmissionJob by TRIGGERED_EMISSION."""
    from datetime import UTC, datetime

    from tap_plugin.administrivia.tap_cares import run_configurations as rc
    from tap_plugin.administrivia.tap_cares.panels.schedule_detail import ScheduleDetailPanelType

    from tap_auth.actors import SCHEDULER, acting_as, get_builtin_actor
    from tap_cares import run_record
    from tap_cares.models import EmissionJob
    from tap_cares.services.scheduler import evaluate_tick

    with acting_as(get_builtin_actor(SCHEDULER)):
        evaluate_tick(datetime(2026, 11, 29, 20, 0, tzinfo=UTC))
    jobs = list(EmissionJob.objects.filter(run_configuration_id=emitter_schedule["config_id"]))
    assert len(jobs) == 1, "the tick should have opened one emission"
    job_ids, _ = rc.schedule_runs(emitter_schedule["schedule"])
    assert str(jobs[0].entity_id) in {str(j) for j in job_ids}
    # Occupancy is core's predicate; hold this emission live through it, and the count follows.
    monkeypatch.setattr(run_record, "live_emission_jobs", lambda: EmissionJob.objects.all())
    assert rc.schedule_runs(emitter_schedule["schedule"])[1] == 1

    panel = _panel(ScheduleDetailPanelType, "cares-schedule")
    ctx = ScheduleDetailPanelType.get_view_context(panel, _get(panel, f"?entity_id={emitter_schedule['schedule'].entity_id}"))
    (fire,) = ctx["fires"]
    assert fire["job_entity_id"] == str(jobs[0].entity_id) and fire["job_is_emission"] is True
    assert fire["configuration"]["entity_id"] == str(emitter_schedule["config_id"])
    html = _html(ScheduleDetailPanelType, panel, ctx)
    assert f"/administrivia/cares/run?entity_id={jobs[0].entity_id}" not in html  # no emission run page yet


# --- failures stay in the server log --------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("which", ["list", "detail", "editor"])
def test_a_load_failure_never_renders_its_exception_text(collectors, monkeypatch, which):
    """An unexpected exception's text can carry internals; the page says the load failed, the log keeps why."""
    from tap_cares import services

    sentinel = "sentinel-sensitive-value"

    def boom(*a: Any, **kw: Any) -> Any:
        raise RuntimeError(sentinel)

    cfg = _make("eu")
    if which == "list":
        monkeypatch.setattr(services, "configuration_states", boom)
        panel = _panel(RunConfigurationListPanelType, "cares-configs")
        ctx = RunConfigurationListPanelType.get_view_context(panel, _get(panel))
        html = _html(RunConfigurationListPanelType, panel, ctx)
    elif which == "detail":
        monkeypatch.setattr(services, "configuration_state", boom)
        panel = _panel(RunConfigurationDetailPanelType, "cares-config")
        ctx = RunConfigurationDetailPanelType.get_view_context(panel, _get(panel, f"?entity_id={cfg.entity_id}"))
        html = _html(RunConfigurationDetailPanelType, panel, ctx)
    else:
        from tap_plugin.administrivia.tap_cares.panels import run_configuration_editor as editor

        monkeypatch.setattr(editor, "_descriptor", boom)
        panel = _panel(RunConfigurationEditorPanelType, "cares-edit", {"mode": "edit"})
        ctx = RunConfigurationEditorPanelType.get_view_context(panel, _get(panel, f"?entity_id={cfg.entity_id}"))
        html = _html(RunConfigurationEditorPanelType, panel, ctx)
    assert sentinel not in html
    assert "server log" in html

"""The plugin detail page lists the emitters a plugin ships, beside its collectors.

What a plugin ships has two halves: collectors bring data in, emitters send it out
(req-tap-cares-v0-emitter). The detail page listed only the first. These tests pin the second
half and its three states: listed, "ships no emitters", and not observable when the read fails.

Spec: specs/spec-administrivia-v0.md req-administrivia-v0-plugin-detail-panel,
req-administrivia-v0-plugin-facts.
"""

from __future__ import annotations

import types
from datetime import timedelta
from typing import Any, ClassVar

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.template.loader import render_to_string
from django.test import RequestFactory
from tap_plugin.administrivia import plugin_facts as pf
from tap_plugin.administrivia.panels.plugin_detail import PluginDetailPanelType

from tap_cares import NOT_CONFIGURABLE
from tap_cares.emitters.base import NO_SELF_TEST, EmitterBase
from tap_cares.models import Emitter
from tap_cares.registry import emitter_registry, reconcile_emitter_nodes, register_emitter
from tap_grid.caller_context import CallerContext, set_caller_context

pytestmark = pytest.mark.django_db

_OWN = "administrivia"
_KEY = f"{_OWN}:test_outbound"


class OutboundEmitter(EmitterBase):
    """A not-configurable emitter that never runs here: only its registration and node matter."""

    EMITTER_VERSION: ClassVar[int] = 1
    DEADLINE: ClassVar[timedelta] = timedelta(minutes=5)
    SECRET_KIND: ClassVar[str] = "administrivia_test_token"
    SECRET_SCHEMA: ClassVar[str] = "tap_plugin.administrivia.tests:outbound_secret.schema.json"
    RUN_CONFIGURATION = NOT_CONFIGURABLE
    OVERLAP_WITHIN_CONFIGURATION: ClassVar[bool] = False
    OVERLAP_ACROSS_CONFIGURATIONS: ClassVar[bool] = False
    SELF_TEST: ClassVar[Any] = NO_SELF_TEST

    def emit(self, ctx: Any) -> None:  # pragma: no cover - never run by these tests
        return None


@pytest.fixture
def an_emitter():
    """Register an emitter under this plugin's scope and materialize its node, as `ready()` + boot would."""
    from tap_auth.actors import BOOTLOADER, acting_as, get_builtin_actor

    saved = emitter_registry.all()
    emitter_registry._reset_for_testing()
    register_emitter(
        key="test_outbound", cls=OutboundEmitter, scope=_OWN, name="Outbound test emitter", description="test"
    )
    with acting_as(get_builtin_actor(BOOTLOADER)):
        reconcile_emitter_nodes()
    yield Emitter.objects.get(emitter_registry=_KEY)
    emitter_registry._reset_for_testing(saved)


def _authorize() -> None:
    user, _ = get_user_model().objects.get_or_create(username="u_admin_emitters")
    user.groups.add(Group.objects.get(name="tap_admin"))
    set_caller_context(CallerContext(user=user))


def _panel() -> object:
    return types.SimpleNamespace(entity_id="stub", slug="stub", name="Plugin Detail", config={})


def _context() -> dict[str, Any]:
    _authorize()
    return PluginDetailPanelType.get_view_context(_panel(), RequestFactory().get(f"/?slug={_OWN}"))


def _html(ctx: dict[str, Any]) -> str:
    return render_to_string(PluginDetailPanelType.view, {"panel": _panel(), **ctx})


@pytest.mark.spec("req-administrivia-v0-plugin-detail-panel-12")
def test_the_emitters_a_plugin_ships_are_listed_and_labelled(an_emitter) -> None:
    facts, reason = pf._emitters_for(_OWN)
    assert reason == ""
    (fact,) = [f for f in facts if f.registry_key == _KEY]
    assert (fact.name, fact.local_key, fact.run_count, fact.last_status_label) == (
        "Outbound test emitter",
        "test_outbound",
        0,
        "never run",
    )
    ctx = _context()
    assert [e.registry_key for e in ctx["emitters"]] == [_KEY]
    html = _html(ctx)
    assert "Emitters" in html
    assert "Outbound test emitter" in html and _KEY in html
    assert 'class="tap-pd__kind">emitter<' in html


@pytest.mark.spec("req-administrivia-v0-plugin-detail-panel-12")
def test_an_emitters_latest_run_is_read_through_has_emission_job(an_emitter) -> None:
    """The run half: a dry-run emission shows up as the emitter's last run, with its count."""
    import uuid

    from tap_auth.actors import BOOTLOADER, acting_as, get_builtin_actor
    from tap_cares.services import run_emission
    from tap_grid.seed_scope import plugin_seed_scope
    from tap_grid.service_types import WriteOperation
    from tap_grid.services import write_batch

    # Its one not-configurable configuration, written as its plugin's seed writes it.
    actor = get_builtin_actor(BOOTLOADER)
    config_id = uuid.uuid7()
    with acting_as(actor), plugin_seed_scope(_OWN):
        result = write_batch(
            [
                WriteOperation(
                    verb="create_node",
                    type_slug="run_configuration",
                    entity_id=config_id,
                    payload={"name": _KEY, "configurability": "not_configurable", "settings": {}},
                ),
                WriteOperation(
                    verb="create_edge", from_target=config_id, to_target=an_emitter.entity_id, edge_type="CONFIGURES"
                ),
            ],
            caller_context=CallerContext(user=actor),
            batch_name="administrivia test seed: emitter",
            batch_description="the not-configurable configuration a plugin seed ships",
        )
    assert result.success, [r.errors for r in result.results]
    _authorize()
    job = run_emission(an_emitter, dry_run=True, manual_run=True, manual_run_source="administrivia.tests")
    facts, reason = pf._emitters_for(_OWN)
    assert reason == ""
    (fact,) = [f for f in facts if f.registry_key == _KEY]
    job.refresh_from_db()
    from tap_plugin.administrivia.tap_cares.run_view import outcome_of

    # The last run reads as its outcome, from its conclusion once closed (req-tap-cares-run-conclusion).
    assert (fact.run_count, fact.last_status, fact.last_dry_run) == (1, outcome_of(job), True)
    assert fact.last_status_label == outcome_of(job)


@pytest.mark.spec("req-administrivia-v0-plugin-detail-panel-12")
def test_a_plugin_with_no_emitters_says_it_sends_nothing() -> None:
    """No `Emitter` node is scoped to this plugin in a fresh test database."""
    ctx = _context()
    assert ctx["emitters"] == []
    assert "Ships no emitters" in _html(ctx)


@pytest.mark.spec("req-administrivia-v0-plugin-detail-panel-12")
def test_a_failed_emitter_read_is_not_observable_never_ships_none(monkeypatch) -> None:
    """The third state: a read that failed must not render as "ships no emitters"."""

    class _Broken:
        def filter(self, *a: Any, **kw: Any) -> Any:
            raise RuntimeError("emitter table unreadable")

    monkeypatch.setattr(Emitter, "objects", _Broken())
    facts, reason = pf._emitters_for(_OWN)
    assert facts == [] and reason == pf.EMITTERS_UNREADABLE
    ctx = _context()
    assert ctx["facts"].unobservable.get("emitters") == pf.EMITTERS_UNREADABLE
    html = _html(ctx)
    assert "Emitters not observable" in html
    assert "Ships no emitters" not in html

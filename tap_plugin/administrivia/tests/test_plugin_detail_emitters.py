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
    user = get_user_model().objects.create_user(username="u_admin_emitters", password="x")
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

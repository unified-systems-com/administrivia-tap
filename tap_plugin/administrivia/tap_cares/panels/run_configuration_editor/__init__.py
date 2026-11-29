"""CARES Run Configuration Editor panel: hosts tap_cares's generic typed editor for create and edit.

One panel type, two instances (`config.mode` is "edit" or "create", required, no default):
  - edit:   /administrivia/cares/configuration/edit?entity_id=<uuid>
  - create: /administrivia/cares/configuration/new?component=<registry key>

The form is tap_cares's `RunConfigurationEditorDescriptor` (entity type `run_configuration`,
registered with tap_web's editor registry): one generic descriptor that builds a typed Django form
from the component's `CONFIG_SCHEMA` (req-tap-cares-runconfig-web-2). Saves go through the
descriptor, which writes through the configuration service; when the service refuses, the
descriptor adds its errors to the form by field and re-raises `RunConfigurationRefused`, and this
panel re-renders the bound form so each refusal shows beside its input.

A seeded configuration shows the seeded warning above the form and can still be saved
(req-tap-cares-runconfig-web-6). A `not_configurable` configuration has no edit form at all.

Spec: tap_cares/specs/spec-tap-cares-run-configuration.md req-tap-cares-runconfig-web-2, -6;
tap_cares/specs/spec-tap-cares-administrivia.md req-tap-cares-administrivia-configuration-edit.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, ClassVar

from django.http import HttpResponse
from django.shortcuts import render
from tap_plugin.administrivia.tap_cares.run_configurations import (
    component_configurability,
    configuration_url,
    create_url,
    seeded_warning,
)

from tap_cares.models import RunConfiguration

if TYPE_CHECKING:
    from django.http import HttpRequest

    from tap_web.models import Panel

logger = logging.getLogger(__name__)

ENTITY_TYPE = "run_configuration"
MODES = ("edit", "create")


def _descriptor() -> Any:
    from tap_web.registry import get_editor

    return get_editor(ENTITY_TYPE)


def _mode(panel: Panel) -> str:
    """The instance's declared mode. Required: an instance that names none is a seeding defect."""
    mode = (panel.config or {}).get("mode", "")
    if mode not in MODES:
        raise ValueError(f"panel {panel.slug!r} config.mode is {mode!r}; declare one of {MODES}")
    return mode


def _configurable_components() -> list[dict[str, str]]:
    """Collectors and emitters whose class declares a CONFIG_SCHEMA, for the create page's picker."""
    from tap_cares.models import Collector, Emitter

    out: list[dict[str, str]] = []
    for kind, rows in (
        ("collector", Collector.objects.order_by("name").values_list("name", "collector_registry")),
        ("emitter", Emitter.objects.order_by("name").values_list("name", "emitter_registry")),
    ):
        for name, key in rows:
            if component_configurability(key) == "configurable":
                out.append({"kind": kind, "name": name or key, "registry_key": key, "url": create_url(key)})
    return out


def _edit_context(entity_id: str, form: Any = None) -> dict[str, Any]:
    if not entity_id:
        return {"editor_error": "No entity_id provided. Open the editor from a configuration's page."}
    config = RunConfiguration.objects.select_related("entity").filter(entity_id=entity_id).first()
    if config is None:
        return {"editor_error": f"Run configuration '{entity_id}' not found, or it is retired."}
    base = {
        "mode": "edit",
        "configuration": {"entity_id": str(config.entity_id), "name": config.name, "url": configuration_url(config.entity_id)},
        "seeded": seeded_warning(config.seeded_by),
    }
    if config.configurability == "not_configurable":
        return {
            **base,
            "editor_error": "Not configurable: this component runs without settings, and its one configuration "
            "ships with its plugin. It has no edit.",
        }
    descriptor = _descriptor()
    if descriptor is None:
        return {**base, "editor_error": "No editor is registered for run configurations."}
    form_class = descriptor.get_form_class(config)
    extra = descriptor.get_extra_context(config)
    if form_class is None:
        reason = extra.get("run_configuration_no_form_reason") or "the editor offers none"
        return {**base, "editor_error": f"This configuration has no edit form: {reason}."}
    if form is None:
        form = form_class(initial=descriptor.get_editor_initial(config))
    from tap_cares.services import configuration_state

    key = configuration_state(config).component_registry_key
    return {
        **base,
        "form": form,
        "editor_template": descriptor.get_editor_template(config),
        "fallback_reason": extra.get("run_configuration_fallback_reason", ""),
        "create_url": create_url(key),
    }


def _create_context(component: str, form: Any = None) -> dict[str, Any]:
    base: dict[str, Any] = {"mode": "create", "component": component}
    if not component:
        return {**base, "components": _configurable_components()}
    configurability = component_configurability(component)
    if configurability != "configurable":
        return {
            **base,
            "editor_error": (
                f"{component} is not configurable: it runs with the one configuration its plugin ships."
                if configurability == "not_configurable"
                else f"{component} is not a registered collector or emitter, or its declaration was refused."
            ),
        }
    descriptor = _descriptor()
    if descriptor is None:
        return {**base, "editor_error": "No editor is registered for run configurations."}
    if form is None:
        form = descriptor.create_form_class(component)()
    return {**base, "form": form}


class RunConfigurationEditorPanelType:
    slug = "cares_run_configuration_editor"
    label = "CARES Run Configuration Editor"
    view = "administrivia/panels/run_configuration_editor.html"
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
            mode = _mode(panel)
        except ValueError as exc:  # the instance's own seeding defect, in words this module wrote
            return {"editor_error": str(exc)}
        try:
            if mode == "edit":
                return _edit_context(request.GET.get("entity_id", ""))
            return _create_context(request.GET.get("component", ""))
        except Exception:  # noqa: BLE001 - say so on the page, keep the detail in the server log
            logger.exception("[9d41] run configuration editor failed to load")
            return {"editor_error": "Could not load the editor. The server log has the detail (site 9d41)."}

    @classmethod
    def handle_post(cls, panel: Panel, request: HttpRequest) -> HttpResponse:
        """Validate and save through the descriptor; on success, send the browser to the page."""
        from tap_cares.services.run_configuration import RunConfigurationRefused

        mode = _mode(panel)
        descriptor = _descriptor()
        ctx: dict[str, Any]
        if mode == "edit":
            entity_id = request.GET.get("entity_id", "")
            ctx = _edit_context(entity_id)
            if "form" in ctx:
                config = RunConfiguration.objects.get(entity_id=entity_id)
                form = descriptor.get_form_class(config)(request.POST)
                if form.is_valid():
                    try:
                        descriptor.handle_save(form, config, request)
                    except RunConfigurationRefused:
                        pass  # the descriptor put each refusal on the form; show it bound
                    else:
                        return _redirect(configuration_url(entity_id))
                ctx = _edit_context(entity_id, form=form)
        else:
            component = request.GET.get("component", "")
            ctx = _create_context(component)
            if "form" in ctx:
                form = descriptor.create_form_class(component)(request.POST)
                if form.is_valid():
                    try:
                        created = descriptor.handle_create(form, component, request)
                    except RunConfigurationRefused:
                        pass
                    else:
                        return _redirect(configuration_url(created.entity_id))
                ctx = _create_context(component, form=form)
        return render(request, cls.view, {"panel": panel, **ctx})


def _redirect(url: str) -> HttpResponse:
    """A saved configuration opens its page: HTMX follows `HX-Redirect` with a full navigation."""
    response = HttpResponse(status=204)
    response["HX-Redirect"] = url
    return response

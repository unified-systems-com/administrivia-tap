"""No panel template holds an executable inline script.

TAP 0.10 serves every page with a content security policy whose `script-src` is `'self'` and a
per-response nonce (core `specs/spec-tap-serving.md`, `req-tap-serving-csp`). A panel arrives by
htmx as its own response, so an inline script in a panel template can never carry the page's
nonce and the browser refuses it without a word. A panel's JavaScript therefore lives in a
static file that starts from the markup. This test reads the template files as text, so it
needs no database and no rendered context.

A `<script type="application/json">` block is data, not code, and is allowed.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

PANEL_TEMPLATES = sorted(
    (Path(__file__).resolve().parent.parent / "templates" / "administrivia" / "panels").glob("**/*.html")
)
_SCRIPT_TAG = re.compile(r"<script\b([^>]*)>", re.IGNORECASE)
_DATA_TYPE = re.compile(r"""type\s*=\s*["']application/(?:json|ld\+json)["']""", re.IGNORECASE)
# Quoted or not: HTML accepts `onclick=go()` as readily as `onclick="go()"`.
_INLINE_HANDLER = re.compile(r"""\s(on[a-z]+|hx-on[:\w-]*)\s*=(?!=)""", re.IGNORECASE)


def test_there_are_panel_templates_to_check() -> None:
    assert PANEL_TEMPLATES, "no panel templates found: the check below would pass on nothing"


@pytest.mark.parametrize("template", PANEL_TEMPLATES, ids=lambda p: p.name)
def test_panel_template_has_no_executable_inline_script(template: Path) -> None:
    text = template.read_text(encoding="utf-8")
    executable = [m.group(0) for m in _SCRIPT_TAG.finditer(text) if not _DATA_TYPE.search(m.group(1))]
    assert not executable, f"{template.name} holds an executable <script>: {executable}"


@pytest.mark.parametrize("template", PANEL_TEMPLATES, ids=lambda p: p.name)
def test_panel_template_has_no_inline_event_handler(template: Path) -> None:
    text = template.read_text(encoding="utf-8")
    handlers = [m.group(1) for m in _INLINE_HANDLER.finditer(text)]
    assert not handlers, f"{template.name} holds inline event handlers: {handlers}"


@pytest.mark.parametrize(
    "markup",
    ['<b onclick="go()">', "<b onclick='go()'>", "<b onclick=go()>", "<b hx-on:click=go()>", '<b hx-on::after-settle="go()">'],
)
def test_the_handler_pattern_catches_quoted_and_unquoted_values(markup: str) -> None:
    assert _INLINE_HANDLER.search(markup), markup


@pytest.mark.parametrize("markup", ['<a class="on">', "{% if online == 1 %}", '<b data-on="x">', "<p>turn it on = done</p>"])
def test_the_handler_pattern_leaves_ordinary_markup_alone(markup: str) -> None:
    assert not _INLINE_HANDLER.search(markup), markup

"""Administrivia reads how a run went from core's conclusion and run report (spec-tap-cares-run.md).

The cut-over to the run convention and the run report (req-tap-cares-run-collection-job,
req-tap-cares-run-report, req-tap-cares-run-conclusion): a run's outcome is its conclusion, not its
status, so a run that finished its code but concluded `partial` must never read as a success, and a
`running` collection run whose task has not started reads as queued. The run page shows the
conclusion and its reason, each scope's terminal status, and the report's diagnostics, with the
report's exact counts even when its stored sample was capped.

These build unsaved run instances (no database): the view reads fields, never queries.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from django.template.loader import render_to_string
from tap_plugin.administrivia.tap_cares.run_view import is_good, outcome_of, outcome_pill, report_view, run_fields

from tap_cares.models import CollectionJob, EmissionJob

WHEN = datetime(2026, 12, 1, 9, 0, 0, tzinfo=UTC)


def _report(**over: Any) -> dict[str, Any]:
    empty = {"total": 0, "by_code": {}}
    report: dict[str, Any] = {
        "schema_version": "1",
        "scopes_declared": "declared",
        "summary": "collected 2 of 3 accounts",
        "scopes": [
            {"kind": "account", "key": "111111111111", "status": "complete"},
            {"kind": "account", "key": "222222222222", "status": "complete"},
            {"kind": "account", "key": "333333333333", "status": "failed", "reason": "access_denied"},
        ],
        "counts": {
            "diagnostics": {"info": empty, "warn": empty, "error": {"total": 7, "by_code": {"ACCESS_DENIED": 7}}},
            "component": {"accounts": 3},
        },
        "diagnostics": {
            "info": {"entries": [], "truncated": False, "dropped": 0},
            "warn": {"entries": [], "truncated": False, "dropped": 0},
            "error": {
                "entries": [
                    {
                        "site": "a1b2",
                        "message_code": "ACCESS_DENIED",
                        "message": "AssumeRole was refused",
                        "message_data": {"account": "333333333333"},
                    }
                ],
                "truncated": True,
                "dropped": 6,
            },
        },
        "pointers": {"completeness": "recorded"},
        "extensions": {},
    }
    report.update(over)
    return report


def _job(**fields: Any) -> CollectionJob:
    return CollectionJob(name="a run", **fields)


@pytest.mark.spec("req-tap-cares-run-conclusion")
def test_a_partial_run_reads_partial_and_is_not_a_success() -> None:
    job = _job(status="complete", conclusion="partial", conclusion_reason="scope_partial", report=_report())
    assert outcome_of(job) == "partial"
    assert is_good(job) is False
    fields = run_fields(job)
    assert (fields["pill"], fields["is_partial"], fields["is_failed"], fields["is_good"]) == (
        "warn",
        True,
        False,
        False,
    )
    assert fields["summary"] == "collected 2 of 3 accounts"
    assert fields["conclusion_reason"] == "scope_partial"


@pytest.mark.spec("req-tap-cares-run-conclusion")
def test_only_a_complete_conclusion_is_a_good_run() -> None:
    assert is_good(_job(status="complete", conclusion="complete")) is True
    assert outcome_of(_job(status="complete", conclusion="complete")) == "complete"
    # A run that closed complete but concluded failed did not do what it was asked.
    failed = _job(status="complete", conclusion="failed", conclusion_reason="scope_failed")
    assert (outcome_of(failed), is_good(failed), run_fields(failed)["pill"]) == ("failed", False, "err")


@pytest.mark.spec("req-tap-cares-runconfig-web-5")
def test_the_configuration_list_pill_reads_the_summarys_conclusion() -> None:
    """Core's RunStatusSummary carries the last run's conclusion; the list's pill reads it."""
    partial = outcome_pill("complete", "partial", "scope_partial")
    assert (partial["outcome"], partial["pill"], partial["is_good"], partial["conclusion_reason"]) == (
        "partial",
        "warn",
        False,
        "scope_partial",
    )
    assert outcome_pill("complete", "complete")["is_good"] is True
    assert outcome_pill("abandoned", "failed", "abandoned")["outcome"] == "abandoned"
    assert outcome_pill("running", "")["outcome"] == "running"


@pytest.mark.spec("req-tap-cares-run-collection-job")
def test_a_running_run_whose_task_has_not_started_reads_queued() -> None:
    assert outcome_of(_job(status="running", task_started_at=None)) == "queued"
    assert outcome_of(_job(status="running", task_started_at=WHEN)) == "running"
    assert run_fields(_job(status="running"))["is_running"] is True
    # An emission run records its task's start the same way (tap_cares/emission.py).
    assert outcome_of(EmissionJob(name="e", status="running", task_started_at=None)) == "queued"
    assert outcome_of(EmissionJob(name="e", status="running", task_started_at=WHEN)) == "running"


@pytest.mark.spec("req-tap-cares-run-mopup")
def test_an_abandoned_run_reads_abandoned_not_failed() -> None:
    job = _job(status="abandoned", conclusion="failed", conclusion_reason="abandoned", closed_by="mop_up")
    fields = run_fields(job)
    assert (fields["outcome"], fields["pill"], fields["is_failed"], fields["closed_by"]) == (
        "abandoned",
        "err",
        True,
        "mop_up",
    )


@pytest.mark.spec("req-tap-cares-run-report")
def test_the_report_view_carries_scopes_exact_counts_and_the_capped_sample() -> None:
    view = report_view(
        _job(status="complete", conclusion="partial", conclusion_reason="scope_partial", report=_report())
    )
    assert view["sealed"] is True
    assert [(s["key"], s["status"], s["pill"], s["reason"]) for s in view["scopes"]][-1] == (
        "333333333333",
        "failed",
        "err",
        "access_denied",
    )
    error = view["levels"]["error"]
    # Counts are the report's, exact; the sample kept one entry and dropped six.
    assert (error["total"], len(error["entries"]), error["dropped"]) == (7, 1, 6)
    assert error["entries"][0]["code"] == "ACCESS_DENIED" and '"account"' in error["entries"][0]["context"]
    assert view["component_counts"] == {"accounts": 3}


@pytest.mark.spec("req-tap-cares-run-report")
def test_a_running_run_has_no_report_yet() -> None:
    view = report_view(_job(status="running"))
    assert view["sealed"] is False and view["scopes"] == []
    assert all(level["total"] == 0 for level in view["levels"].values())
    assert run_fields(_job(status="running"))["summary"] == ""


@pytest.mark.django_db
@pytest.mark.spec("req-tap-cares-run-report")
def test_the_run_page_shows_conclusion_reason_scopes_and_the_truncation_marker() -> None:
    job = _job(
        status="complete",
        conclusion="partial",
        conclusion_reason="scope_partial",
        task_started_at=WHEN,
        finished_at=WHEN,
        report=_report(),
    )
    report = report_view(job)
    levels = report["levels"]
    html = render_to_string(
        "administrivia/panels/run_detail.html",
        {
            "panel": SimpleNamespace(entity_id="stub", slug="stub", name="Panel", config={}),
            "job": {"entity_id": "x", "name": "a run", **run_fields(job), "configuration": {"present": False}},
            "report": report,
            "counts": {lvl: levels[lvl]["total"] for lvl in levels} | {"grift_imported": 0, "grift_skipped": 0},
            "info_entries": [],
            "warn_entries": [],
            "error_entries": levels["error"]["entries"],
            "dropped": {lvl: levels[lvl]["dropped"] for lvl in levels},
            "detail_error": "",
        },
    )
    assert "tap-cares-pill--warn" in html and ">partial<" in html
    assert "scope_partial" in html
    assert "333333333333" in html and "access_denied" in html
    assert "Errors (7)" in html
    assert "6 more were counted but not stored" in html
    assert "collected 2 of 3 accounts" in html


# ---------------------------------------------------------------------------
# Progress in flight (req-tap-cares-run-progress, tap#1504)
# ---------------------------------------------------------------------------


def _publish(job: CollectionJob, **snap: Any) -> None:
    from tap_cares import run_progress

    run_progress.publish(str(job.entity_id), {"declared": None, "done": {}, "counts": {}, "updated_at": "", **snap})


@pytest.mark.spec("req-tap-cares-run-progress-6")
def test_a_running_run_shows_its_progress_so_far() -> None:
    import uuid

    job = _job(entity_id=uuid.uuid4(), status="running", task_started_at=WHEN)
    _publish(
        job,
        declared=7,
        done={"complete": 2, "partial": 2, "failed": 0, "not_attempted": 0},
        counts={"nodes": 1240},
        updated_at="2026-12-03T15:00:00+00:00",
    )
    progress = run_fields(job)["progress"]
    assert progress is not None
    assert progress["text"] == "4 of 7 scopes done · 2 partial · nodes 1,240"
    assert (progress["declared"], progress["finished"]) == (7, 4)


@pytest.mark.spec("req-tap-cares-run-progress-6")
def test_a_closed_run_never_shows_progress_even_if_an_entry_lingers() -> None:
    import uuid

    job = _job(entity_id=uuid.uuid4(), status="complete", conclusion="complete", report=_report())
    _publish(job, declared=3, done={"complete": 1}, counts={"nodes": 5})
    assert run_fields(job)["progress"] is None


@pytest.mark.spec("req-tap-cares-run-progress-6")
def test_a_running_run_with_no_entry_falls_back_to_running_alone() -> None:
    import uuid

    job = _job(entity_id=uuid.uuid4(), status="running", task_started_at=WHEN)
    fields = run_fields(job)
    assert fields["progress"] is None and fields["outcome"] == "running"


@pytest.mark.spec("req-tap-cares-run-progress-6")
def test_a_malformed_progress_entry_never_breaks_a_running_run() -> None:
    import uuid

    job = _job(entity_id=uuid.uuid4(), status="running", task_started_at=WHEN)
    from tap_cares import run_progress

    run_progress.publish(str(job.entity_id), {"declared": 3, "done": [1, 2], "counts": "nodes", "updated_at": 5})
    progress = run_fields(job)["progress"]
    assert progress is not None and progress["text"] == "0 of 3 scopes done"
    assert (progress["done"], progress["counts"]) == ({}, {})


@pytest.mark.django_db
@pytest.mark.spec("req-tap-cares-run-progress-6")
def test_the_run_page_shows_progress_and_refreshes_only_while_running() -> None:
    import uuid

    job = _job(entity_id=uuid.uuid4(), status="running", task_started_at=WHEN)
    _publish(job, declared=3, done={"complete": 1, "partial": 0, "failed": 0, "not_attempted": 0}, counts={"nodes": 9})

    def render(j: CollectionJob) -> str:
        report = report_view(j)
        levels = report["levels"]
        return render_to_string(
            "administrivia/panels/run_detail.html",
            {
                "panel": SimpleNamespace(entity_id="stub", slug="stub", name="Panel", config={}),
                "job": {"entity_id": str(j.entity_id), "name": "a run", **run_fields(j), "configuration": {"present": False}},
                "report": report,
                "counts": {lvl: levels[lvl]["total"] for lvl in levels} | {"grift_imported": 0, "grift_skipped": 0},
                "info_entries": [],
                "warn_entries": [],
                "error_entries": [],
                "dropped": {lvl: 0 for lvl in levels},
                "detail_error": "",
            },
        )

    running = render(job)
    assert "1 of 3 scopes done · nodes 9" in running
    assert 'hx-trigger="every 5s"' in running and f"entity_id={job.entity_id}" in running
    closed = render(_job(entity_id=uuid.uuid4(), status="complete", conclusion="complete", report=_report()))
    assert 'hx-trigger="every 5s"' not in closed
    assert "scopes done" not in closed

"""How a run node reads on Administrivia's pages, from core's run convention and run report.

One place turns a run (a `CollectionJob` or an `EmissionJob`) into the fields every CARES panel shows,
so the run list, the run page, the configuration pages and the collector table cannot disagree on what
a run's outcome was.

Core's rules (tap_cares/specs/spec-tap-cares-run.md):

- `status` is one of `running`, `complete`, `failed`, `abandoned` (req-tap-cares-run-lifecycle). A
  run whose task has not started is `running` with `task_started_at` empty, shown here as queued
  (req-tap-cares-run-collection-job).
- `conclusion` says whether the run did what it was asked: `complete`, `partial` or `failed`, with a
  `conclusion_reason` code for the last two; empty while running (req-tap-cares-run-conclusion). A
  good run is `conclusion == complete`; `status == complete` alone never means that
  (req-tap-cares-run-conclusion-9).
- `report` is the sealed run report: summary, scopes with terminal statuses, authoritative counts,
  a capped sample of diagnostics, pointers and extensions (req-tap-cares-run-report).

Nothing here writes, and nothing caps what it reads: the report's own cap is core's.
"""

from __future__ import annotations

import json
from typing import Any

from tap_cares.run_report import summary_of
from tap_cares.runs import RunConclusion, RunStatus

LEVELS = ("info", "warn", "error")

# The pill class for each outcome; the CSS classes are the existing tap-cares-pill variants.
_PILL = {
    "queued": "neutral",
    "running": "running",
    "complete": "ok",
    "partial": "warn",
    "failed": "err",
    "abandoned": "err",
}


def outcome_of(run: Any) -> str:
    """The one word a run's outcome reads as: queued, running, complete, partial, failed or abandoned.

    A terminal run reads as its conclusion, because that is what it achieved; an abandoned run reads as
    abandoned (its conclusion is always failed) so the reader sees it was closed from outside.
    """
    status = run.status
    if status == RunStatus.RUNNING.value:
        # Collection and emission runs both record when their task started (`task_started_at`).
        if hasattr(run, "task_started_at") and run.task_started_at is None:
            return "queued"
        return "running"
    if status == RunStatus.ABANDONED.value:
        return "abandoned"
    if status == RunStatus.FAILED.value:
        return "failed"
    return run.conclusion or status


def is_good(run: Any) -> bool:
    """A good run: it finished its code and concluded `complete` (req-tap-cares-run-conclusion)."""
    return run.status == RunStatus.COMPLETE.value and run.conclusion == RunConclusion.COMPLETE.value


def outcome_pill(status: str, conclusion: str, conclusion_reason: str = "") -> dict[str, Any]:
    """The outcome pill from a status and conclusion alone, for a read that carries no run node.

    The configuration list gets these from core's `RunStatusSummary` (`last_run_status`,
    `last_run_conclusion`, `last_run_conclusion_reason`), which does not say whether a running run's
    task has started, so a running run reads as running there, never queued.
    """
    if status == RunStatus.RUNNING.value:
        outcome = "running"
    elif status in (RunStatus.ABANDONED.value, RunStatus.FAILED.value):
        outcome = status
    else:
        outcome = conclusion or status
    return {
        "outcome": outcome,
        "pill": _PILL.get(outcome, "neutral"),
        "conclusion_reason": conclusion_reason,
        "is_good": status == RunStatus.COMPLETE.value and conclusion == RunConclusion.COMPLETE.value,
    }


def progress_view(run: Any) -> dict[str, Any] | None:
    """How far a running run has got, from core's advisory progress (req-tap-cares-run-progress).

    Only a run whose row is `running` shows progress; a closed run is read from its sealed report,
    and an entry outliving its run is never shown. None when there is no entry yet, so the page falls
    back to "running" alone. Progress is never the record: the sealed report replaces it at the close.
    """
    if run.status != "running":
        return None
    from tap_cares import run_progress

    # read() already swallows cache errors and returns a dict or None; a malformed entry's parts
    # are ignored here, so an advisory snapshot can never stop a running run's page from rendering.
    snap = run_progress.read(str(run.entity_id))
    if not isinstance(snap, dict) or not snap:
        return None
    raw_done = snap.get("done")
    raw_counts = snap.get("counts")
    done = {str(k): v for k, v in (raw_done if isinstance(raw_done, dict) else {}).items() if isinstance(v, int)}
    finished = sum(done.values())
    declared = snap.get("declared")
    counts = {str(k): v for k, v in (raw_counts if isinstance(raw_counts, dict) else {}).items() if isinstance(v, int)}
    parts: list[str] = []
    if isinstance(declared, int) and declared > 0:
        parts.append(f"{finished} of {declared} scopes done")
    for status in ("partial", "failed", "not_attempted"):
        if done.get(status):
            parts.append(f"{done[status]} {status.replace('_', ' ')}")
    parts.extend(f"{label} {value:,}" for label, value in sorted(counts.items()))
    return {
        "declared": declared,
        "finished": finished,
        "done": done,
        "counts": dict(sorted(counts.items())),
        "updated_at": snap.get("updated_at", ""),
        "text": " · ".join(parts),
    }


def run_fields(run: Any) -> dict[str, Any]:
    """The outcome fields every CARES panel shows for one run."""
    outcome = outcome_of(run)
    return {
        "status": run.status,
        "status_display": run.get_status_display(),
        "conclusion": run.conclusion,
        "conclusion_reason": run.conclusion_reason,
        "outcome": outcome,
        "pill": _PILL.get(outcome, "neutral"),
        "is_running": outcome in ("queued", "running"),
        "is_queued": outcome == "queued",
        "is_good": is_good(run),
        "is_partial": outcome == "partial",
        "is_failed": outcome in ("failed", "abandoned"),
        "closed_by": run.closed_by,
        "summary": summary_of(run),
        "progress": progress_view(run),
    }


def _pretty(data: Any) -> str:
    """Pretty-print a diagnostic's message_data for a <pre>; "" when there is none."""
    if not data:
        return ""
    try:
        return json.dumps(data, indent=2, sort_keys=True, default=str)
    except TypeError, ValueError:
        return repr(data)


def report_view(run: Any) -> dict[str, Any]:
    """The run report, shaped for the run page: scopes, diagnostics per level, counts, pointers.

    A running run has no report yet (`report == {}`), so every list is empty and `sealed` is False.
    Counts come from `counts.diagnostics`, which is exact even when the stored sample was capped;
    `dropped` says how many entries the sample left out.
    """
    report = run.report or {}
    counts = (report.get("counts") or {}).get("diagnostics") or {}
    sample = report.get("diagnostics") or {}
    levels: dict[str, dict[str, Any]] = {}
    for level in LEVELS:
        stored = sample.get(level) or {}
        entries = [
            {
                "site": e.get("site", ""),
                "code": e.get("message_code", ""),
                "message": e.get("message", ""),
                "context": _pretty(e.get("message_data")),
                "has_context": bool(e.get("message_data")),
            }
            for e in stored.get("entries") or []
            if isinstance(e, dict)
        ]
        levels[level] = {
            "entries": entries,
            "total": int((counts.get(level) or {}).get("total", len(entries))),
            "by_code": dict((counts.get(level) or {}).get("by_code") or {}),
            "dropped": int(stored.get("dropped", 0)),
        }
    scopes = [
        {
            "kind": s.get("kind", ""),
            "key": s.get("key", ""),
            "status": s.get("status", ""),
            "pill": {"complete": "ok", "partial": "warn", "failed": "err"}.get(s.get("status", ""), "neutral"),
            "reason": s.get("reason", ""),
            "message": s.get("message", ""),
        }
        for s in report.get("scopes") or []
        if isinstance(s, dict)
    ]
    return {
        "sealed": bool(report),
        "schema_version": report.get("schema_version", ""),
        "scopes_declared": report.get("scopes_declared", ""),
        "scopes": scopes,
        "levels": levels,
        "component_counts": dict(sorted(((report.get("counts") or {}).get("component") or {}).items())),
        "pointers": dict(report.get("pointers") or {}),
        "extensions": sorted((report.get("extensions") or {}).keys()),
    }

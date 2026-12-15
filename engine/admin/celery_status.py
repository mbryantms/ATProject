"""Permission-checked snapshots of worker activity with no task payloads in the UI."""

from __future__ import annotations

import ast
import json
import time
from typing import Any

from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest
from django.shortcuts import render
from django.urls import path
from django.utils.timezone import now

from .accounts import diagnostics

# How long (seconds) to wait for workers to respond to an inspect() ping.
# Redis ping is fast; keep this tight so the admin page never hangs the UI
# if workers are down.
_INSPECT_TIMEOUT = 2.0

# Small in-process cache for inspect() results so multiple admin widgets
# on the same page don't hammer the broker. Cached per-process; workers
# refresh roughly twice a second in practice, so 3s is a reasonable TTL.
_CACHE_TTL = 3.0
_cache: dict[str, tuple[float, Any]] = {}


def _cached_inspect(method: str):
    """Return inspect().<method>() with a tiny in-process cache."""
    from celery import current_app

    key = f"inspect:{method}"
    now_ts = time.monotonic()
    cached = _cache.get(key)
    if cached and (now_ts - cached[0]) < _CACHE_TTL:
        return cached[1]

    try:
        inspector = current_app.control.inspect(timeout=_INSPECT_TIMEOUT)
        value = getattr(inspector, method)() or {}
        expected_type = dict if method == "stats" else list
        value = {
            k: v
            for k, v in value.items()
            if isinstance(v, expected_type) and "error" not in v
        }
    except Exception:  # Broker details may contain credentials.
        value = {}

    _cache[key] = (now_ts, value)
    return value


def _humanize_duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    seconds = float(seconds)
    if seconds < 1:
        return f"{seconds * 1000:.0f} ms"
    if seconds < 60:
        return f"{seconds:.1f} s"
    if seconds < 3600:
        return f"{int(seconds // 60)}m {int(seconds % 60)}s"
    return f"{int(seconds // 3600)}h {int((seconds % 3600) // 60)}m"


def _short_task_name(name: str | None) -> str:
    if not name:
        return ""
    return name.rsplit(".", 1)[-1]


def can_inspect(user):
    return user.has_perm("engine.view_operations")


def _worker_tasks(snapshot):
    rows = []
    for worker, tasks in snapshot.items():
        for task in tasks or []:
            start = task.get("time_start")
            runtime = (time.time() - start) if start else None
            rows.append(
                {
                    "worker": worker,
                    "task_id": task.get("id", ""),
                    "task_short_name": _short_task_name(task.get("name")),
                    "runtime_seconds": runtime,
                    "runtime_human": _humanize_duration(runtime),
                }
            )
    return sorted(rows, key=lambda r: -(r["runtime_seconds"] or 0))


def _collect_worker_stats(stats) -> list[dict]:
    """Return per-worker pool / processed / load stats."""
    rows = []
    for worker, data in stats.items():
        if not isinstance(data, dict):
            continue
        pool = data.get("pool", {}) or {}
        total = data.get("total", {}) or {}
        rows.append(
            {
                "worker": worker,
                "pool_impl": pool.get("implementation", ""),
                "pool_size": pool.get("max-concurrency") or pool.get("processes"),
                "load_avg": data.get("load_avg") or data.get("loadavg") or [],
                "total_tasks": sum(total.values()) if isinstance(total, dict) else 0,
            }
        )
    rows.sort(key=lambda r: r["worker"])
    return rows


_ASSET_TASKS = {
    "engine.tasks." + name: "asset_id"
    for name in (
        "extract_metadata_async",
        "generate_renditions_async",
        "extract_video_poster_async",
        "generate_video_renditions_async",
        "finalize_presigned_upload",
    )
}
_ASSET_TASKS.update(
    {
        "engine.tasks.bulk_extract_metadata": "asset_ids",
        "engine.tasks.bulk_generate_renditions": "asset_ids",
    }
)


def _arguments(value):
    if not isinstance(value, str):
        return value
    if len(value) > 8192:
        return None
    try:
        return json.loads(value)
    except RecursionError:
        return None
    except ValueError:
        try:
            # Some Celery versions report the Python repr of a positional tuple.
            return ast.literal_eval(value)
        except ValueError, SyntaxError, RecursionError:
            return None


def _matches_asset(task, pk):
    field = _ASSET_TASKS.get(task.get("name"))
    if not field:
        return False
    args, kwargs = _arguments(task.get("args")), _arguments(task.get("kwargs"))
    value = (
        args[0]
        if isinstance(args, (tuple, list)) and args
        else (kwargs.get(field) if isinstance(kwargs, dict) else None)
    )
    ids = [value] if field == "asset_id" else value
    return isinstance(ids, (list, tuple)) and any(
        type(key) is int and key == pk for key in ids
    )


def active_tasks_for_asset(asset):
    if not asset or not asset.pk:
        return []
    return [
        {
            "task_short_name": _short_task_name(task["name"]),
            "runtime_human": _humanize_duration(
                time.time() - task["time_start"] if task.get("time_start") else None
            ),
        }
        for tasks in _cached_inspect("active").values()
        for task in tasks or []
        if _matches_asset(task, asset.pk)
    ]


def celery_status_view(request: HttpRequest):
    from .operations import publication_delays

    if not can_inspect(request.user):
        raise PermissionDenied
    if request.GET.get("refresh"):
        _cache.clear()

    stats = _cached_inspect("stats")
    active = _cached_inspect("active")
    reserved = _cached_inspect("reserved")
    known = set(stats) | set(active) | set(reserved)
    context = {
        **admin.site.each_context(request),
        **diagnostics(),
        "title": "Worker status",
        "delays": publication_delays(request, include_healthy=True),
        "now": now(),
        "workers": _collect_worker_stats(stats),
        "active_tasks": _worker_tasks(active),
        "reserved_tasks": _worker_tasks(reserved),
        "active_unknown": not active or bool(known.difference(active)),
        "reserved_unknown": not reserved or bool(known.difference(reserved)),
    }
    return render(request, "admin/celery_status.html", context)


# ---------------------------------------------------------------------------
# URL injection — append the view to admin.site.get_urls() at resolve time
# ---------------------------------------------------------------------------


def _install_urls_once() -> None:
    """Idempotently inject ``celery-status/`` into the admin URL tree.

    Wrapping ``admin.site.get_urls`` this way keeps the view accessible
    under the admin namespace (``admin:celery_status``) without forcing
    the project to adopt a custom ``AdminSite`` subclass.
    """
    if getattr(admin.site, "_celery_status_installed", False):
        return

    original_get_urls = admin.site.get_urls

    def patched_get_urls():
        from .operations import operation_urls

        custom = operation_urls(admin.site) + [
            path(
                "celery-status/",
                admin.site.admin_view(celery_status_view),
                name="celery_status",
            ),
        ]
        return custom + original_get_urls()

    admin.site.get_urls = patched_get_urls
    admin.site._celery_status_installed = True


_install_urls_once()

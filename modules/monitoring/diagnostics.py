"""Read-only runtime, log, analytics and deployment diagnostics."""

from __future__ import annotations

import json
import os
import platform
import re
import socket
import subprocess
import time
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

import psutil

from modules.config_loader import LOG_FILE
from modules.dbpool_manager import database_cursor
from modules.logging_config import read_log_tail
from modules.monitoring.file_access import PROJECT_ROOT
from modules.monitoring.tool_policy import _bounded, _redact_text, _safe_error

LOG_PATH = (PROJECT_ROOT / LOG_FILE).resolve()
LOG_HEADER = re.compile(
    r"^(?P<timestamp>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) - "
    r"(?P<logger>.*?) - (?P<level>DEBUG|INFO|WARNING|ERROR|CRITICAL) - "
    r"(?P<message>.*)$"
)

MODULE_TAG = re.compile(r"\[([^\]]+)\]")


def _process_snapshot(pid: int) -> dict[str, Any]:
    try:
        process = psutil.Process(pid)
        with process.oneshot():
            created_timestamp = process.create_time()
            return {
                "pid": pid,
                "status": process.status(),
                "uptime_seconds": max(0, int(time.time() - created_timestamp)),
                "started_at": datetime.fromtimestamp(created_timestamp).isoformat(timespec="seconds"),
                "cpu_percent": process.cpu_percent(interval=0.1),
                "memory_mb": round(process.memory_info().rss / 1024 / 1024, 1),
                "threads": process.num_threads(),
            }
    except (psutil.Error, ValueError) as exc:
        return {"pid": pid, "status": "unavailable", "error": _safe_error(exc)}


def get_runtime_status() -> dict[str, Any]:
    """Get current JiETNG process, host resource, disk, and log-file status."""
    monitor_pid = os.getenv("JIETNG_MONITOR_PID", "")
    try:
        pid = int(monitor_pid)
    except ValueError:
        pid = os.getppid()

    memory = psutil.virtual_memory()
    disk = psutil.disk_usage(str(PROJECT_ROOT))
    log_status: dict[str, Any] = {"exists": LOG_PATH.is_file()}
    if LOG_PATH.is_file():
        stat = LOG_PATH.stat()
        log_status.update(
            {
                "size_mb": round(stat.st_size / 1024 / 1024, 2),
                "updated_at": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
            }
        )

    return {
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "host": {
            "hostname": socket.gethostname(),
            "platform": f"{platform.system()} {platform.release()}",
            "cpu_percent": psutil.cpu_percent(interval=0.1),
            "memory_percent": memory.percent,
            "memory_used_gb": round(memory.used / 1024**3, 2),
            "memory_total_gb": round(memory.total / 1024**3, 2),
            "disk_percent": disk.percent,
            "disk_free_gb": round(disk.free / 1024**3, 2),
        },
        "process": _process_snapshot(pid),
        "log": log_status,
    }


def _read_log_records(max_lines: int = 5000) -> list[dict[str, Any]]:
    if not LOG_PATH.is_file():
        return []
    lines = read_log_tail(LOG_PATH, max_lines, max_bytes=4 * 1024**2).splitlines()

    records: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for raw_line in lines:
        line = raw_line.rstrip("\n")
        match = LOG_HEADER.match(line)
        if match:
            message = match.group("message")
            tag_match = MODULE_TAG.search(message)
            current = {
                "timestamp": match.group("timestamp"),
                "logger": match.group("logger"),
                "level": match.group("level"),
                "module": tag_match.group(1) if tag_match else "Uncategorized",
                "message": _redact_text(message),
                "traceback": [],
            }
            records.append(current)
        elif current is not None and line:
            current["traceback"].append(line)

    for record in records:
        if record["traceback"]:
            record["traceback"] = _redact_text("\n".join(record["traceback"]))[:4000]
        else:
            record.pop("traceback")
    return records


def inspect_logs(
    level: str = "",
    module: str = "",
    query: str = "",
    minutes: int = 1440,
    limit: int = 50,
) -> dict[str, Any]:
    """Search recent structured logs. Use level ERROR or CRITICAL to inspect failures."""
    normalized_level = level.strip().upper()
    if normalized_level not in {"", "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        return {"error": "Invalid level"}
    minutes = max(1, min(int(minutes), 10080))
    limit = max(1, min(int(limit), 100))
    cutoff = datetime.now() - timedelta(minutes=minutes)
    module_query = module.strip().lower()
    text_query = query.strip().lower()

    matched = []
    for record in _read_log_records():
        try:
            timestamp = datetime.strptime(record["timestamp"], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        if timestamp < cutoff:
            continue
        if normalized_level and record["level"] != normalized_level:
            continue
        if module_query and module_query not in record["module"].lower():
            continue
        if text_query and text_query not in json.dumps(record, ensure_ascii=False).lower():
            continue
        matched.append(record)

    selected = matched[-limit:]
    return {
        "filters": {
            "level": normalized_level or "all",
            "module": module or "all",
            "query": query,
            "minutes": minutes,
        },
        "matched": len(matched),
        "returned": len(selected),
        "levels": dict(Counter(item["level"] for item in matched)),
        "modules": dict(Counter(item["module"] for item in matched).most_common(20)),
        "records": selected,
    }


def _analytics_range(
    start_date: str,
    end_date: str,
    days: int,
) -> tuple[date | None, date | None, str | None]:
    try:
        end = date.fromisoformat(end_date) if end_date else date.today()
        if start_date:
            start = date.fromisoformat(start_date)
        else:
            days = max(1, min(int(days), 90))
            start = end - timedelta(days=days - 1)
    except (TypeError, ValueError):
        return None, None, "dates must use YYYY-MM-DD"
    if start > end:
        return None, None, "start_date must not be after end_date"
    if (end - start).days >= 90:
        return None, None, "date range cannot exceed 90 days"
    return start, end, None


def get_business_analytics(
    start_date: str = "",
    end_date: str = "",
    days: int = 7,
) -> dict[str, Any]:
    """Get daily service analytics for up to 90 days, including yesterday or any exact date.

    Returns DAU, first-time users, calls, sync outcomes, binds, imports/exports,
    event types, and image-command counts. No user identifiers or event metadata are returned.
    """
    start, end, range_error = _analytics_range(start_date, end_date, days)
    if range_error or start is None or end is None:
        return {"error": range_error or "invalid date range"}
    upper_bound = end + timedelta(days=1)
    try:
        with database_cursor() as (_, cursor):
            cursor.execute(
                """
                SELECT DATE(ts),
                       COUNT(DISTINCT CASE WHEN user_id IS NOT NULL THEN user_id END),
                       SUM(event_type='image_gen'),
                       SUM(event_type='line_webhook'),
                       SUM(event_type='record_export'),
                       SUM(event_type='record_import'),
                       COUNT(DISTINCT CASE WHEN event_type IN ('user_bind','user_rebind') THEN user_id END),
                       COUNT(DISTINCT CASE WHEN event_type='user_unbind' THEN user_id END),
                       SUM(event_type='sync_task'),
                       SUM(event_type='sync_task' AND JSON_UNQUOTE(JSON_EXTRACT(metadata, '$.success'))='true')
                FROM events
                WHERE ts >= %s AND ts < %s
                GROUP BY DATE(ts)
                ORDER BY DATE(ts)
                """,
                (start, upper_bound),
            )
            daily_rows = {str(row[0]): row[1:] for row in cursor.fetchall()}
            cursor.execute(
                """
                SELECT DATE(first_bind), COUNT(*)
                FROM (
                    SELECT user_id, MIN(ts) AS first_bind
                    FROM events
                    WHERE event_type='user_bind' AND user_id IS NOT NULL
                    GROUP BY user_id
                ) first_events
                WHERE first_bind >= %s AND first_bind < %s
                GROUP BY DATE(first_bind)
                """,
                (start, upper_bound),
            )
            new_users = {str(row[0]): int(row[1]) for row in cursor.fetchall()}
            cursor.execute(
                "SELECT event_type, COUNT(*) FROM events WHERE ts >= %s AND ts < %s "
                "GROUP BY event_type ORDER BY COUNT(*) DESC",
                (start, upper_bound),
            )
            event_types = {str(name): int(count) for name, count in cursor.fetchall()}
            cursor.execute(
                "SELECT JSON_UNQUOTE(JSON_EXTRACT(metadata, '$.command')), COUNT(*) "
                "FROM events WHERE event_type='image_gen' AND ts >= %s AND ts < %s "
                "GROUP BY JSON_UNQUOTE(JSON_EXTRACT(metadata, '$.command')) "
                "ORDER BY COUNT(*) DESC LIMIT 30",
                (start, upper_bound),
            )
            commands = [
                {"command": command or "unknown", "count": int(count)} for command, count in cursor.fetchall()
            ]
            cursor.execute(
                "SELECT COUNT(DISTINCT user_id) FROM events "
                "WHERE user_id IS NOT NULL AND ts >= %s AND ts < %s",
                (start, upper_bound),
            )
            active_users = int((cursor.fetchone() or [0])[0])
    except Exception as exc:
        return {"available": False, "error": _safe_error(exc)}

    series = []
    current = start
    while current <= end:
        key = str(current)
        row = daily_rows.get(key, (0,) * 9)
        sync_total = int(row[7] or 0)
        sync_success = int(row[8] or 0)
        series.append(
            {
                "date": key,
                "dau": int(row[0] or 0),
                "new_users": new_users.get(key, 0),
                "image_calls": int(row[1] or 0),
                "webhook_messages": int(row[2] or 0),
                "record_exports": int(row[3] or 0),
                "record_imports": int(row[4] or 0),
                "bindings": int(row[5] or 0),
                "unbinds": int(row[6] or 0),
                "sync_total": sync_total,
                "sync_success": sync_success,
                "sync_success_rate": round(sync_success / sync_total * 100, 1) if sync_total else 0.0,
            }
        )
        current += timedelta(days=1)
    return {
        "range": {"start": str(start), "end": str(end), "days": len(series)},
        "active_users": active_users,
        "daily": series,
        "event_types": event_types,
        "image_commands": commands,
    }


def get_user_data(user_id: str, fields: list[str] | None = None) -> dict[str, Any]:
    """Get one user's stored data with credentials, secrets, cookies, and tokens redacted."""
    user_id = user_id.strip()
    if not user_id or len(user_id) > 128:
        return {"error": "Invalid user_id"}
    try:
        with database_cursor() as (_, cursor):
            cursor.execute("SELECT data FROM users WHERE user_id = %s", (user_id,))
            row = cursor.fetchone()
    except Exception as exc:
        return {"available": False, "user_id": user_id, "error": _safe_error(exc)}
    user = json.loads(row[0]) if row and isinstance(row[0], str) else (row[0] if row else None)
    if user is None:
        return {"exists": False, "user_id": user_id}

    selected: dict[str, Any]
    if fields:
        requested = [str(field) for field in fields[:20]]
        selected = {field: user[field] for field in requested if field in user}
    else:
        selected = user
    return {
        "exists": True,
        "user_id": user_id,
        "available_fields": sorted(str(key) for key in user.keys()),
        "data": _bounded(selected),
    }


def check_database() -> dict[str, Any]:
    """Check database connectivity and return non-sensitive server and table status."""
    started = time.monotonic()
    try:
        with database_cursor() as (_, cursor):
            cursor.execute("SELECT DATABASE(), VERSION()")
            database_name, version = cursor.fetchone()
            cursor.execute("SHOW TABLES")
            tables = sorted(row[0] for row in cursor.fetchall())
        return {
            "healthy": True,
            "latency_ms": round((time.monotonic() - started) * 1000, 1),
            "database": database_name,
            "server_version": version,
            "tables": tables,
        }
    except Exception as exc:
        return {
            "healthy": False,
            "latency_ms": round((time.monotonic() - started) * 1000, 1),
            "error": _safe_error(exc),
        }


def _git(*args: str) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    return completed.stdout.strip() if completed.returncode == 0 else ""


def get_deployment_status() -> dict[str, Any]:
    """Get the deployed Git revision, branch, last commit, and changed file names."""
    changed = [line for line in _git("status", "--short").splitlines() if line]
    return {
        "branch": _git("branch", "--show-current") or "detached",
        "revision": _git("rev-parse", "--short", "HEAD") or "unknown",
        "last_commit": _git("log", "-1", "--format=%cI %s") or "unknown",
        "dirty": bool(changed),
        "changed_files": changed[:50],
    }


def query_developer_data(
    operation: str,
    user_id: str = "",
    query: str = "",
    days: int = 30,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Read the user directory, permission requests, or a user's activity without an API token.

    Operations: list_users, permission_requests, or user_activity. list_users supports
    query matching a user ID or nickname. All credentials and token-like fields are redacted.
    """
    operation = operation.strip().lower()
    allowed_operations = {"list_users", "permission_requests", "user_activity"}
    if operation not in allowed_operations:
        return {
            "error": "Unsupported operation",
            "allowed_operations": sorted(allowed_operations),
        }
    if operation != "list_users" and not user_id.strip():
        return {"error": "user_id is required for this operation"}
    user_id = user_id.strip()
    query = query.strip()
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    days = max(1, min(int(days), 90))
    try:
        with database_cursor() as (_, cursor):
            if operation == "list_users":
                if query:
                    wildcard = f"%{query}%"
                    condition = (
                        "WHERE user_id LIKE %s OR JSON_UNQUOTE(JSON_EXTRACT(data, '$.nickname')) LIKE %s"
                    )
                    args = (wildcard, wildcard)
                else:
                    condition = ""
                    args = ()
                cursor.execute(f"SELECT COUNT(*) FROM users {condition}", args)
                total = int(cursor.fetchone()[0])
                cursor.execute(
                    f"SELECT user_id, data FROM users {condition} ORDER BY user_id LIMIT %s OFFSET %s",
                    (*args, limit, offset),
                )
                users = []
                for row_user_id, raw_data in cursor.fetchall():
                    data = json.loads(raw_data) if isinstance(raw_data, str) else raw_data
                    users.append(
                        {
                            "user_id": row_user_id,
                            "nickname": data.get("nickname", "") if isinstance(data, dict) else "",
                        }
                    )
                return {
                    "transport": "internal",
                    "operation": operation,
                    "query": query,
                    "total": total,
                    "offset": offset,
                    "returned": len(users),
                    "users": users,
                }

            if operation == "user_activity":
                cursor.execute("SELECT 1 FROM users WHERE user_id = %s", (user_id,))
                if not cursor.fetchone():
                    return {
                        "transport": "internal",
                        "operation": operation,
                        "user_id": user_id,
                        "exists": False,
                    }
                cursor.execute(
                    "SELECT DATE(ts), event_type, COUNT(*) FROM events "
                    "WHERE user_id = %s AND ts >= DATE_SUB(NOW(), INTERVAL %s DAY) "
                    "GROUP BY DATE(ts), event_type ORDER BY DATE(ts), event_type",
                    (user_id, days),
                )
                daily: dict[str, dict[str, int]] = {}
                for event_date, event_type, count in cursor.fetchall():
                    daily.setdefault(str(event_date), {})[str(event_type)] = int(count)
                cursor.execute(
                    "SELECT ts, event_type, metadata FROM events "
                    "WHERE user_id = %s AND ts >= DATE_SUB(NOW(), INTERVAL %s DAY) "
                    "ORDER BY ts DESC LIMIT %s",
                    (user_id, days, limit),
                )
                recent = []
                for timestamp, event_type, metadata in cursor.fetchall():
                    if isinstance(metadata, str):
                        try:
                            metadata = json.loads(metadata)
                        except json.JSONDecodeError:
                            metadata = None
                    recent.append(
                        {
                            "timestamp": timestamp.isoformat(timespec="seconds"),
                            "event_type": event_type,
                            "metadata": _bounded(metadata),
                        }
                    )
                return {
                    "transport": "internal",
                    "operation": operation,
                    "user_id": user_id,
                    "exists": True,
                    "days": days,
                    "daily": daily,
                    "recent": recent,
                }

            cursor.execute("SELECT data FROM users WHERE user_id = %s", (user_id,))
            row = cursor.fetchone()
        if not row:
            return {"transport": "internal", "operation": operation, "exists": False}
        data = json.loads(row[0]) if isinstance(row[0], str) else row[0]
        requests_data = data.get("perm_requests", []) if isinstance(data, dict) else []
        return {
            "transport": "internal",
            "operation": operation,
            "user_id": user_id,
            "count": len(requests_data),
            "requests": _bounded(requests_data),
        }
    except Exception as exc:
        return {"transport": "internal", "operation": operation, "error": _safe_error(exc)}

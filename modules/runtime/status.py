"""Service health for chat status commands and admin overview."""

import os
import platform
import socket
import threading
from datetime import datetime

import psutil

from modules.config_loader import DXDATA_FILE, PORT, read_dxdata
from modules.event_tracker import get_business_stats
from modules.memory_manager import get_process_memory_stats
from modules.runtime.workers import (
    MAX_QUEUE_SIZE,
    image_queries,
    image_tasks,
    task_counts,
    task_tracking,
    task_tracking_lock,
    web_tasks,
)
from modules.task_runtime import summarize_task_activity
from modules.user_db import get_user_field, user_region_counts

SERVICE_START_TIME = datetime.now()


def _uptime() -> str:
    elapsed = datetime.now() - SERVICE_START_TIME
    hours, remainder = divmod(elapsed.seconds, 3600)
    return f"{elapsed.days}d {hours}h {remainder // 60}m"


def bot_status_data(user_id):
    # 用户版本（影响读哪份 dxdata）
    ver = get_user_field(user_id, "version", "jp") if user_id else "jp"

    # 楽曲データ：曲数 + 文件 mtime
    catalog_path = DXDATA_FILE
    try:
        songs, _ = read_dxdata(ver)
        song_count = len(songs)
        if getattr(songs, "root", None):
            catalog_path = songs.root / "index.json"
    except Exception:
        song_count = 0
    try:
        dxdata_date = datetime.fromtimestamp(os.path.getmtime(catalog_path)).strftime("%Y-%m-%d")
    except Exception:
        dxdata_date = "N/A"

    # 今日任务数 = image_gen + sync_cmd（复用 business_stats 30s 缓存）
    bs = get_business_stats()
    tasks_today = bs.get("today_image_calls", 0) + bs.get("today_sync_cmd_calls", 0)

    return dict(
        uptime_str=_uptime(),
        region="intl" if ver == "intl" else "jp",
        image_queue_size=image_tasks.queue.qsize() + image_queries.queue.qsize(),
        web_queue_size=web_tasks.queue.qsize(),
        tasks_today=tasks_today,
        song_count=song_count,
        dxdata_date=dxdata_date,
        user_id=user_id,
    )


def build_admin_overview_stats(force_refresh=False):
    """Build compact metrics for the admin console overview."""
    total_users, jp_users, intl_users = user_region_counts()

    cpu_percent = round(psutil.cpu_percent(interval=0.1), 1)
    cpu_count = psutil.cpu_count()
    memory = psutil.virtual_memory()
    process_memory_stats = get_process_memory_stats()

    task_stats = task_counts()

    stats = {
        'total_users': total_users,
        'jp_users': jp_users,
        'intl_users': intl_users,
        'cpu_percent': cpu_percent,
        'cpu_count_total': cpu_count,
        'memory_percent': round(memory.percent, 1),
        'memory_used_gb': round(memory.used / (1024**3), 1),
        'total_memory': round(memory.total / (1024**3), 1),
        **process_memory_stats,
        'uptime': _uptime(),
        'python_version': platform.python_version(),
        'platform': f"{platform.system()} {platform.release()}",
        'hostname': socket.gethostname(),
        'port': PORT,
        'image_queue_size': image_tasks.queue.qsize(),
        'image_query_queue_size': image_queries.queue.qsize(),
        'web_queue_size': web_tasks.queue.qsize(),
        'max_queue_size': MAX_QUEUE_SIZE,
        'thread_count': threading.active_count(),
        'total_tasks_processed': task_stats['tasks_processed'],
        'total_tasks_failed': task_stats['tasks_failed'],
        'total_tasks_timed_out': task_stats['tasks_timed_out'],
        **summarize_task_activity(task_tracking, task_tracking_lock),
        'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
    }
    stats.update(get_business_stats(force_refresh=force_refresh))
    return stats

"""Process-wide shared task lanes, completion counters and error replies."""

import logging
import os
import queue
import threading

from modules.runtime.errors import notify_admins_error, notify_on_error
from modules.task_runtime import TaskOutcome, execute_task, queue_worker

logger = logging.getLogger(__name__)

MAX_QUEUE_SIZE = 10
MAX_CONCURRENT_IMAGE_TASKS = 5  # 图片生成并发数
IMAGE_QUERY_MAX_CONCURRENT_TASKS = int(
    os.getenv("IMAGE_QUERY_MAX_CONCURRENT_TASKS", "1")
)  # 图片查询/识别并发数
WEB_MAX_CONCURRENT_TASKS = 2  # 网络任务并发数
TASK_TIMEOUT_SECONDS = 120

# 使用字典存储统计数据,避免 global 变量问题
STATS = {
    'tasks_processed': 0,
    'tasks_failed': 0,
    'tasks_timed_out': 0,
}
stats_lock = threading.Lock()  # 保护统计数据的线程锁

# 任务队列追踪
task_tracking = {
    'running': [],
    'queued': [],
    'completed': [],  # 存储已完成的任务 (最多保留20个)
}
task_tracking_lock = threading.Lock()
MAX_COMPLETED_TASKS = 20  # 最多保留20个已完成任务


def count_sync_reply():
    with stats_lock:
        STATS['tasks_processed'] += 1


def task_counts():
    with stats_lock:
        return dict(STATS)


def _complete_task(func, outcome: TaskOutcome):
    with stats_lock:
        STATS["tasks_processed"] += 1
        if outcome.status == "failed":
            STATS["tasks_failed"] += 1
        elif outcome.status == "timed_out":
            STATS["tasks_timed_out"] += 1
        logger.info(
            "[Task] Finished: function=%s, status=%s, duration=%.3fs, total=%s",
            func.__name__,
            outcome.status,
            outcome.duration,
            STATS["tasks_processed"],
        )


def _report_failure(func, error, context, traceback_text):
    notify_admins_error(
        error_title=f"Task Execution Failed: {func.__name__}",
        error_details=f"{type(error).__name__}: {error}\n{traceback_text}",
        context={"Task": func.__name__},
        user_id=context.user_id,
    )


def _execute_queued_task(item, semaphore):
    func, args, *options = item
    task_id = options[0] if options else None
    on_error = options[1] if len(options) > 1 else _report_failure
    execute_task(
        func,
        args,
        semaphore,
        task_id=task_id,
        tracking=task_tracking,
        tracking_lock=task_tracking_lock,
        max_completed=MAX_COMPLETED_TASKS,
        timeout=TASK_TIMEOUT_SECONDS,
        logger=logger,
        on_error=on_error,
        on_complete=_complete_task,
    )


class TaskLane:
    """One bounded queue and its worker pool. Timed-out tasks retain their slot until exit."""

    def __init__(self, name: str, concurrency: int, thread_prefix: str, worker_name: str, error_title: str):
        self.name = name
        self.concurrency = concurrency
        self.thread_prefix = thread_prefix
        self.queue = queue.Queue(maxsize=MAX_QUEUE_SIZE)
        self.capacity = threading.Semaphore(concurrency)
        self.run_item = notify_on_error(error_title, context={"Worker": worker_name}, reraise=False)(
            self._run
        )

    def _run(self, item):
        _execute_queued_task(item, self.capacity)

    def start(self):
        for index in range(1, self.concurrency + 1):
            threading.Thread(
                target=queue_worker,
                args=(self.queue, self.run_item),
                daemon=True,
                name=f"{self.thread_prefix}-{index}",
            ).start()


image_tasks = TaskLane(
    "image", MAX_CONCURRENT_IMAGE_TASKS, "ImageWorker", "image_worker", "Image Task Worker Error"
)
image_queries = TaskLane(
    "image_query",
    IMAGE_QUERY_MAX_CONCURRENT_TASKS,
    "ImageQueryWorker",
    "image_query_worker",
    "Image Query Worker Error",
)
web_tasks = TaskLane(
    "web", WEB_MAX_CONCURRENT_TASKS, "WebTaskWorker", "webtask_worker", "Web Task Worker Error"
)


def start_workers():
    for lane in (image_tasks, image_queries, web_tasks):
        lane.start()
    logger.info(
        "[System] Workers started: image=%s, image_query=%s, web=%s",
        image_tasks.concurrency,
        image_queries.concurrency,
        web_tasks.concurrency,
    )

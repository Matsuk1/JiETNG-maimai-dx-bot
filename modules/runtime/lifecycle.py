"""Start the process services once and release managed resources on exit."""

import atexit
import logging
import threading
import traceback

import modules.user_manager as user_manager_module
from modules.api.developer_api import cleanup_api_sync_locks
from modules.config_loader import DXDATA_FILE, DXDATA_URL, load_user
from modules.dbpool_manager import close_pool
from modules.devtoken_manager import flush_dev_tokens, save_dev_tokens
from modules.dxdata_manager import start_weekly_update_scheduler as start_dxdata_weekly_update
from modules.event_tracker import shutdown_event_tracker
from modules.export_manager import shutdown_periodic_cleanup as shutdown_export_cleanup
from modules.export_manager import start_periodic_cleanup as start_export_cleanup
from modules.images.upload import start_periodic_cleanup as start_image_cleanup
from modules.line_messenger import notify_admins_error
from modules.memory_manager import cleanup_user_caches, memory_manager
from modules.notice_manager import load_tip_ad_data
from modules.runtime.workers import start_workers
from modules.score_recognition.recognizer import cleanup_score_recognizer_memory, initialize_score_recognizer
from modules.system_checker import clean_unbound_users, run_system_check
from modules.task_runtime import cleanup_rate_limiter_tracking

logger = logging.getLogger(__name__)

_runtime_started = False
_runtime_lock = threading.Lock()
_runtime_atexit_registered = False
_runtime_shutdown = False


def shutdown_runtime():
    global _runtime_shutdown

    with _runtime_lock:
        if _runtime_shutdown:
            return
        _runtime_shutdown = True

    save_dev_tokens(force=True)
    shutdown_event_tracker()
    shutdown_export_cleanup()
    memory_manager.stop()
    close_pool()
    logger.info("[System] Runtime resources stopped")


def custom_cleanup():
    """Release idle caches, expire unbound accounts and flush developer tokens."""
    try:
        # 清理用户昵称缓存
        cleaned_nicknames = cleanup_user_caches(user_manager_module)

        # 清理频率限制追踪数据
        cleaned_rate_limits = cleanup_rate_limiter_tracking()

        # 清理空闲的 API 同步锁
        cleaned_api_sync_locks = cleanup_api_sync_locks()

        cleaned_score_ocr = cleanup_score_recognizer_memory()

        # 清理未绑定的用户（没有 sega_id 或 sega_pwd）
        cleanup_result = clean_unbound_users()
        cleaned_unbound_users = cleanup_result.get('deleted_count', 0)

        # 刷新 dev tokens 缓存到磁盘
        flush_dev_tokens()

        logger.info(
            "[System] Cleanup complete: nicknames=%s, rate_limits=%s, api_sync_locks=%s, "
            "score_ocr=%s, unbound_users=%s",
            cleaned_nicknames,
            cleaned_rate_limits,
            cleaned_api_sync_locks,
            cleaned_score_ocr,
            cleaned_unbound_users,
        )
    except Exception:
        logger.exception("[System] Custom cleanup failed")


def _run_startup_checks():
    try:
        # 读取用户数据
        logger.info("[System] → Loading user list...")
        load_user()

        # 加载 tip/ad 数据
        logger.info("[System] → Loading tip/ad data...")
        load_tip_ad_data()

        system_check_results = run_system_check()

        # 如果有关键问题，显示警告
        if system_check_results["overall_status"] == "WARNING":
            logger.info("[System] ⚠ System check found some issues")
            logger.info("[System] → Check logs for details")
        else:
            logger.info("[System] ✓ System check passed")

    except Exception as e:
        logger.info(f"[System] ⚠ System check failed: error={e}")
        logger.info("[System] → Continuing startup anyway...")


def _warm_services():
    try:
        logger.info("[Recognize] → Initializing OCR engine...")
        initialize_score_recognizer()
        logger.info("[Recognize] ✓ OCR engine initialized")
    except Exception as e:
        logger.exception("[Recognize] ✗ OCR engine initialization failed: error=%s", e)
        notify_admins_error(
            error_title="Score OCR Initialization Failed",
            error_details=f"{type(e).__name__}: {str(e)}\n\n{traceback.format_exc()}",
            context={"Task": "recognize_startup"},
        )
        logger.info("[Recognize] → Continuing startup; recognize command will fail until OCR is fixed")

    try:
        from modules.score_recognition.cropper import warm_cropper_models

        warm_cropper_models()
        logger.info('[Recognize] YOLO models warmed up')
    except Exception:
        logger.exception('[Recognize] YOLO startup warmup failed')

    try:
        from modules.images.renderer import warm_renderer

        warm_renderer()
        logger.info('[Renderer] Browser warmed up')
    except Exception:
        logger.exception('[Renderer] Startup warmup failed; next render will retry')


def start_runtime():
    """启动数据库初始化、后台队列 worker 和定期任务。"""
    global _runtime_started, _runtime_atexit_registered

    with _runtime_lock:
        if _runtime_started:
            return
        _runtime_started = True

    logger.info("[System] Starting JiETNG Maimai DX LINE Bot...")
    _run_startup_checks()
    _warm_services()
    start_workers()

    # 启动定期清理线程（图床 + 成绩导出）
    start_image_cleanup()
    start_export_cleanup()

    # 启动 dxdata 每周日 22:00 自动更新（服务器本地时间）
    start_dxdata_weekly_update(DXDATA_URL, DXDATA_FILE)

    memory_manager.register_cleanup(custom_cleanup)
    memory_manager.start()
    logger.info("[System] ✓ Memory manager started")

    if not _runtime_atexit_registered:
        atexit.register(shutdown_runtime)
        _runtime_atexit_registered = True

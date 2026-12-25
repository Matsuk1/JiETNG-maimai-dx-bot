"""Report runtime failures to the admin notification center."""

import functools
import traceback as _traceback
from contextlib import contextmanager

from modules.notification_manager import record_notification


def notify_on_error(title: str, context: dict | None = None, reraise: bool = True):
    """
    装饰器 / 上下文管理器：捕获异常后自动发送错误通知邮件。

    用法（装饰器）：
        @notify_on_error("Worker Error", reraise=False)
        def my_func(): ...

    用法（with 语句）：
        with notify_on_error("Webhook Error", context={"body": body[:200]}):
            handler.handle(body, signature)
    """

    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            try:
                return func(*args, **kwargs)
            except Exception as e:
                _uid = None
                if args:
                    a0 = args[0]
                    if hasattr(a0, 'user_id'):
                        _uid = a0.user_id
                    elif isinstance(a0, str):
                        _uid = a0
                notify_admins_error(
                    error_title=title,
                    error_details=f"{type(e).__name__}: {str(e)}\n\n{_traceback.format_exc()}",
                    context=context or {"Function": func.__name__, "Error": type(e).__name__},
                    user_id=_uid,
                )
                if reraise:
                    raise

        return wrapper

    # 同时支持 with 语句
    @contextmanager
    def ctx_manager():
        try:
            yield
        except Exception as e:
            notify_admins_error(
                error_title=title,
                error_details=f"{type(e).__name__}: {str(e)}\n\n{_traceback.format_exc()}",
                context=context or {"Error": type(e).__name__},
            )
            if reraise:
                raise

    # 让同一个对象既能当装饰器又能当上下文管理器
    decorator.__enter__ = ctx_manager().__enter__
    decorator.__exit__ = lambda *a: None  # 占位，实际由 ctx_manager 处理

    # 包一层，使 with 语法正确工作
    class _Notifier:
        def __call__(self, func):
            return decorator(func)

        def __enter__(self):
            self._ctx = ctx_manager()
            return self._ctx.__enter__()

        def __exit__(self, *args):
            return self._ctx.__exit__(*args)

    return _Notifier()


def notify_admins_error(error_title: str, error_details: str, context: dict, user_id: str | None = None, **_):
    """
    记录错误通知到 admin panel。

    Args:
        error_title: 错误标题
        error_details: 错误详情（含堆栈）
        context: 上下文信息
        user_id: 触发错误的用户ID
    """
    record_notification(error_title, error_details, user_id=user_id, context=context)

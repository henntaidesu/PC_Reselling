# -*- coding: utf-8 -*-
"""定时抓中行牌价：每小时一次，可以在汇率页上关掉。

为什么要定时抓而不是用到时才取：中行**只公开实时牌价**，没抓到的那个钟点就永远没了。
抓到的整行存进 fx_quotes 永久保留（service.record_boc_snapshot）。

一条后台线程，跟着 FastAPI 的 lifespan 起停。几个取舍：

- **下一次什么时候抓，按库里最后一次的 fetched_at 算**，不按进程启动时间：一天重启
  好几次（开发热重载、改配置重开 exe）的话，按启动算就会每次启动都抓一遍。
- **开关存在 app_settings**，线程每轮都重读；页面上改了开关就 ``wake()`` 一下，
  不用等到下一个整点才生效。关着的时候线程不退出，只是一直睡着等被叫醒。
- **失败了 10 分钟后重试**，而不是等满一小时：断网一会儿就丢一整个钟点不划算；
  但也不能立刻重试，中行挂了的时候那是在刷它的页面。
- 抓取在这条线程里同步跑（requests + PyMySQL 都是阻塞的），不碰 asyncio 事件循环，
  所以慢了也拖不住接口。
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
from typing import Any, Dict, Optional

from src import db, settings_store
from src.fx.service import QUOTE_SOURCE, record_boc_snapshot

log = logging.getLogger(__name__)

SETTING_ENABLED = "fx_boc_schedule"
INTERVAL = dt.timedelta(hours=1)
RETRY = dt.timedelta(minutes=10)

_wake = threading.Event()
_stop = threading.Event()
_thread: Optional[threading.Thread] = None

# 只给页面显示用，进程重启就清零；真正的抓取记录在 fx_quotes 里
_state: Dict[str, Any] = {"next_run": None, "last_error": None, "last_attempt": None}


def enabled() -> bool:
    return settings_store.get_bool(SETTING_ENABLED, default=True)


def set_enabled(value: bool) -> None:
    settings_store.set(SETTING_ENABLED, value)
    wake()


def wake() -> None:
    """开关变了，让线程马上重新算一次下回什么时候抓。"""
    _wake.set()


def status() -> Dict[str, Any]:
    return {
        "enabled": enabled(),
        "running": bool(_thread and _thread.is_alive()),
        "interval_minutes": int(INTERVAL.total_seconds() // 60),
        "next_run": _state["next_run"],
        "last_attempt": _state["last_attempt"],
        "last_error": _state["last_error"],
    }


def run_once() -> Dict[str, Any]:
    """抓一次。定时线程和页面上的「立即获取」共用，失败照样抛 FxError 给调用方。"""
    _state["last_attempt"] = dt.datetime.now().replace(microsecond=0)
    try:
        result = record_boc_snapshot()
    except Exception as exc:
        _state["last_error"] = str(exc)
        raise
    _state["last_error"] = None
    return result


def _delay_from_last() -> Optional[float]:
    """关着返回 None（无限期睡），否则返回离下一次该抓还有几秒。"""
    if not enabled():
        return None
    last = db.query_scalar(
        "SELECT MAX(fetched_at) AS t FROM fx_quotes WHERE source = %s", (QUOTE_SOURCE,)
    )
    if not last:
        return 0.0
    return max(0.0, (last + INTERVAL - dt.datetime.now()).total_seconds())


def _loop() -> None:
    try:
        delay = _delay_from_last()
    except Exception as exc:  # noqa: BLE001  库还没连上，过一会儿再看
        log.warning("定时抓牌价：读不到上次抓取时间，%d 分钟后重试：%s", RETRY.seconds // 60, exc)
        delay = RETRY.total_seconds()

    while not _stop.is_set():
        _state["next_run"] = (
            (dt.datetime.now() + dt.timedelta(seconds=delay)).replace(microsecond=0)
            if delay is not None else None
        )
        woken = _wake.wait(delay)
        if _stop.is_set():
            break
        if woken:
            _wake.clear()
            try:
                delay = _delay_from_last()
            except Exception:  # noqa: BLE001
                delay = RETRY.total_seconds()
            continue
        # 睡到点了，但期间开关可能在别处（直接改库）被关掉
        try:
            if not enabled():
                delay = None
                continue
            result = run_once()
        except Exception as exc:  # noqa: BLE001  断网、中行改版、库断了都走这里，线程不能死
            log.warning("定时抓牌价失败，%d 分钟后重试：%s", RETRY.seconds // 60, exc)
            delay = RETRY.total_seconds()
            continue
        if result["inserted"]:
            log.info("已存中行牌价：%s 发布", result["published_at"])
        delay = INTERVAL.total_seconds()


def start() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _wake.clear()
    _thread = threading.Thread(target=_loop, name="pcr-fx-schedule", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
    _wake.set()

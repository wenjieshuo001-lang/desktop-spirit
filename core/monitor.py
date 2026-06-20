"""活动监控模块 —— 在后台线程中捕获鼠标、键盘、窗口焦点事件。

使用 pynput 监听全局输入，win32gui 获取活动窗口信息。
所有事件通过回调推送给 recorder，不做持久化决策。"""

import threading
import time
import logging
from datetime import datetime
from typing import Callable

import win32gui
import win32process
import win32api

logger = logging.getLogger(__name__)


# ── 窗口工具函数 ──────────────────────────────────

_LAST_WINDOW = ""
_LAST_WINDOW_TIME = 0


def get_active_window_title() -> str:
    """获取当前前台窗口的标题。"""
    try:
        hwnd = win32gui.GetForegroundWindow()
        title = win32gui.GetWindowText(hwnd)
        return title.strip() or "(无标题窗口)"
    except Exception:
        return "(未知)"


def get_active_window_exe() -> str:
    """获取当前前台窗口所属的可执行文件名。"""
    try:
        hwnd = win32gui.GetForegroundWindow()
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        handle = win32api.OpenProcess(0x0400 | 0x0010, False, pid)  # PROCESS_QUERY_INFO | PROCESS_VM_READ
        if handle:
            exe = win32process.GetModuleFileNameEx(handle, 0)
            win32api.CloseHandle(handle)
            return exe.split("\\")[-1] if exe else "(未知)"
    except Exception:
        pass
    return "(未知)"


def poll_window_changes(callback: Callable, interval: float = 0.5):
    """轮询检查窗口切换，仅在窗口变化时回调。"""
    global _LAST_WINDOW, _LAST_WINDOW_TIME
    while True:
        try:
            title = get_active_window_title()
            exe = get_active_window_exe()
            if title != _LAST_WINDOW:
                now = datetime.now()
                if _LAST_WINDOW and (now.timestamp() - _LAST_WINDOW_TIME) > 1.0:
                    callback("window_focus", {
                        "from": _LAST_WINDOW,
                        "to": title,
                        "exe": exe,
                        "timestamp": now.isoformat()
                    }, title)
                _LAST_WINDOW = title
                _LAST_WINDOW_TIME = now.timestamp()
        except Exception as e:
            logger.debug(f"窗口轮询异常: {e}")
        time.sleep(interval)


# ── 监控器类 ──────────────────────────────────────

class ActivityMonitor:
    """输入与窗口监控器，在独立线程中运行。"""

    def __init__(self, on_event: Callable):
        """
        :param on_event: 回调函数，签名 on_event(event_type, detail_dict, window_title)
        """
        self._on_event = on_event
        self._running = False
        self._threads = []
        self._pynput_controllers = {}

        # 延迟导入 pynput（允许无图形环境运行）
        self._mouse_listener = None
        self._key_listener = None

    # ── 生命周期 ──────────────────────────────────

    def start(self):
        """启动所有监听线程。"""
        if self._running:
            return
        self._running = True

        # 窗口轮询线程
        t = threading.Thread(target=poll_window_changes,
                             args=(self._on_event,), daemon=True,
                             name="window-poller")
        t.start()
        self._threads.append(t)
        logger.info("窗口监控已启动")

        # 鼠标/键盘监听（在主线程中启动，自动处理事件循环）
        self._start_input_monitors()
        logger.info("输入监控已启动")

    def stop(self):
        """停止所有监听。"""
        self._running = False
        if self._mouse_listener:
            try:
                self._mouse_listener.stop()
            except Exception:
                pass
        if self._key_listener:
            try:
                self._key_listener.stop()
            except Exception:
                pass
        logger.info("所有监控已停止")

    def _start_input_monitors(self):
        """在守护线程中启动 pynput 监听器。"""
        from pynput import mouse, keyboard

        def on_click(x, y, button, pressed):
            if not self._running:
                return False
            if pressed:
                window = get_active_window_title()
                self._on_event("click", {
                    "x": x, "y": y,
                    "button": str(button),
                    "timestamp": datetime.now().isoformat()
                }, window)

        def on_scroll(x, y, dx, dy):
            if not self._running:
                return False
            window = get_active_window_title()
            self._on_event("scroll", {
                "x": x, "y": y, "dx": dx, "dy": dy,
                "timestamp": datetime.now().isoformat()
            }, window)

        def on_press(key):
            if not self._running:
                return False
            try:
                key_str = key.char if hasattr(key, 'char') and key.char else str(key)
            except Exception:
                key_str = str(key)
            window = get_active_window_title()
            self._on_event("keypress", {
                "key": key_str,
                "timestamp": datetime.now().isoformat()
            }, window)

        self._mouse_listener = mouse.Listener(on_click=on_click, on_scroll=on_scroll)
        self._key_listener = keyboard.Listener(on_press=on_press)

        self._mouse_listener.daemon = True
        self._key_listener.daemon = True
        self._mouse_listener.start()
        self._key_listener.start()

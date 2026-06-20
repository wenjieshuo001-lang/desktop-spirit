"""动作执行器 —— 将存储的习惯回放为实际的鼠标/键盘操作。

使用 pynput 控制鼠标和键盘，支持：
- 安全暂停/取消
- 执行前等待（给用户反应时间）
- 执行日志记录"""

import json
import logging
import time
import threading
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)


class ActionExecutor:
    """将 JSON 动作序列回放为真实输入。"""

    def __init__(self):
        self._cancelled = False
        self._running = False
        self._lock = threading.Lock()

    # ── 生命周期 ──────────────────────────────────

    @property
    def is_running(self) -> bool:
        return self._running

    def cancel(self):
        """请求取消当前执行。"""
        with self._lock:
            self._cancelled = True

    def execute(self, actions_json: str, habit_id: int = 0,
                triggered_by: str = "manual") -> bool:
        """
        执行一组动作。

        :param actions_json: JSON 字符串，动作列表
        :param habit_id: 习惯 ID（用于记录）
        :param triggered_by: 触发方式（manual / auto）
        :returns: 是否成功
        """
        try:
            actions = json.loads(actions_json) if isinstance(actions_json, str) else actions_json
        except json.JSONDecodeError as e:
            logger.error(f"动作 JSON 解析失败: {e}")
            return False

        if not isinstance(actions, list):
            actions = [actions]

        with self._lock:
            self._cancelled = False
            self._running = True

        start_time = time.time()
        success = True

        try:
            for i, action in enumerate(actions):
                if self._cancelled:
                    logger.info(f"执行已取消（第 {i+1}/{len(actions)} 步）")
                    success = False
                    break

                action_type = action.get("type", "")
                wait_before = action.get("wait_before", 0.3)

                if wait_before > 0:
                    time.sleep(wait_before)

                if action_type == "click":
                    self._do_click(action)
                elif action_type == "type":
                    self._do_type(action)
                elif action_type == "keypress":
                    self._do_keypress(action)
                elif action_type == "window_focus":
                    self._do_window_focus(action)
                elif action_type == "wait":
                    time.sleep(action.get("duration", 1.0))
                elif action_type == "scroll":
                    self._do_scroll(action)
                else:
                    logger.warning(f"未知动作类型: {action_type}")

                wait_after = action.get("wait_after", 0.2)
                if wait_after > 0:
                    time.sleep(wait_after)

        except Exception as e:
            logger.error(f"执行异常: {e}")
            success = False
        finally:
            with self._lock:
                self._running = False

        duration_ms = int((time.time() - start_time) * 1000)
        try:
            from . import database as db
            db.log_execution(
                habit_id=habit_id, success=success,
                duration_ms=duration_ms, triggered_by=triggered_by,
                notes=f"执行 {'成功' if success else '失败/取消'}"
            )
        except Exception as e:
            logger.error(f"记录执行日志失败: {e}")

        return success

    # ── 原始动作 ──────────────────────────────────

    def _do_click(self, action: dict):
        """在指定坐标点击。"""
        from pynput.mouse import Controller as MouseController, Button
        mouse = MouseController()
        x, y = action["x"], action["y"]
        button_str = action.get("button", "left")
        button = Button.left if button_str == "left" else Button.right

        mouse.position = (x, y)
        time.sleep(0.05)
        mouse.click(button)
        logger.debug(f"点击 ({x}, {y}) 使用 {button_str} 键")

    def _do_type(self, action: dict):
        """输入文本。"""
        from pynput.keyboard import Controller as KeyboardController
        kb = KeyboardController()
        text = action.get("text", "")
        kb.type(text)
        logger.debug(f"输入: {text[:30]}{'...' if len(text) > 30 else ''}")

    def _do_keypress(self, action: dict):
        """按下特殊按键。"""
        from pynput.keyboard import Controller as KeyboardController, Key
        kb = KeyboardController()
        key_name = action.get("key", "")

        key_map = {
            "enter": Key.enter, "tab": Key.tab, "space": Key.space,
            "esc": Key.esc, "backspace": Key.backspace, "delete": Key.delete,
            "ctrl": Key.ctrl, "alt": Key.alt, "shift": Key.shift,
            "up": Key.up, "down": Key.down, "left": Key.left, "right": Key.right,
            "f1": Key.f1, "f2": Key.f2, "f3": Key.f3, "f4": Key.f4,
            "f5": Key.f5, "f6": Key.f6, "f7": Key.f7, "f8": Key.f8,
        }
        key = key_map.get(key_name.lower(), key_name)
        kb.press(key)
        time.sleep(0.05)
        kb.release(key)
        logger.debug(f"按键: {key_name}")

    def _do_window_focus(self, action: dict):
        """尝试激活指定标题的窗口。"""
        window_title = action.get("window", "")
        if not window_title:
            return
        try:
            import win32gui
            target = None
            # 遍历窗口查找匹配（支持部分匹配）
            def enum_callback(hwnd, _targets):
                nonlocal target
                if not win32gui.IsWindowVisible(hwnd):
                    return
                title = win32gui.GetWindowText(hwnd)
                if window_title.lower() in title.lower():
                    target = hwnd
            win32gui.EnumWindows(enum_callback, None)
            if target:
                win32gui.SetForegroundWindow(target)
                logger.debug(f"切换窗口到: {window_title}")
                time.sleep(0.3)
            else:
                logger.warning(f"未找到窗口: {window_title}")
        except Exception as e:
            logger.warning(f"窗口切换失败: {e}")

    def _do_scroll(self, action: dict):
        """执行滚动。"""
        from pynput.mouse import Controller as MouseController
        mouse = MouseController()
        dx = action.get("dx", 0)
        dy = action.get("dy", -1)  # 默认向下滚动
        mouse.scroll(dx, dy)
        logger.debug(f"滚动: dx={dx}, dy={dy}")


# 模块级单例
_executor = None


def get_executor() -> ActionExecutor:
    global _executor
    if _executor is None:
        _executor = ActionExecutor()
    return _executor

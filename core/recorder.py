"""动作录制器 —— 接收 monitor 的原始事件流，聚合成有意义的序列后写入数据库。

设计要点：
- 事件缓冲：攒批写入，避免高频磁盘 I/O
- 序列分割：窗口切换或空闲超过阈值 → 新序列
- 摘要生成：将原始位置/按键转换为可读的描述"""

import logging
import time
from datetime import datetime
from collections import deque
from typing import Optional

from . import database as db

logger = logging.getLogger(__name__)

# 空闲超时（秒）：超过此间隔没有事件 → 断开当前序列
IDLE_TIMEOUT = 30.0

# 批量刷新间隔（秒）
FLUSH_INTERVAL = 5.0


class ActionRecorder:
    """录制器：缓冲事件 → 分组序列 → 写库 + 通知分析器。"""

    def __init__(self, on_new_sequence=None):
        self._buffer = deque()
        self._current_seq_id: Optional[int] = None
        self._seq_start_time: Optional[str] = None
        self._seq_window: str = ""
        self._seq_app: str = ""
        self._seq_action_count = 0
        self._last_event_time = time.time()
        self._last_flush_time = time.time()
        self._on_new_sequence = on_new_sequence

    # ── 事件入口 ──────────────────────────────────

    def handle_event(self, event_type: str, detail: dict, window_title: str):
        """由 monitor 回调，处理一个原始事件。"""
        now = time.time()
        elapsed = now - self._last_event_time

        # 窗口切换或空闲超时 → 结束当前序列
        if (event_type == "window_focus" and self._current_seq_id is not None) \
                or elapsed > IDLE_TIMEOUT:
            self._finalize_sequence()

        # 新序列起始
        if self._current_seq_id is None:
            self._seq_start_time = datetime.now().isoformat()
            self._seq_window = window_title
            # 从 detail 中尝试提取 exe 信息
            self._seq_app = detail.get("exe", "")
            self._seq_action_count = 0
            try:
                self._current_seq_id = db.create_sequence(
                    self._seq_start_time, self._seq_app, window_title
                )
            except Exception as e:
                logger.error(f"创建序列失败: {e}")
                self._current_seq_id = -1  # 占位

        # 写入事件
        self._seq_action_count += 1
        self._buffer.append((event_type, detail, window_title, self._current_seq_id))

        self._last_event_time = now

        # 定期批量刷新
        if now - self._last_flush_time >= FLUSH_INTERVAL:
            self._flush_buffer()

    # ── 缓冲与持久化 ──────────────────────────────

    def _flush_buffer(self):
        """将缓冲中的事件批量写入数据库。"""
        if not self._buffer:
            return
        batch = []
        while self._buffer:
            batch.append(self._buffer.popleft())

        try:
            with db.get_connection() as conn:
                conn.executemany(
                    "INSERT INTO action_events (timestamp, event_type, detail, window_title, sequence_id) "
                    "VALUES (datetime('now', 'localtime'), ?, ?, ?, ?)",
                    [(e[0], e[1], e[2], e[3]) for e in batch]
                )
            self._last_flush_time = time.time()
        except Exception as e:
            logger.error(f"批量写入失败 ({len(batch)} 条): {e}")
            # 写失败放回 buffer
            for item in batch:
                self._buffer.appendleft(item)

    def _finalize_sequence(self):
        """关闭当前序列，生成摘要。"""
        if self._current_seq_id is None or self._current_seq_id < 0:
            self._reset_state()
            return

        self._flush_buffer()

        summary = self._make_summary()
        try:
            db.update_sequence(
                self._current_seq_id,
                datetime.now().isoformat(),
                self._seq_action_count,
                summary
            )
        except Exception as e:
            logger.error(f"更新序列失败: {e}")

        logger.debug(f"序列 #{self._current_seq_id} 结束: {summary} ({self._seq_action_count} 个动作)")

        # 通知分析器有新序列
        if self._on_new_sequence and self._current_seq_id > 0:
            try:
                self._on_new_sequence(self._current_seq_id, summary,
                                      self._seq_window, self._seq_start_time)
            except Exception as e:
                logger.error(f"通知分析器失败: {e}")

        self._reset_state()

    def _reset_state(self):
        self._current_seq_id = None
        self._seq_start_time = None
        self._seq_window = ""
        self._seq_app = ""
        self._seq_action_count = 0

    def _make_summary(self) -> str:
        """生成当前序列的可读摘要。"""
        title = self._seq_window[:40]
        count = self._seq_action_count
        start = self._seq_start_time or ""
        return f"[{start[11:19]}] {title} — {count} 个操作"

    # ── 强制刷新 ──────────────────────────────────

    def flush(self):
        """强制刷新剩余缓冲（关闭前调用）。"""
        self._finalize_sequence()
        self._flush_buffer()

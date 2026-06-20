"""模式分析引擎 —— 从录制的动作序列中"学习"用户习惯。

检测策略：
1. 时间窗口聚类：相同时段 + 相同应用出现 N 次 → 时间型习惯
2. 序列相似度匹配：重复的窗口焦点序列 → 工作流习惯
3. 动作模式提取：相同窗口内的重复点击/按键 → 宏习惯"""

import json
import logging
from collections import defaultdict
from datetime import datetime, timedelta

from . import database as db

logger = logging.getLogger(__name__)

MIN_OCCURRENCES_FOR_HABIT = 3


class HabitAnalyzer:
    """习惯分析器，定期扫描近期序列并提炼习惯。"""

    def __init__(self):
        # 内存中的 (window_title, datetime) 配对记录，用于轻量实时检测
        self._time_window_pairs = []

    # ── 外部入口 ──────────────────────────────────

    def on_new_sequence(self, seq_id: int, summary: str,
                        window_title: str, start_time: str):
        """录制器完成一个序列时回调，记录时间-窗口配对供后续分析。"""
        try:
            dt = datetime.fromisoformat(start_time)
            self._time_window_pairs.append((window_title, dt))
            if len(self._time_window_pairs) > 500:
                self._time_window_pairs = self._time_window_pairs[-500:]
        except Exception as e:
            logger.debug(f"记录时间窗口配对失败: {e}")

    def run_daily_analysis(self):
        """执行每日深度分析 —— 扫描过去 7 天数据，发现新模式。"""
        logger.info("开始每日习惯分析...")

        self._analyze_time_based_habits()
        self._analyze_window_sequences()
        self._analyze_repeated_clicks()

        try:
            db.upsert_daily_summary()
        except Exception as e:
            logger.error(f"更新每日摘要失败: {e}")

        logger.info("每日习惯分析完成")

    # ── 分析 1：时间型习惯 ────────────────────────

    def _analyze_time_based_habits(self):
        """扫描过去 7 天的序列，按"时段 + 应用"聚类发现习惯。"""
        sequences = db.get_recent_sequences(7)
        if not sequences:
            logger.debug("无近期序列，跳过时间习惯分析")
            return

        time_app_counts = defaultdict(lambda: {"count": 0, "seq_ids": [], "windows": set()})
        for seq in sequences:
            try:
                start = datetime.fromisoformat(seq["start_time"])
                hour_bin = f"{start.hour:02d}:{start.minute // 15 * 15:02d}"
                key = (hour_bin, seq["window_title"])
                time_app_counts[key]["count"] += 1
                time_app_counts[key]["seq_ids"].append(seq["id"])
                time_app_counts[key]["windows"].add(seq["window_title"])
            except Exception:
                continue

        for (hour_bin, window), info in time_app_counts.items():
            if info["count"] < MIN_OCCURRENCES_FOR_HABIT:
                continue

            confidence = min(info["count"] / 10.0, 0.95)
            frequency = "daily" if info["count"] >= 5 else "weekly" if info["count"] >= 3 else "occasional"

            # 估算典型时间
            times_for_seq = []
            for sid in info["seq_ids"][:10]:
                s = next((s for s in sequences if s["id"] == sid), None)
                if s and s.get("start_time"):
                    try:
                        t = datetime.fromisoformat(s["start_time"])
                        times_for_seq.append(f"{t.hour:02d}:{t.minute:02d}")
                    except Exception:
                        continue
            typical_time = times_for_seq[len(times_for_seq)//2] if times_for_seq else hour_bin[:5]

            name = f"使用 {window[:20]}"
            desc = f"在 {typical_time} 左右打开 {window[:30]}，已出现 {info['count']} 次"

            actions = json.dumps([{
                "type": "window_focus", "window": window, "wait_after": 1.0
            }], ensure_ascii=False)

            try:
                db.save_habit(
                    name=name, description=desc,
                    pattern_type="time_window",
                    confidence=confidence, frequency=frequency,
                    typical_time=typical_time, window_context=window,
                    actions_json=actions,
                    trigger_conditions={"window_title": window}
                )
                logger.info(f"发现时间习惯: {name} (置信度 {confidence:.0%})")
            except Exception as e:
                logger.error(f"保存时间习惯失败: {e}")

    # ── 分析 2：窗口序列习惯 ──────────────────────

    def _analyze_window_sequences(self):
        """检测窗口焦点变化的重复模式（工作流）。"""
        try:
            events = db.get_events_since(
                (datetime.now() - timedelta(days=7)).isoformat(), limit=5000
            )
        except Exception:
            return

        window_focus_events = [
            e for e in events if e["event_type"] == "window_focus" and e.get("detail")
        ]
        if len(window_focus_events) < 5:
            return

        window_paths = []
        for ev in window_focus_events:
            try:
                detail = json.loads(ev["detail"])
                window_paths.append(detail.get("to", ""))
            except (json.JSONDecodeError, KeyError):
                continue

        if len(window_paths) < 2:
            return

        ngram_counts = defaultdict(int)
        for i in range(len(window_paths) - 2):
            ngram_counts[tuple(window_paths[i:i+3])] += 1

        for seq_win, count in ngram_counts.items():
            if count < MIN_OCCURRENCES_FOR_HABIT:
                continue

            confidence = min(count / 8.0, 0.9)
            name = f"工作流: {seq_win[0][:12]} → ..."
            desc = (f"连续打开 {seq_win[0][:20]} → {seq_win[1][:20]} → "
                    f"{seq_win[2][:20]}（出现 {count} 次）")

            actions = json.dumps([
                {"type": "window_focus", "window": w, "wait_after": 1.5}
                for w in seq_win
            ], ensure_ascii=False)

            try:
                db.save_habit(
                    name=name, description=desc,
                    pattern_type="window_sequence",
                    confidence=confidence,
                    frequency="daily" if count >= 4 else "weekly",
                    typical_time="", window_context=seq_win[0],
                    actions_json=actions,
                    trigger_conditions={"window_sequence": list(seq_win)}
                )
                logger.info(f"发现工作流习惯: {name} (置信度 {confidence:.0%})")
            except Exception as e:
                logger.error(f"保存工作流习惯失败: {e}")

    # ── 分析 3：重复点击习惯 ──────────────────────

    def _analyze_repeated_clicks(self):
        """检测相同窗口内重复出现的点击位置。"""
        try:
            events = db.get_events_since(
                (datetime.now() - timedelta(days=7)).isoformat(), limit=5000
            )
        except Exception:
            return

        window_events = defaultdict(list)
        for ev in events:
            if ev["event_type"] in ("click", "keypress"):
                win = ev.get("window_title", "")
                if win:
                    window_events[win].append(ev)

        for window, evs in window_events.items():
            if len(evs) < 6:
                continue

            click_positions = []
            for ev in evs:
                if ev["event_type"] == "click":
                    try:
                        detail = json.loads(ev["detail"])
                        click_positions.append((detail.get("x", 0), detail.get("y", 0)))
                    except (json.JSONDecodeError, KeyError):
                        continue

            if len(click_positions) < 4:
                continue

            pos_counts = defaultdict(int)
            for pos in click_positions:
                grid = (pos[0] // 20 * 20, pos[1] // 20 * 20)
                pos_counts[grid] += 1

            for (gx, gy), count in pos_counts.items():
                if count < MIN_OCCURRENCES_FOR_HABIT:
                    continue

                confidence = min(count / 8.0, 0.85)
                name = f"点击习惯: {window[:15]}"
                desc = (f"在 {count} 天中重复点击 ({gx}, {gy}) 附近，"
                        f"应用: {window[:20]}")

                actions = json.dumps([{
                    "type": "click", "x": gx + 10, "y": gy + 10,
                    "wait_before": 0.5
                }], ensure_ascii=False)

                try:
                    db.save_habit(
                        name=name, description=desc,
                        pattern_type="click_pattern",
                        confidence=confidence,
                        frequency="daily" if count >= 4 else "weekly",
                        typical_time="", window_context=window,
                        actions_json=actions,
                        trigger_conditions={"window_title": window}
                    )
                    logger.info(f"发现点击习惯: {name} (置信度 {confidence:.0%})")
                except Exception as e:
                    logger.error(f"保存点击习惯失败: {e}")

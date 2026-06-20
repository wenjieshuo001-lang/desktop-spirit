"""主窗口 —— 习惯列表、每日统计、系统状态仪表盘。"""

import json
import logging
from datetime import datetime, date

from PyQt5.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QHeaderView,
    QGroupBox, QSplitter, QMessageBox, QFrame, QProgressBar,
    QAbstractItemView, QTabWidget, QStatusBar, QApplication,
)
from PyQt5.QtCore import Qt, QTimer, QSize
from PyQt5.QtGui import QFont, QIcon, QColor, QBrush

from core import database as db
from core.analyzer import HabitAnalyzer
from core.executor import get_executor
from ui.habit_detail import HabitDetailDialog
from ui.spirit_avatar import SpiritAvatar

logger = logging.getLogger(__name__)

# 状态颜色
COLOR_HIGH = QColor("#4CAF50")
COLOR_MED = QColor("#FF9800")
COLOR_LOW = QColor("#F44336")


class MainWindow(QMainWindow):
    """主控制面板。"""

    def __init__(self):
        super().__init__()
        self._analyzer = HabitAnalyzer()
        self._spirit = None  # 由 main.py 注入

        self.setWindowTitle("🧠 桌面精灵 — 习惯学习中心")
        self.setMinimumSize(800, 580)
        self.resize(960, 680)

        self._build_ui()
        self._setup_timers()
        self._load_all()

    def set_spirit(self, spirit: SpiritAvatar):
        """注入精灵引用。"""
        self._spirit = spirit

    # ── UI 构建 ──────────────────────────────────

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        # ── 顶部横幅 ──────────────────────────────
        banner = QFrame()
        banner.setStyleSheet("background: qlineargradient(x1:0, y1:0, x2:1, y2:0, "
                             "stop:0 #667eea, stop:1 #764ba2); border-radius: 8px; "
                             "padding: 12px;")
        banner_layout = QHBoxLayout(banner)

        title = QLabel("🧠 桌面精灵 · 习惯学习中心")
        title.setStyleSheet("color: white; font-size: 20px; font-weight: bold;")
        banner_layout.addWidget(title)

        banner_layout.addStretch()

        self._status_label = QLabel("⏳ 监听中...")
        self._status_label.setStyleSheet("color: white; font-size: 13px;")
        banner_layout.addWidget(self._status_label)

        layout.addWidget(banner)

        # ── 标签页 ────────────────────────────────
        self._tabs = QTabWidget()
        layout.addWidget(self._tabs)

        # 页 1：习惯列表
        self._build_habits_tab()

        # 页 2：统计分析
        self._build_stats_tab()

        # 页 3：原始事件流
        self._build_events_tab()

        # ── 底部工具栏 ────────────────────────────
        toolbar = QFrame()
        toolbar.setStyleSheet("background: #f5f5f5; border-radius: 5px; padding: 5px;")
        toolbar_layout = QHBoxLayout(toolbar)
        toolbar_layout.setContentsMargins(5, 5, 5, 5)

        self._live_cb = QPushButton("⏹ 停止监听")
        self._live_cb.setStyleSheet(
            "background: #e74c3c; color: white; padding: 6px 15px; border-radius: 4px;"
        )
        self._live_cb.clicked.connect(self._toggle_monitoring)
        toolbar_layout.addWidget(self._live_cb)

        toolbar_layout.addWidget(QLabel("|"))

        analyze_btn = QPushButton("🔍 立即分析习惯")
        analyze_btn.clicked.connect(self._on_manual_analyze)
        toolbar_layout.addWidget(analyze_btn)

        refresh_btn = QPushButton("🔄 刷新")
        refresh_btn.clicked.connect(self._load_all)
        toolbar_layout.addWidget(refresh_btn)

        toolbar_layout.addStretch()

        self._event_count_label = QLabel("今日事件: 0")
        toolbar_layout.addWidget(self._event_count_label)

        layout.addWidget(toolbar)

        # 状态栏
        self.statusBar().showMessage("就绪 | 双击习惯可编辑 | 精灵正在观察你的操作...")

    def _build_habits_tab(self):
        """构建习惯列表页。"""
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self._tabs.addTab(tab, "📋 已学习习惯")

        # 筛选栏
        filter_bar = QHBoxLayout()
        filter_bar.addWidget(QLabel("共"))
        self._habit_count_label = QLabel("0")
        self._habit_count_label.setStyleSheet("font-weight: bold; color: #667eea;")
        filter_bar.addWidget(self._habit_count_label)
        filter_bar.addWidget(QLabel("个习惯"))

        filter_bar.addStretch()

        self._filter_auto_cb = QPushButton("自动执行")
        self._filter_auto_cb.setCheckable(True)
        self._filter_auto_cb.clicked.connect(self._load_habits)
        filter_bar.addWidget(self._filter_auto_cb)

        layout.addLayout(filter_bar)

        # 表格
        self._habit_table = QTableWidget()
        self._habit_table.setColumnCount(8)
        self._habit_table.setHorizontalHeaderLabels([
            "名称", "类型", "置信度", "频率", "典型时间", "关联窗口", "自动执行", "操作"
        ])
        self._habit_table.horizontalHeader().setStretchLastSection(False)
        self._habit_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self._habit_table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeToContents)
        self._habit_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._habit_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._habit_table.verticalHeader().setVisible(False)
        self._habit_table.doubleClicked.connect(self._on_habit_double_click)
        layout.addWidget(self._habit_table)

    def _build_stats_tab(self):
        """构建统计页。"""
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self._tabs.addTab(tab, "📊 每日统计")

        # 汇总行
        summary_group = QGroupBox("💡 今日概要")
        summary_layout = QHBoxLayout(summary_group)

        self._today_clicks = QLabel("🖱 点击: 0")
        self._today_clicks.setStyleSheet("font-size: 14px; padding: 10px;")
        summary_layout.addWidget(self._today_clicks)

        self._today_keys = QLabel("⌨️ 按键: 0")
        self._today_keys.setStyleSheet("font-size: 14px; padding: 10px;")
        summary_layout.addWidget(self._today_keys)

        self._today_habits = QLabel("🧠 习惯: 0")
        self._today_habits.setStyleSheet("font-size: 14px; padding: 10px;")
        summary_layout.addWidget(self._today_habits)

        summary_layout.addStretch()
        layout.addWidget(summary_group)

        # 应用使用排行
        app_group = QGroupBox("📱 应用活跃度（今日）")
        app_layout = QVBoxLayout(app_group)
        self._app_usage_table = QTableWidget()
        self._app_usage_table.setColumnCount(2)
        self._app_usage_table.setHorizontalHeaderLabels(["窗口/应用", "事件数"])
        self._app_usage_table.horizontalHeader().setStretchLastSection(False)
        self._app_usage_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self._app_usage_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        app_layout.addWidget(self._app_usage_table)
        layout.addWidget(app_group)

        # 周趋势
        trend_group = QGroupBox("📈 近 7 天活动趋势")
        trend_layout = QVBoxLayout(trend_group)
        self._trend_table = QTableWidget()
        self._trend_table.setColumnCount(4)
        self._trend_table.setHorizontalHeaderLabels(["日期", "点击", "按键", "习惯数"])
        self._trend_table.horizontalHeader().setStretchLastSection(True)
        self._trend_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        trend_layout.addWidget(self._trend_table)
        layout.addWidget(trend_group)

    def _build_events_tab(self):
        """构建原始事件浏览页。"""
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self._tabs.addTab(tab, "📜 事件日志")

        # 筛选
        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("事件类型:"))
        self._event_type_filter = type_filter = QPushButton("全部")
        type_filter.setCheckable(True)
        filter_row.addWidget(type_filter)
        filter_row.addStretch()
        self._event_refresh_btn = QPushButton("刷新")
        self._event_refresh_btn.clicked.connect(self._load_events)
        filter_row.addWidget(self._event_refresh_btn)
        layout.addLayout(filter_row)

        self._event_table = QTableWidget()
        self._event_table.setColumnCount(4)
        self._event_table.setHorizontalHeaderLabels(["时间", "类型", "详情", "窗口"])
        self._event_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self._event_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self._event_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._event_table.verticalHeader().setVisible(False)
        layout.addWidget(self._event_table)

    # ── 定时器 ────────────────────────────────────

    def _setup_timers(self):
        """设置定时刷新。"""
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._tick_refresh)
        self._refresh_timer.start(10000)  # 每 10 秒刷新统计

        self._day_timer = QTimer(self)
        self._day_timer.timeout.connect(self._check_daily_analysis)
        self._day_timer.start(60000)  # 每分钟检查是否需要每日分析

        self._daily_analyzed = False

    def _tick_refresh(self):
        """定时刷新轻量数据。"""
        try:
            db.upsert_daily_summary()
            self._update_stats()
            self._update_event_count()
        except Exception as e:
            logger.debug(f"定时刷新异常: {e}")

    def _check_daily_analysis(self):
        """检查并执行每日分析。"""
        now = datetime.now()
        # 每天在用户活跃时段（比如 12:00 和 18:00）各分析一次
        if not self._daily_analyzed or now.hour in (12, 18) and now.minute < 5:
            if not self._daily_analyzed:
                self._daily_analyzed = True
                self._on_manual_analyze()
            elif now.minute < 5:
                self._on_manual_analyze()

    # ── 数据加载 ──────────────────────────────────

    def _load_all(self):
        """加载所有数据。"""
        self._load_habits()
        self._update_stats()
        self._load_events()
        self._update_event_count()

    def _load_habits(self):
        """加载习惯列表到表格。"""
        try:
            habits = db.get_all_habits(active_only=True)
        except Exception:
            habits = []

        self._habit_count_label.setText(str(len(habits)))
        self._habit_table.setRowCount(len(habits))

        for i, h in enumerate(habits):
            name_item = QTableWidgetItem(h.get("name", f"习惯 #{h['id']}"))
            name_item.setData(Qt.UserRole, h["id"])

            type_icon = {
                "time_window": "⏰", "window_sequence": "🪟",
                "click_pattern": "🖱", "sequence": "📋"
            }.get(h.get("pattern_type", ""), "📋")
            self._habit_table.setItem(i, 0, name_item)
            self._habit_table.setItem(i, 1, QTableWidgetItem(type_icon))

            confidence = float(h.get("confidence", 0))
            conf_item = QTableWidgetItem(f"{confidence:.0%}")
            if confidence >= 0.7:
                conf_item.setForeground(COLOR_HIGH)
            elif confidence >= 0.4:
                conf_item.setForeground(COLOR_MED)
            else:
                conf_item.setForeground(COLOR_LOW)
            self._habit_table.setItem(i, 2, conf_item)

            freq_map = {"daily": "每天", "weekly": "每周", "occasional": "偶尔"}
            self._habit_table.setItem(i, 3, QTableWidgetItem(freq_map.get(h.get("frequency", ""), h.get("frequency", ""))))

            self._habit_table.setItem(i, 4, QTableWidgetItem(h.get("typical_time", "") or "-"))
            self._habit_table.setItem(i, 5, QTableWidgetItem((h.get("window_context", "") or "")[:25]))

            is_auto = bool(h.get("is_auto", 0))
            auto_item = QTableWidgetItem("✅ 自动" if is_auto else "")
            self._habit_table.setItem(i, 6, auto_item)

            # 操作按钮
            btn_widget = QWidget()
            btn_layout = QHBoxLayout(btn_widget)
            btn_layout.setContentsMargins(2, 2, 2, 2)

            exec_btn = QPushButton("▶")
            exec_btn.setFixedSize(28, 28)
            exec_btn.setToolTip("执行")
            exec_btn.clicked.connect(lambda checked, hid=h["id"]: self._quick_execute(hid))
            btn_layout.addWidget(exec_btn)

            detail_btn = QPushButton("✏️")
            detail_btn.setFixedSize(28, 28)
            detail_btn.setToolTip("编辑")
            detail_btn.clicked.connect(lambda checked, hid=h["id"]: self._open_habit(hid))
            btn_layout.addWidget(detail_btn)

            self._habit_table.setCellWidget(i, 7, btn_widget)

    def _update_stats(self):
        """更新统计页面。"""
        try:
            summary = db.get_daily_summaries(7)
        except Exception:
            return

        if summary:
            today = summary[0]
            self._today_clicks.setText(f"🖱 点击: {today.get('total_clicks', 0)}")
            self._today_keys.setText(f"⌨️ 按键: {today.get('total_keys', 0)}")
            self._today_habits.setText(f"🧠 今日习惯: {today.get('habits_detected', 0)}")

            # 应用使用排行
            try:
                app_data = json.loads(today.get("app_usage_json", "{}"))
            except (json.JSONDecodeError, TypeError):
                app_data = {}
            sorted_apps = sorted(app_data.items(), key=lambda x: x[1], reverse=True)[:10]

            self._app_usage_table.setRowCount(len(sorted_apps))
            for i, (app, count) in enumerate(sorted_apps):
                self._app_usage_table.setItem(i, 0, QTableWidgetItem(app[:40]))
                self._app_usage_table.setItem(i, 1, QTableWidgetItem(str(count)))

        # 趋势
        self._trend_table.setRowCount(len(summary))
        for i, s in enumerate(summary):
            self._trend_table.setItem(i, 0, QTableWidgetItem(s["date"]))
            self._trend_table.setItem(i, 1, QTableWidgetItem(str(s.get("total_clicks", 0))))
            self._trend_table.setItem(i, 2, QTableWidgetItem(str(s.get("total_keys", 0))))
            detected = s.get("habits_detected", 0)
            self._trend_table.setItem(i, 3, QTableWidgetItem(str(detected)))

    def _load_events(self):
        """加载最新事件日志。"""
        try:
            events = db.get_events_since(
                (datetime.now().replace(hour=0, minute=0, second=0)).isoformat(),
                limit=200
            )
        except Exception:
            events = []

        self._event_table.setRowCount(len(events))
        for i, ev in enumerate(events):
            self._event_table.setItem(i, 0, QTableWidgetItem(ev.get("timestamp", "")[11:19]))
            self._event_table.setItem(i, 1, QTableWidgetItem(ev.get("event_type", "")))
            try:
                detail = json.loads(ev.get("detail", "{}"))
                detail_str = json.dumps(detail, ensure_ascii=False)[:50]
            except (json.JSONDecodeError, TypeError):
                detail_str = str(ev.get("detail", ""))[:50]
            self._event_table.setItem(i, 2, QTableWidgetItem(detail_str))
            self._event_table.setItem(i, 3, QTableWidgetItem((ev.get("window_title", "") or "")[:30]))

    def _update_event_count(self):
        """更新今日事件计数。"""
        try:
            events = db.get_events_since(date.today().isoformat(), limit=10000)
            self._event_count_label.setText(f"今日事件: {len(events)}")
        except Exception:
            pass

    # ── 操作 ──────────────────────────────────────

    def _toggle_monitoring(self):
        """切换监听状态（信号发送给 main.py 处理）。"""
        if self._live_cb.text().startswith("⏹"):
            self._live_cb.setText("▶ 开始监听")
            self._live_cb.setStyleSheet(
                "background: #4CAF50; color: white; padding: 6px 15px; border-radius: 4px;"
            )
            self._status_label.setText("⏸ 已暂停")
            self.statusBar().showMessage("监听已暂停")
        else:
            self._live_cb.setText("⏹ 停止监听")
            self._live_cb.setStyleSheet(
                "background: #e74c3c; color: white; padding: 6px 15px; border-radius: 4px;"
            )
            self._status_label.setText("⏳ 监听中...")
            self.statusBar().showMessage("监听已恢复")

    def is_monitoring(self) -> bool:
        return self._live_cb.text().startswith("⏹")

    def _on_manual_analyze(self):
        """手动触发分析。"""
        self._status_label.setText("🧠 分析中...")
        QApplication.processEvents()

        if self._spirit:
            self._spirit.set_mood("thinking", "正在分析习惯...")

        try:
            previous = len(db.get_all_habits(active_only=True))
            self._analyzer.run_daily_analysis()
            current = len(db.get_all_habits(active_only=True))

            new_count = current - previous
            self._load_habits()

            if new_count > 0 and self._spirit:
                self._spirit.notify_new_habit(new_count)

            msg = f"分析完成，发现 {new_count} 个新习惯" if new_count > 0 else "分析完成，没有新发现"
            self._status_label.setText(f"✅ {msg}")
            self.statusBar().showMessage(msg)
        except Exception as e:
            logger.error(f"分析异常: {e}", exc_info=True)
            self._status_label.setText("❌ 分析出错")
            if self._spirit:
                self._spirit.notify_error("分析出错")
        finally:
            QTimer.singleShot(3000, lambda: self._status_label.setText("⏳ 监听中..."))

    def _open_habit(self, habit_id: int):
        """打开习惯详情对话框。"""
        try:
            dialog = HabitDetailDialog(habit_id, self)
            dialog.exec_()
            self._load_habits()  # 刷新
        except Exception as e:
            logger.error(f"打开习惯详情失败: {e}", exc_info=True)

    def _on_habit_double_click(self, index):
        """双击表格行打开详情。"""
        item = self._habit_table.item(index.row(), 0)
        if item:
            habit_id = item.data(Qt.UserRole)
            self._open_habit(habit_id)

    def _quick_execute(self, habit_id: int):
        """快速执行一个习惯。"""
        executor = get_executor()
        if executor.is_running:
            QMessageBox.warning(self, "执行中", "已有习惯正在执行。")
            return

        habit = db.get_habit_by_id(habit_id)
        if not habit:
            return

        reply = QMessageBox.question(
            self, "快速执行",
            f"执行「{habit.get('name', '')}」？\n3 秒后将操作鼠标。",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return

        if self._spirit:
            self._spirit.notify_executing(habit.get("name", ""))

        import threading
        def run():
            try:
                executor = get_executor()
                success = executor.execute(
                    habit.get("actions_json", "[]"), habit_id, "click"
                )
                if self._spirit:
                    if success:
                        self._spirit.notify_success(habit.get("name", ""))
                    else:
                        self._spirit.notify_error()
            except Exception as e:
                logger.error(f"快速执行失败: {e}")

        threading.Thread(target=run, daemon=True).start()

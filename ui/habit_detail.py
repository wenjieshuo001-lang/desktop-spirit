"""习惯详情/编辑对话框 —— 查看习惯的详细信息、编辑配置、手动执行或删除。"""

import json
import logging

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTextEdit, QLineEdit, QCheckBox, QGroupBox, QMessageBox,
    QFormLayout, QSlider, QComboBox, QSpinBox, QTabWidget,
    QWidget, QTableWidget, QTableWidgetItem, QHeaderView,
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont

from core import database as db
from core.executor import get_executor

logger = logging.getLogger(__name__)


class HabitDetailDialog(QDialog):
    """查看与编辑单个习惯的对话框。"""

    def __init__(self, habit_id: int, parent=None):
        super().__init__(parent)
        self._habit_id = habit_id
        self._habit = db.get_habit_by_id(habit_id)
        if not self._habit:
            raise ValueError(f"习惯 #{habit_id} 不存在")

        self.setWindowTitle(f"习惯详情 — {self._habit.get('name', '')}")
        self.setMinimumSize(520, 480)
        self.setModal(True)
        self._build_ui()
        self._load_data()

    def _build_ui(self):
        """构建界面。"""
        layout = QVBoxLayout(self)

        # ── 标签页 ────────────────────────────────
        tabs = QTabWidget()
        layout.addWidget(tabs)

        # 页 1：基本信息
        info_tab = QWidget()
        info_layout = QFormLayout(info_tab)
        tabs.addTab(info_tab, "基本信息")

        self._name_edit = QLineEdit()
        info_layout.addRow("名称:", self._name_edit)

        self._desc_edit = QTextEdit()
        self._desc_edit.setMaximumHeight(80)
        info_layout.addRow("描述:", self._desc_edit)

        self._type_label = QLabel()
        info_layout.addRow("模式类型:", self._type_label)

        self._freq_combo = QComboBox()
        self._freq_combo.addItems(["daily", "weekly", "occasional"])
        info_layout.addRow("频率:", self._freq_combo)

        self._time_edit = QLineEdit()
        self._time_edit.setPlaceholderText("HH:MM")
        info_layout.addRow("典型时间:", self._time_edit)

        self._window_label = QLabel()
        info_layout.addRow("关联窗口:", self._window_label)

        self._confidence_slider = QSlider(Qt.Horizontal)
        self._confidence_slider.setRange(0, 100)
        self._confidence_label = QLabel("0%")
        self._confidence_slider.valueChanged.connect(
            lambda v: self._confidence_label.setText(f"{v}%")
        )
        hl = QHBoxLayout()
        hl.addWidget(self._confidence_slider)
        hl.addWidget(self._confidence_label)
        info_layout.addRow("置信度:", hl)

        self._active_cb = QCheckBox("启用此习惯")
        info_layout.addRow("", self._active_cb)

        self._auto_cb = QCheckBox("自动执行（匹配时无需确认）")
        info_layout.addRow("", self._auto_cb)

        # 页 2：动作预览
        actions_tab = QWidget()
        actions_layout = QVBoxLayout(actions_tab)
        tabs.addTab(actions_tab, "动作序列")

        self._actions_table = QTableWidget()
        self._actions_table.setColumnCount(4)
        self._actions_table.setHorizontalHeaderLabels(["#", "类型", "参数", "等待"])
        self._actions_table.horizontalHeader().setStretchLastSection(True)
        actions_layout.addWidget(self._actions_table)

        self._actions_raw = QTextEdit()
        self._actions_raw.setPlaceholderText("原始 JSON 动作数据")
        self._actions_raw.setMaximumHeight(100)
        actions_layout.addWidget(self._actions_raw)

        # 页 3：执行历史
        history_tab = QWidget()
        history_layout = QVBoxLayout(history_tab)
        tabs.addTab(history_tab, "执行记录")

        self._stats_label = QLabel("加载中...")
        history_layout.addWidget(self._stats_label)

        self._history_table = QTableWidget()
        self._history_table.setColumnCount(4)
        self._history_table.setHorizontalHeaderLabels(["时间", "结果", "耗时", "触发方式"])
        self._history_table.horizontalHeader().setStretchLastSection(True)
        history_layout.addWidget(self._history_table)

        # ── 底部按钮 ──────────────────────────────
        btn_layout = QHBoxLayout()
        layout.addLayout(btn_layout)

        self._execute_btn = QPushButton("▶ 立即执行")
        self._execute_btn.setStyleSheet(
            "background: #4CAF50; color: white; padding: 8px 20px; "
            "border-radius: 5px; font-weight: bold;"
        )
        self._execute_btn.clicked.connect(self._on_execute)
        btn_layout.addWidget(self._execute_btn)

        btn_layout.addStretch()

        save_btn = QPushButton("💾 保存修改")
        save_btn.clicked.connect(self._on_save)
        btn_layout.addWidget(save_btn)

        delete_btn = QPushButton("🗑 删除")
        delete_btn.setStyleSheet("color: #c0392b;")
        delete_btn.clicked.connect(self._on_delete)
        btn_layout.addWidget(delete_btn)

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.close)
        btn_layout.addWidget(close_btn)

    def _load_data(self):
        """加载习惯数据到界面。"""
        h = self._habit
        self._name_edit.setText(h.get("name", ""))
        self._desc_edit.setText(h.get("description", ""))
        self._type_label.setText({
            "time_window": "⏰ 时间型习惯",
            "window_sequence": "🪟 窗口序列型",
            "click_pattern": "🖱 点击型",
            "sequence": "📋 序列型"
        }.get(h.get("pattern_type", ""), h.get("pattern_type", "")))
        self._freq_combo.setCurrentText(h.get("frequency", "daily"))
        self._time_edit.setText(h.get("typical_time", ""))
        self._window_label.setText(h.get("window_context", "(无)"))

        confidence = int(float(h.get("confidence", 0)) * 100)
        self._confidence_slider.setValue(confidence)
        self._confidence_label.setText(f"{confidence}%")

        self._active_cb.setChecked(bool(h.get("is_active", 1)))
        self._auto_cb.setChecked(bool(h.get("is_auto", 0)))

        # 动作数据
        self._load_actions()
        self._load_history()

    def _load_actions(self):
        """加载动作序列到表格。"""
        try:
            actions = json.loads(self._habit.get("actions_json", "[]"))
            if isinstance(actions, dict):
                actions = [actions]
        except (json.JSONDecodeError, TypeError, ValueError):
            actions = []

        self._actions_table.setRowCount(len(actions))
        for i, act in enumerate(actions):
            self._actions_table.setItem(i, 0, QTableWidgetItem(str(i + 1)))
            self._actions_table.setItem(i, 1, QTableWidgetItem(act.get("type", "")))
            params = {k: v for k, v in act.items() if k not in ("type", "wait_before", "wait_after")}
            self._actions_table.setItem(i, 2, QTableWidgetItem(json.dumps(params, ensure_ascii=False)))
            wait = act.get("wait_before", act.get("wait_after", 0))
            self._actions_table.setItem(i, 3, QTableWidgetItem(f"{wait}s"))

        self._actions_raw.setText(json.dumps(actions, indent=2, ensure_ascii=False))

    def _load_history(self):
        """加载执行记录。"""
        stats = db.get_execution_stats(self._habit_id)
        self._stats_label.setText(
            f"📊 总执行 {stats['total']} 次 | "
            f"✅ 成功 {stats['success']} 次 | "
            f"❌ 失败 {stats['fail']} 次"
        )

        # 近期记录
        try:
            with db.get_connection() as conn:
                rows = conn.execute(
                    "SELECT * FROM habit_executions WHERE habit_id=? "
                    "ORDER BY executed_at DESC LIMIT 20",
                    (self._habit_id,)
                ).fetchall()
        except Exception:
            rows = []

        self._history_table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            self._history_table.setItem(i, 0, QTableWidgetItem(r["executed_at"]))
            self._history_table.setItem(
                i, 1, QTableWidgetItem("✅ 成功" if r["success"] else "❌ 失败")
            )
            self._history_table.setItem(i, 2, QTableWidgetItem(f"{r['duration_ms']}ms"))
            trigger_map = {"manual": "手动", "auto": "自动", "click": "点击精灵"}
            self._history_table.setItem(
                i, 3, QTableWidgetItem(trigger_map.get(r["triggered_by"], r["triggered_by"]))
            )

    # ── 操作 ──────────────────────────────────────

    def _on_execute(self):
        """手动执行此习惯。"""
        executor = get_executor()
        if executor.is_running:
            QMessageBox.warning(self, "执行中", "已有习惯正在执行，请等待完成。")
            return

        reply = QMessageBox.question(
            self, "确认执行",
            f"即将执行「{self._habit.get('name', '')}」\n"
            f"将在 3 秒后开始操作鼠标和键盘，请确保不干扰。\n\n继续吗？",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return

        # 倒计时提示
        self._execute_btn.setEnabled(False)
        self._execute_btn.setText("⏳ 3s...")

        def countdown(remaining):
            if remaining <= 0:
                self._execute_btn.setText("▶ 执行中...")
                # 在后台线程执行
                import threading
                t = threading.Thread(target=self._do_execute, daemon=True)
                t.start()
                return
            self._execute_btn.setText(f"⏳ {remaining}s...")
            QTimer.singleShot(1000, lambda: countdown(remaining - 1))

        QTimer.singleShot(0, lambda: countdown(3))

    def _do_execute(self):
        """后台执行。"""
        try:
            executor = get_executor()
            actions_json = self._habit.get("actions_json", "[]")
            success = executor.execute(actions_json, self._habit_id, "manual")
            # 回到主线程更新 UI
            from PyQt5.QtWidgets import QApplication
            if success:
                QApplication.instance().postEvent(
                    self, _UIMessage("✅ 执行成功！")
                )
            else:
                QApplication.instance().postEvent(
                    self, _UIMessage("❌ 执行失败或已取消")
                )
        except Exception as e:
            logger.error(f"执行异常: {e}")
        finally:
            self._execute_btn.setEnabled(True)
            self._execute_btn.setText("▶ 立即执行")

    def customEvent(self, event):
        if isinstance(event, _UIMessage):
            QMessageBox.information(self, "执行结果", event.message)
            self._load_history()  # 刷新历史

    def _on_save(self):
        """保存修改。"""
        try:
            db.update_habit(
                self._habit_id,
                name=self._name_edit.text(),
                description=self._desc_edit.toPlainText(),
                frequency=self._freq_combo.currentText(),
                typical_time=self._time_edit.text(),
                confidence=self._confidence_slider.value() / 100.0,
                is_active=1 if self._active_cb.isChecked() else 0,
                is_auto=1 if self._auto_cb.isChecked() else 0,
                actions_json=self._actions_raw.toPlainText(),
            )
            QMessageBox.information(self, "已保存", "习惯修改已保存。")
            self.accept()
        except Exception as e:
            QMessageBox.critical(self, "保存失败", str(e))

    def _on_delete(self):
        """删除习惯。"""
        reply = QMessageBox.question(
            self, "确认删除",
            f"确定要删除「{self._habit.get('name', '')}」吗？\n此操作不可撤销。",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            db.delete_habit(self._habit_id)
            QMessageBox.information(self, "已删除", "习惯已删除。")
            self.accept()


class _UIMessage:
    """用于跨线程传递消息的简单事件封装。"""
    def __init__(self, message: str):
        self.message = message

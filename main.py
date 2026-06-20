#!/usr/bin/env python3
"""桌面精灵 · 习惯学习助手 —— 入口点。

启动流程：
1. 初始化数据库
2. 启动监控线程（鼠标、键盘、窗口）
3. 启动 ActionRecorder 将事件流写入 DB
4. 启动 PyQt5 GUI（主窗口 + 桌面精灵浮窗）
5. 定期运行 HabitAnalyzer 挖掘习惯"""

import sys
import os
import logging
import threading

# 确保项目根在 sys.path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PyQt5.QtWidgets import QApplication, QSystemTrayIcon, QMenu, QAction, QMessageBox
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QIcon

from core.database import init_db
from core.monitor import ActivityMonitor
from core.recorder import ActionRecorder
from core.analyzer import HabitAnalyzer
from ui.main_window import MainWindow
from ui.spirit_avatar import SpiritAvatar

# ── 日志配置 ──────────────────────────────────────

LOG_DIR = os.path.join(os.path.dirname(__file__), "storage")
os.makedirs(LOG_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(os.path.join(LOG_DIR, "spirit.log"), encoding="utf-8"),
    ]
)
logger = logging.getLogger("main")


def main():
    """应用入口。"""
    logger.info("=" * 50)
    logger.info("🧠 桌面精灵启动中...")
    logger.info("=" * 50)

    # 1. 初始化数据库
    try:
        init_db()
        logger.info("✅ 数据库初始化完成")
    except Exception as e:
        logger.critical(f"数据库初始化失败: {e}", exc_info=True)
        return 1

    # 2. 构建组件
    analyzer = HabitAnalyzer()
    recorder = ActionRecorder(on_new_sequence=analyzer.on_new_sequence)
    monitor = ActivityMonitor(on_event=recorder.handle_event)

    # 3. 启动 PyQt5 应用
    app = QApplication(sys.argv)
    app.setApplicationName("桌面精灵")
    app.setQuitOnLastWindowClosed(False)  # 允许关闭主窗口后精灵仍在

    # 4. 创建 UI
    window = MainWindow()
    spirit = SpiritAvatar()

    # 互相引用
    window.set_spirit(spirit)
    spirit.clicked.connect(window.show)       # 点击精灵 → 打开主窗口
    spirit.clicked.connect(window.raise_)    # 置前

    # 5. 启动监控
    monitor.start()
    logger.info("✅ 活动监控已启动")

    # 记录状态到主窗口
    window._monitor = monitor
    window._recorder = recorder

    # 6. 覆盖停止按钮行为
    original_toggle = window._toggle_monitoring
    def toggled():
        original_toggle()
        if window.is_monitoring():
            monitor.start()
            logger.info("监听恢复")
        else:
            monitor.stop()
            logger.info("监听暂停")
    window._toggle_monitoring = toggled

    # 7. 延迟首次分析（收集足够数据后再分析）
    QTimer.singleShot(30000, lambda: _delayed_first_analysis(window, analyzer))

    # 8. 每日定时分析（12:00 和 18:00）
    def schedule_analysis():
        from datetime import datetime
        now = datetime.now()
        # 计算到 12:00 和 18:00 的秒数
        targets = [12, 18]
        for target_hour in targets:
            target_seconds = (target_hour - now.hour) * 3600 - now.minute * 60 - now.second
            if target_seconds > 0:
                QTimer.singleShot(target_seconds * 1000, lambda h=target_hour: _run_analysis(window, analyzer))
                logger.info(f"已安排 {target_hour}:00 的例行分析")
    schedule_analysis()

    # 9. 窗口关闭时仅隐藏
    def close_event(event):
        window.hide()
        event.ignore()
    window.closeEvent = close_event

    # 10. 系统托盘
    _setup_tray(app, window, spirit)

    # 11. 显示精灵
    spirit.show()
    spirit.set_mood("happy", "我准备好啦！")

    # 静默启动主窗口（延迟弹出避免惊吓）
    QTimer.singleShot(1500, window.show)

    logger.info("🎉 桌面精灵就绪！")
    return app.exec_()


def _delayed_first_analysis(window, analyzer):
    """首次延迟分析（启动 30 秒后）。"""
    logger.info("执行首次习惯分析...")
    try:
        window._on_manual_analyze()
    except Exception as e:
        logger.error(f"首次分析失败: {e}")


def _run_analysis(window, analyzer):
    """定时执行分析。"""
    logger.info("定时习惯分析触发")
    try:
        window._on_manual_analyze()
    except Exception as e:
        logger.error(f"定时分析失败: {e}")


def _setup_tray(app, window, spirit):
    """设置系统托盘。"""
    tray = QSystemTrayIcon()
    tray.setToolTip("🧠 桌面精灵")

    # 尝试设置图标（用程序生成简单的像素图标）
    try:
        from PyQt5.QtGui import QPixmap, QPainter, QColor, QBrush, QPainterPath
        pixmap = QPixmap(32, 32)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QBrush(QColor("#667eea")))
        path = QPainterPath()
        path.addRoundedRect(2, 2, 28, 28, 8, 8)
        painter.drawPath(path)
        painter.setPen(QColor("white"))
        painter.drawText(pixmap.rect(), Qt.AlignCenter, "🧠")
        painter.end()
        tray.setIcon(QIcon(pixmap))
    except Exception:
        pass  # 无图标也可运行

    menu = QMenu()

    show_action = QAction("📋 打开控制台", menu)
    show_action.triggered.connect(window.show)
    show_action.triggered.connect(window.raise_)
    menu.addAction(show_action)

    menu.addSeparator()

    hide_spirit_action = QAction("👋 隐藏精灵", menu)
    hide_spirit_action.triggered.connect(spirit.hide)
    menu.addAction(hide_spirit_action)

    show_spirit_action = QAction("👋 显示精灵", menu)
    show_spirit_action.triggered.connect(spirit.show)
    menu.addAction(show_spirit_action)

    menu.addSeparator()

    analyze_action = QAction("🔍 立即分析", menu)
    analyze_action.triggered.connect(lambda: window._on_manual_analyze())
    menu.addAction(analyze_action)

    menu.addSeparator()

    quit_action = QAction("❌ 退出", menu)
    quit_action.triggered.connect(app.quit)
    menu.addAction(quit_action)

    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda reason: window.show() if reason == QSystemTrayIcon.DoubleClick else None
    )
    tray.show()


if __name__ == "__main__":
    sys.exit(main())

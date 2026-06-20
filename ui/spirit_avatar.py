"""桌面精灵浮窗 —— 一个半透明、置顶、可拖动的可爱角色。

精灵的表情和提示文字会随学习状态变化：
- 🧠 思考中（分析中）
- ✨ 发现了新习惯
- ✅ 执行成功
- 💤 空闲中"""

import math
import time
import random
from PyQt5.QtWidgets import QWidget, QLabel, QVBoxLayout
from PyQt5.QtCore import Qt, QTimer, QRect, QPropertyAnimation, QPoint, pyqtSignal
from PyQt5.QtGui import QPainter, QColor, QFont, QBrush, QPainterPath, QPixmap


# 表情集与对应状态
MOODS = {
    "idle":    ("(◕‿◕)", "💤", "#BBDEFB", "我在这里哦~"),
    "thinking":("(⊙_⊙)", "🧠", "#FFF9C4", "正在学习你的习惯..."),
    "learned": ("☆⌒◕‿◕⌒☆", "✨", "#C8E6C9", "发现了新的习惯！"),
    "working": ("(•̀ᴗ•́)و", "⚡", "#FFE0B2", "正在执行操作..."),
    "happy":   ("(◕‿◕✿)", "🌟", "#E1BEE7", "今天学到了很多！"),
    "error":   ("(╯︵╰,)", "😅", "#FFCDD2", "哎呀出错了"),
    "busy":    ("(>_<)", "⏰", "#FFE0B2", "你工作好认真！"),
}


class SpiritAvatar(QWidget):
    """浮动桌面精灵。可拖动、置顶、响应式表情。"""

    # 用户点击精灵信号
    clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)

        # 窗口属性
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)

        # 尺寸
        self._size = 140
        self.setFixedSize(self._size, int(self._size * 1.3))

        # 状态
        self._mood = "idle"
        self._message = ""
        self._bounce_offset = 0
        self._breath_phase = 0
        self._drag_position = None
        self._habit_count = 0

        # 布局
        self._label = QLabel(self)
        self._label.setAlignment(Qt.AlignCenter)
        self._label.setWordWrap(True)
        self._label.setGeometry(5, 5, self._size - 10, self._size - 10)

        font = QFont("Segoe UI Emoji", 12)
        self._label.setFont(font)

        # 动画定时器（呼吸 + 浮动）
        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._animate)
        self._anim_timer.start(50)

        # 自动恢复 idle 状态
        self._return_timer = QTimer(self)
        self._return_timer.timeout.connect(lambda: self.set_mood("idle"))
        self._return_timer.setSingleShot(True)

        # 初始位置 —— 屏幕右下角
        self._place_initial()

        # 默认消息
        self.set_mood("idle")

    def _place_initial(self):
        """将精灵放置在屏幕右下角。"""
        from PyQt5.QtWidgets import QDesktopWidget
        desktop = QDesktopWidget().availableGeometry()
        x = desktop.width() - self._size - 30
        y = desktop.height() - int(self._size * 1.5) - 50
        self.move(x, y)

    # ── 状态变更 ──────────────────────────────────

    def set_mood(self, mood: str, message: str = ""):
        """切换精灵表情。"""
        if mood not in MOODS:
            mood = "idle"
        face, emoji, color, default_msg = MOODS[mood]
        self._mood = mood
        self._message = message or default_msg

        self._label.setText(f"{emoji}\n{face}\n{self._message}")
        self._label.setStyleSheet(f"color: #333; background: {color}; "
                                  f"border-radius: 10px; padding: 6px;")
        self.update()

        # 3 秒后回到空闲
        if mood != "idle":
            self._return_timer.start(3000)

    def notify_new_habit(self, count: int = 1):
        """通知精灵发现新习惯。"""
        self._habit_count += count
        msg = f"发现 {count} 个新习惯！共 {self._habit_count} 个"
        self.set_mood("learned", msg)

    def notify_executing(self, habit_name: str):
        """通知精灵正在执行。"""
        self.set_mood("working", f"执行: {habit_name[:10]}...")

    def notify_success(self, habit_name: str):
        """通知精灵执行成功。"""
        self.set_mood("happy", f"{habit_name[:10]} ✓")

    def notify_error(self, msg: str = ""):
        """通知精灵出错。"""
        self.set_mood("error", msg)

    # ── 动画 ──────────────────────────────────────

    def _animate(self):
        """呼吸浮动动画。"""
        self._breath_phase += 0.08
        bounce = math.sin(self._breath_phase) * 2
        if bounce != self._bounce_offset:
            self._bounce_offset = bounce
            pos = self.pos()
            # 缓慢上下浮动（不影响拖动）
            if not self._drag_position:
                self.move(pos.x(), pos.y() + (1 if bounce > 0 else -1))
                # 更安全的实现：只做视觉偏移
                self.update()

    def paintEvent(self, event):
        """绘制圆角背景。"""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        # 半透明背景
        color = QColor(MOODS.get(self._mood, MOODS["idle"])[2])
        color.setAlpha(200)
        painter.setBrush(QBrush(color))
        painter.setPen(Qt.NoPen)

        path = QPainterPath()
        rect = self.rect().adjusted(2, 2, -2, -2)
        path.addRoundedRect(rect, 16, 16)
        painter.drawPath(path)

        # 底部小尾巴（装饰）
        painter.setBrush(QBrush(color.darker(110)))
        tail = QPainterPath()
        tail.moveTo(self._size // 2 - 8, self._size - 4)
        tail.lineTo(self._size // 2, self._size + 6)
        tail.lineTo(self._size // 2 + 8, self._size - 4)
        tail.closeSubpath()
        painter.drawPath(tail)

    # ── 拖拽 ──────────────────────────────────────

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_position = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.LeftButton and self._drag_position:
            self.move(event.globalPos() - self._drag_position)
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self._drag_position:
                # 如果鼠标几乎没动，算点击
                moved = (event.globalPos() - (self._drag_position + self.pos())).manhattanLength()
                if moved < 5:
                    self.clicked.emit()
            self._drag_position = None
            event.accept()

    # ── 右键菜单 ──────────────────────────────────

    def contextMenuEvent(self, event):
        """右键菜单：快速操作。"""
        from PyQt5.QtWidgets import QMenu, QAction
        menu = QMenu(self)

        show_action = QAction("📋 查看习惯", self)
        show_action.triggered.connect(lambda: self.clicked.emit())
        menu.addAction(show_action)

        menu.addSeparator()

        refresh_action = QAction("🔄 立即分析", self)
        refresh_action.triggered.connect(lambda: self.set_mood("thinking", "正在分析..."))
        menu.addAction(refresh_action)

        menu.addSeparator()

        close_action = QAction("👋 隐藏精灵", self)
        close_action.triggered.connect(self.hide)
        menu.addAction(close_action)

        menu.exec_(event.globalPos())

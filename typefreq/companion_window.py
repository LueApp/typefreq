"""The companion's transparent, draggable desktop window."""
from __future__ import annotations

import time
from collections import deque
from urllib.parse import quote

from PyQt6.QtCore import QSettings, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QApplication, QDialog, QMenu, QWidget

from . import DISPLAY_NAME
from .companion_art import CatPose, HEIGHT, KEYBOARD_WIDTH, WIDTH, draw_cat
from .companion_editor import ProportionsEditor
from .companion_skin import BODY_RANGE, BUNDLED_COMIC, COMIC_PRESET, HEAD_ASPECT_RANGE, HEAD_RANGE, SPACING_RANGE, CatSkin

# Allow a tilted, enlarged cheek to extend beyond the left edge of the keyboard.
_SIDE_MARGIN = 8


class CatWindow(QWidget):
    received = pyqtSignal(str, list)

    def __init__(self, recording, speed, skin=None, *, styles=None):
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                 | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        super().__init__(flags=flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle(DISPLAY_NAME)
        self.show_word_screen = QSettings("Typefreq", "Cat").value("showWordScreen", COMIC_PRESET["show_word_screen"], type=bool)
        self.setFixedSize(WIDTH, HEIGHT)
        self.recording, self.speed = recording, speed
        self.styles = styles or {}
        name = "Custom"
        if self.styles:
            default_style = "Portrait" if "Portrait" in self.styles else COMIC_PRESET["style"]
            preferred = QSettings("Typefreq", "Cat").value("style", default_style, type=str)
            name = preferred if preferred in self.styles else next(iter(self.styles))
            skin = self.styles[name]
        self.load_style(name, skin)
        area = QApplication.primaryScreen().availableGeometry()
        self.move(area.right() - self.width() - 20, area.bottom() - self.height() - 20)
        self.pending = deque()
        self.drag_offset = None
        self.status = ""
        self.restart()
        self.received.connect(self.receive)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(66)

    def load_style(self, name, skin):
        self.style_name = name
        self.original_skin = skin
        self.percentages = (100, 100)
        self.head_spacing_px = 0
        self.head_aspect_percent = 100
        if isinstance(skin, CatSkin):
            # Use the sheet's identity so live, replay and --skin agree.
            scope = quote(str(skin.source), safe="") if skin.source else name
            if skin.source == BUNDLED_COMIC:
                scope = "bundled-comic"
            self.proportions_group = f"proportions/{scope}"
            settings = QSettings("Typefreq", "Cat")
            values = []
            controls = (("head", HEAD_RANGE), ("body", BODY_RANGE), ("head_spacing_px", SPACING_RANGE),
                        ("head_aspect_percent", HEAD_ASPECT_RANGE))
            for (part, (low, high)), default in zip(controls, skin.default_proportions):
                try:
                    value = int(settings.value(f"{self.proportions_group}/{part}", default))
                except (TypeError, ValueError, OverflowError):
                    value = default
                values.append(max(low, min(high, value)))
            self.percentages = tuple(values[:2])
            self.head_spacing_px, self.head_aspect_percent = values[2:]
            skin = skin.with_proportions(*values)
        self.apply_skin(skin)

    def apply_skin(self, skin):
        old_height = self.height()
        self.skin = skin
        margin = skin.top_margin if isinstance(skin, CatSkin) else 0
        width = WIDTH if self.show_word_screen else KEYBOARD_WIDTH
        self.setFixedSize(width + 2 * _SIDE_MARGIN, HEIGHT + margin)
        if self.isVisible() and self.height() != old_height:
            y = self.y() + old_height - self.height()
            self.move(self.x(), max(self.screen().availableGeometry().top(), y))
        self.update()

    def edit_proportions(self):
        editor = ProportionsEditor(self, self.style_name, self.original_skin, self.percentages,
                                   self.head_spacing_px, self.head_aspect_percent)
        if editor.exec() == QDialog.DialogCode.Accepted:
            self.percentages = editor.percentages
            self.head_spacing_px = editor.spacing.value()
            self.head_aspect_percent = editor.aspect.value()
            settings = QSettings("Typefreq", "Cat")
            for part, value in zip(("head", "body"), self.percentages):
                settings.setValue(f"{self.proportions_group}/{part}", value)
            settings.setValue(f"{self.proportions_group}/head_spacing_px", self.head_spacing_px)
            settings.setValue(f"{self.proportions_group}/head_aspect_percent", self.head_aspect_percent)
            self.apply_skin(editor.preview.skin)
        editor.deleteLater()

    def set_status(self, status):
        if self.status != status:
            self.status = status
            self.setToolTip(f"{status}\nDrag to move · Right-click for controls")

    def restart(self):
        self.pose = CatPose(time.monotonic())
        self.pending.clear()
        if self.recording is None:
            self.set_status("Connecting to the typing service")
        elif self.recording:
            start, first = time.monotonic() + .25, self.recording[0].ts
            for g in self.recording:
                self.pending.append((start + (g.ts - first) / self.speed, g))
            self.set_status("Replaying recorded input")
        else:
            self.set_status("No gestures in this recording")

    def receive(self, status, batch):
        self.set_status(status)
        if status != "Following live input":
            self.pending.clear()
            self.pose.reset_inputs()
        if batch:
            # Preserve the rhythm inside a poll, but never queue seconds of lag.
            start = time.monotonic()
            if self.pending:
                start = max(start, self.pending[-1][0])
            span = max(0.0, batch[-1].ts - batch[0].ts)
            scale = .24 / span if span > .24 else 1.0
            for g in batch:
                delay = max(0.0, g.ts - batch[0].ts) * scale
                self.pending.append((start + delay, g))
            self.timer.setInterval(24)

    def tick(self):
        now = time.monotonic()
        while self.pending and self.pending[0][0] <= now:
            due, gesture = self.pending.popleft()
            self.pose.react(gesture, due)
        if self.status == "Replaying recorded input" and not self.pending:
            self.pose.release_all(now)
            self.set_status("Replay finished")
        if isinstance(self.skin, CatSkin):
            self.pose.face_frame(now, self.skin)
        active = (self.pose.fading(now) or now - max(self.pose.last_key_at, self.pose.mouse_at) < .55
                  or (self.pending and self.pending[0][0] - now < .09))
        delay = 16 if self.pose.face_motion.moving else (24 if active else 80)
        if self.timer.interval() != delay:
            self.timer.setInterval(delay)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.translate(_SIDE_MARGIN, self.height() - HEIGHT)
        draw_cat(painter, self.pose, time.monotonic(), self.skin, show_word_screen=self.show_word_screen)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_offset = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event):
        if self.drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self.drag_offset)

    def mouseReleaseEvent(self, event):
        self.drag_offset = None

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.addAction(self.status).setEnabled(False)
        menu.addSeparator()
        screen = menu.addAction("Show word screen")
        screen.setCheckable(True)
        screen.setChecked(self.show_word_screen)
        if len(self.styles) > 1:
            style_menu = menu.addMenu("Cat style")
            for name, skin in self.styles.items():
                action = style_menu.addAction(name)
                action.setData(name)
                action.setCheckable(True)
                action.setChecked(skin is self.original_skin)
        if isinstance(self.original_skin, CatSkin):
            menu.addAction("Adjust proportions…", self.edit_proportions)
        if self.recording:
            menu.addAction("Replay from start", self.restart)
        menu.addAction("Close cat", self.close)
        chosen = menu.exec(event.globalPos())
        if chosen is screen:
            self.show_word_screen = screen.isChecked()
            QSettings("Typefreq", "Cat").setValue("showWordScreen", self.show_word_screen)
            self.apply_skin(self.skin)
        elif chosen and chosen.data() in self.styles:
            name = chosen.data()
            self.load_style(name, self.styles[name])
            QSettings("Typefreq", "Cat").setValue("style", name)

    def closeEvent(self, event):
        QApplication.quit()
        super().closeEvent(event)

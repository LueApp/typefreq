"""Interactive proportions preview for personal sprite sheets."""
import json
import time

from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                             QHBoxLayout, QLabel, QSlider, QSpinBox, QVBoxLayout, QWidget)

from .companion_activity import Gesture
from .companion_art import CatPose, HEIGHT, WIDTH, draw_cat
from .companion_motion import FaceMotion
from .companion_skin import BODY_RANGE, HEAD_ASPECT_RANGE, HEAD_RANGE, SPACING_RANGE


class _Preview(QWidget):
    def __init__(self, skin):
        super().__init__()
        self.skin = skin
        self.pose = CatPose()
        self.expression = None
        self.motion = FaceMotion(time.monotonic())
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.update)
        self.headroom = skin.with_proportions(HEAD_RANGE[1], BODY_RANGE[1], SPACING_RANGE[1],
                                              HEAD_ASPECT_RANGE[0]).top_margin
        self.setMinimumSize(380, 300)

    def set_pose(self, name):
        self.pose = CatPose()
        if name == "Typing":
            for key in ("KEY_F", "KEY_J"):
                self.pose.react(Gesture(1, "tap", key=key), 1)
        elif name == "Mouse click":
            self.pose.react(Gesture(1, "click", key="BTN_RIGHT"), 1)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#e3e6de"))
        p.drawRoundedRect(QRectF(self.rect()), 9, 9)
        # Keep the keyboard stationary and the zoom constant while editing.
        scale = min((self.width()-16)/WIDTH, (self.height()-12)/(HEIGHT+self.headroom+4))
        p.translate((self.width()-WIDTH*scale)/2, self.height()-6-HEIGHT*scale)
        p.scale(scale, scale)
        wanted = self.expression or self.pose.facial_expression(1.10)
        if not self.skin.layers or wanted not in self.skin.layers.expressions:
            wanted = "neutral"
        frame = self.motion.sample(wanted, time.monotonic(), auto_blink=False)
        draw_cat(p, self.pose, 1.10, self.skin, face_frame=frame)
        p.end()
        if self.motion.moving and not self.timer.isActive():
            self.timer.start()
        elif not self.motion.moving:
            self.timer.stop()


class ProportionsEditor(QDialog):
    def __init__(self, parent, style_name, original, percentages, head_spacing_px=0, head_aspect_percent=100):
        super().__init__(parent)
        self.setWindowTitle(f"{style_name} proportions")
        self.original = original
        layout = QVBoxLayout(self)
        self.preview = _Preview(original)
        layout.addWidget(self.preview, 1)

        form = QFormLayout()
        layout.addLayout(form)
        poses = QComboBox()
        poses.addItems(["Resting", "Typing", "Mouse click"])
        poses.currentTextChanged.connect(self.preview.set_pose)
        form.addRow("Preview pose", poses)
        if original.layers and original.layers.expressions:
            faces = QComboBox()
            faces.addItem("Automatic", None)
            for name in original.layers.expressions:
                faces.addItem(name.capitalize(), name)
            faces.currentIndexChanged.connect(lambda: self.preview_face(faces.currentData()))
            form.addRow("Preview face", faces)
        self.head = self._control(form, "Head size", HEAD_RANGE, percentages[0])
        self.aspect = self._control(form, "Head width / height", HEAD_ASPECT_RANGE, head_aspect_percent)
        self.aspect.setToolTip("100% uses the original shape. Higher values make the head wider and shorter.")
        self.body = self._control(form, "Body size", BODY_RANGE, percentages[1])
        self.spacing = self._control(form, "Head–body spacing", SPACING_RANGE, head_spacing_px, " px")
        form.addRow("", QLabel("Positive raises the head. Negative lowers it."))
        self.head.valueChanged.connect(self.refresh)
        self.aspect.valueChanged.connect(self.refresh)
        self.body.valueChanged.connect(self.refresh)
        self.spacing.valueChanged.connect(self.refresh)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel |
                                   QDialogButtonBox.StandardButton.RestoreDefaults)
        reset = buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults)
        reset.setText("Reset to defaults")
        reset.clicked.connect(self.reset)
        self.copy_button = buttons.addButton("Copy values", QDialogButtonBox.ButtonRole.ActionRole)
        self.copy_button.clicked.connect(self.copy_values)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.refresh()

    def _control(self, form, text, limits, value, suffix="%"):
        row = QHBoxLayout()
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(*limits)
        slider.setValue(value)
        slider.setAccessibleName(text)
        number = QSpinBox()
        number.setRange(*limits)
        number.setValue(value)
        number.setSuffix(suffix)
        number.setAccessibleName(text)
        slider.valueChanged.connect(number.setValue)
        number.valueChanged.connect(slider.setValue)
        row.addWidget(slider, 1)
        row.addWidget(number)
        label = QLabel(text)
        label.setBuddy(slider)
        form.addRow(label, row)
        return slider

    @property
    def percentages(self):
        return self.head.value(), self.body.value()

    def preview_face(self, expression):
        self.preview.expression = expression
        self.preview.update()

    def refresh(self):
        self.preview.skin = self.original.with_proportions(*self.percentages, self.spacing.value(),
                                                           self.aspect.value())
        self.copy_button.setText("Copy values")
        self.preview.update()

    def copy_values(self):
        head, body = self.percentages
        QApplication.clipboard().setText(json.dumps({"head_percent": head, "body_percent": body,
                                                      "head_spacing_px": self.spacing.value(),
                                                      "head_aspect_percent": self.aspect.value()}))
        self.copy_button.setText("Copied")

    def reset(self):
        head, body, spacing, aspect = self.original.default_proportions
        self.head.setValue(head)
        self.body.setValue(body)
        self.spacing.setValue(spacing)
        self.aspect.setValue(aspect)

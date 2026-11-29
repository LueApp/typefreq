"""A four-piece transparent sprite sheet rigged to the companion's input poses."""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from pathlib import Path

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QBitmap, QColor, QImage, QLinearGradient, QPainter, QPixmap, QRegion

from .companion_layers import CatLayers

HEAD_RANGE = (65, 175)
BODY_RANGE = (70, 140)
SPACING_RANGE = (-20, 20)  # logical pixels; positive lifts the head


@dataclass
class CatSkin:
    portrait: QPixmap
    blink: QPixmap
    foreleg: QPixmap
    tail: QPixmap
    source: Path | None = None
    head_scale: float = 1.0
    body_scale: float = 1.0
    layers: CatLayers | None = None
    head_spacing_px: int = 0

    @classmethod
    def load(cls, path: Path) -> CatSkin:
        sheet = QImage(str(path), "PNG")
        if sheet.isNull() or not sheet.hasAlphaChannel() or sheet.width() != sheet.height() or sheet.width() % 2:
            raise ValueError(f"{path} must be a square, transparent 2×2 PNG sprite sheet")
        size = sheet.width() // 2
        tiles = [sheet.copy(x * size, y * size, size, size) for y in range(2) for x in range(2)]
        bounds = []
        for tile in tiles:
            mask = QRegion(QBitmap.fromImage(tile.createAlphaMask()))
            if mask.isEmpty() or mask == QRegion(tile.rect()):
                raise ValueError(f"{path} needs an isolated sprite in each quadrant")
            # Preserve fine whiskers and semi-transparent fur beyond the solid silhouette.
            pad = max(2, round(size * .035))
            bounds.append(mask.boundingRect().adjusted(-pad, -pad, pad, pad).intersected(tile.rect()))
        bounds[0] = bounds[1] = bounds[0].united(bounds[1])
        portrait, blink, leg, tail = (QPixmap.fromImage(tile.copy(box)) for tile, box in zip(tiles, bounds))

        # Feather the upper join where the moving leg emerges from the chest ruff.
        fade = QLinearGradient(0, 0, 0, leg.height() * .30)
        fade.setColorAt(0, QColor(0, 0, 0, 0))
        fade.setColorAt(1, QColor(0, 0, 0, 255))
        painter = QPainter(leg)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        painter.fillRect(leg.rect(), fade)
        painter.end()
        return cls(portrait, blink, leg, tail, path.resolve(),
                   layers=CatLayers.split(portrait, blink, path))

    def with_proportions(self, head_percent: int, body_percent: int, head_spacing_px: int = 0) -> CatSkin:
        """Scale around the neck joint and offset only the head."""
        if (head_percent, body_percent, head_spacing_px) == (100, 100, 0):
            return self
        if self.layers is None:
            self.layers = CatLayers.split(self.portrait, self.blink, self.source)
        return replace(self, head_scale=head_percent / 100, body_scale=body_percent / 100,
                       head_spacing_px=head_spacing_px)

    @property
    def top_margin(self):
        if self.layers is None:
            return 0
        neck = self.layers.joint.y() / self.portrait.height()
        height = (1 - neck) * self.body_scale + neck * self.head_scale
        return max(0, math.ceil((height - 1) * 126)) + max(0, self.head_spacing_px)

    def draw_body(self, p, lean, idle, gaze, tap, blink, expression="neutral", amount=1.0):
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.translate(99 + 38*self.body_scale + lean, 119)
        p.rotate(5 * idle)
        p.drawPixmap(QRectF(-10, -66, 64, 68), self.tail, QRectF(self.tail.rect()))
        p.restore()

        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.translate(99 + lean, 123 + tap * 1.7)
        tilt = gaze * 1.5 + .45 * idle
        w, h = self.portrait.width(), self.portrait.height()
        unit = (123 + idle * .8) / h
        p.save()
        p.rotate(tilt)
        p.scale(unit, unit)
        body, head = self.body_scale, self.head_scale
        body_rect = QRectF(-w/2 * body, -h * body, w * body, h * body)
        sprite = self.blink if blink else self.portrait
        torso = self.layers.torso if self.layers else sprite
        p.drawPixmap(body_rect, torso, QRectF(torso.rect()))
        p.restore()
        if self.layers:
            layers = self.layers
            p.translate(0, -self.head_spacing_px)
            p.rotate(tilt)
            p.scale(unit, unit)
            joint = layers.joint
            x = body_rect.left() + (body-head) * joint.x()
            y = body_rect.top() + (body-head) * joint.y()
            layers.draw_face(p, QRectF(x, y, w*head, h*head), "blink" if blink else expression, amount)
        p.restore()

    def draw_foreleg(self, p, hand, shoulder, toe):
        dx, dy = toe[0] - shoulder[0], toe[1] - shoulder[1]
        length = math.hypot(dx, dy)
        # Stretch the sleeve while keeping the toes the same size on far reaches.
        width = 23
        tip = min(16, length * .60)
        src = self.foreleg
        split = round(src.height() * .64)
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.translate(*shoulder)
        p.rotate(math.degrees(math.atan2(-dx, dy)))
        if hand == 0:
            p.scale(-1, 1)
        p.drawPixmap(QRectF(-width/2, -5, width, length-tip+5),
                     src, QRectF(0, 0, src.width(), split))
        p.drawPixmap(QRectF(-width/2, length-tip, width, tip),
                     src, QRectF(0, split, src.width(), src.height()-split))
        p.restore()

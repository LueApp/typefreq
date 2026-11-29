"""A four-piece transparent sprite sheet rigged to the companion's input poses."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, replace
from pathlib import Path

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QBitmap, QColor, QImage, QLinearGradient, QPainter, QPixmap, QRegion, QTransform

from .companion_layers import CatLayers
from .companion_leg import Foreleg

HEAD_RANGE = (65, 175)
HEAD_ASPECT_RANGE = (80, 130)
BODY_RANGE = (70, 140)
SPACING_RANGE = (-20, 20)  # logical pixels; positive lifts the head
BUNDLED_COMIC = Path(__file__).resolve().parent / "presets" / "comic.png"
COMIC_PRESET = json.loads(BUNDLED_COMIC.with_suffix(".json").read_text(encoding="utf-8"))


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
    toe_row: float | None = None
    head_aspect: float = 1.0

    @property
    def default_proportions(self):
        if self.source == BUNDLED_COMIC:
            return (COMIC_PRESET["head_percent"], COMIC_PRESET["body_percent"],
                    COMIC_PRESET["head_spacing_px"], COMIC_PRESET["head_aspect_percent"])
        return 100, 100, 0, 100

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
        # Register the visible toe rather than the transparent padding below it.
        toe_row = QRegion(QBitmap.fromImage(leg.toImage().createAlphaMask())).boundingRect().bottom() + .5

        # Feather the upper join where the moving leg emerges from the chest ruff.
        fade = QLinearGradient(0, 0, 0, leg.height() * .30)
        fade.setColorAt(0, QColor(0, 0, 0, 0))
        fade.setColorAt(1, QColor(0, 0, 0, 255))
        painter = QPainter(leg)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        painter.fillRect(leg.rect(), fade)
        painter.end()
        return cls(portrait, blink, leg, tail, path.resolve(),
                   layers=CatLayers.split(portrait, blink, path), toe_row=toe_row)

    def with_proportions(self, head_percent: int, body_percent: int, head_spacing_px: int = 0,
                         head_aspect_percent: int = 100) -> CatSkin:
        """Set head size and shape around the neck joint independently of the torso."""
        head, body, aspect = head_percent / 100, body_percent / 100, head_aspect_percent / 100
        if (head, body, head_spacing_px, aspect) == (
                self.head_scale, self.body_scale, self.head_spacing_px, self.head_aspect):
            return self
        if self.layers is None:
            self.layers = CatLayers.split(self.portrait, self.blink, self.source)
        return replace(self, head_scale=head, body_scale=body, head_spacing_px=head_spacing_px,
                       head_aspect=aspect)

    @property
    def head_height_scale(self):
        # Reciprocal axis factors change the ratio while preserving the selected head area.
        return self.head_scale / math.sqrt(self.head_aspect)

    @property
    def top_margin(self):
        if self.layers is None:
            return 0
        neck = self.layers.joint.y() / self.portrait.height()
        height = (1 - neck) * self.body_scale + neck * self.head_height_scale
        return max(0, math.ceil((height - 1) * 126)) + max(0, self.head_spacing_px)

    def torso_transform(self, lean, idle, gaze, tap):
        transform = QTransform()
        transform.translate(99 + lean, 123 + tap * 1.7)
        transform.rotate(gaze * 1.5 + .45 * idle)
        height = (123 + idle * .8) * self.body_scale
        transform.scale(height * self.portrait.width() / self.portrait.height(), height)
        return transform

    def draw_body(self, p, lean, idle, gaze, tap, blink, expression="neutral", amount=1.0,
                  *, behind_head=None):
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.translate(99 + 38*self.body_scale + lean, 119)
        p.rotate(5 * idle)
        p.drawPixmap(QRectF(-10, -66, 64, 68), self.tail, QRectF(self.tail.rect()))
        p.restore()

        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        tilt = gaze * 1.5 + .45 * idle
        w, h = self.portrait.width(), self.portrait.height()
        unit = (123 + idle * .8) / h
        p.setTransform(self.torso_transform(lean, idle, gaze, tap), True)
        body = self.body_scale
        body_rect = QRectF(-w/2 * body, -h * body, w * body, h * body)
        sprite = self.blink if blink else self.portrait
        torso = self.layers.torso if self.layers else sprite
        p.drawPixmap(QRectF(-.5, -1, 1, 1), torso, QRectF(torso.rect()))
        p.restore()
        if behind_head is not None:
            behind_head()
        if self.layers:
            layers = self.layers
            p.save()
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.translate(99 + lean, 123 + tap * 1.7 - self.head_spacing_px)
            p.rotate(tilt)
            p.scale(unit, unit)
            joint = layers.joint
            head_y = self.head_height_scale
            head_x = head_y * self.head_aspect
            x = body_rect.left() + (body-head_x) * joint.x()
            y = body_rect.top() + (body-head_y) * joint.y()
            layers.draw_face(p, QRectF(x, y, w*head_x, h*head_y), "blink" if blink else expression, amount)
            p.restore()

    def draw_foreleg(self, p, hand, shoulder, toe):
        leg = Foreleg.place(hand, shoulder, toe, math.sqrt(self.body_scale))
        leg.draw_sprite(p, self.foreleg, hand, self.toe_row)

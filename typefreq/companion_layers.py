"""Split a painted bust at the chin, keeping the seated torso in its own layer."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from math import ceil
from pathlib import Path

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QBitmap, QColor, QImage, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient, QRegion


# A curved cut for existing sheets. An artist can trace a particular ruff in
# <sheet>.neck.json using points relative to the jointly trimmed blink frames.
_DEFAULT_SEAM = ((.19, .38), (.26, .42), (.37, .47), (.50, .50),
                 (.63, .47), (.74, .42), (.81, .38))

EXPRESSIONS = ("focused", "surprised", "curious", "side-eye", "wink", "yawn")
MOTION_ROWS = (*EXPRESSIONS, "blink")
MOTION_STEPS = 12
ANCHORED_LAYOUT = "registered-endpoints-v1"


def _fur_torso(portrait, mask, points, feather_step):
    """Make an overlapping chest plate for a soft, independently moving head."""
    w, h = portrait.width(), portrait.height()
    left, right = points[0], points[-1]
    # Reflect the actual chest fur into the usually hidden neck. Preserve
    # the original coat throughout the head's feathered edge: complementary
    # half-alpha layers would only give 75% coverage under source-over.
    overlap = ceil(14 * feather_step) + 2
    below = min(h-1, max(pt.y() for pt in points) + .014*h)
    fill = QPixmap(w, h)
    fill.fill(Qt.GlobalColor.transparent)
    p = QPainter(fill)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.save()
    p.setClipRect(QRectF(0, 0, w, max(0, h-overlap)))
    p.translate(0, 2*below)
    p.scale(1, -1)
    chest = QRectF(0, below, w, h-below)
    p.drawPixmap(chest, portrait, chest)
    p.restore()
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    p.drawPixmap(0, -overlap, mask)
    p.end()

    # Round the exposed shoulders all the way to the sides. One continuous
    # upper edge avoids a hard boundary at the ends of the chin profile.
    cap = QPainterPath(QPointF(0, left.y() + .025*h))
    cap.quadTo((left.x()+right.x())/2, min(left.y(), right.y()) - .28*h,
               w, right.y() + .025*h)
    cap.lineTo(w, h + overlap)
    cap.lineTo(0, h + overlap)
    cap.closeSubpath()
    coverage = QPixmap(w, h)
    coverage.fill(Qt.GlobalColor.transparent)
    p = QPainter(coverage)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
    for step in range(-7, 8):
        p.fillPath(cap.translated(0, step * feather_step / 3), QColor(255, 255, 255, 17))
    p.end()

    torso = portrait.copy()
    p = QPainter(torso)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
    p.drawPixmap(0, 0, fill)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    p.drawPixmap(0, 0, coverage)
    p.end()
    return torso


def _expression_faces(source: Path | None, face: QPixmap) -> dict[str, QPixmap]:
    """Register six transparent head sprites to the existing resting head."""
    path = source.with_suffix(".expressions.png") if source else None
    if not path or not path.is_file():
        return {}
    sheet = QImage(str(path), "PNG")
    if sheet.isNull() or not sheet.hasAlphaChannel() or sheet.width() % 3 or sheet.height() % 2:
        return {}
    w, h = sheet.width() // 3, sheet.height() // 2
    target = QRegion(QBitmap.fromImage(face.toImage().createAlphaMask())).boundingRect()
    if target.isEmpty():
        return {}
    faces = {}
    for index, name in enumerate(EXPRESSIONS):
        tile = sheet.copy((index % 3)*w, (index // 3)*h, w, h)
        mask = QRegion(QBitmap.fromImage(tile.createAlphaMask()))
        if mask.isEmpty() or mask == QRegion(tile.rect()):
            return {}
        bounds = mask.boundingRect()
        # Register the ink silhouette, but paint the entire tile so its
        # antialiased edges and whiskers survive the alignment.
        sprite = QPixmap(face.size())
        sprite.fill(Qt.GlobalColor.transparent)
        p = QPainter(sprite)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.translate(target.x(), target.y())
        p.scale(target.width() / bounds.width(), target.height() / bounds.height())
        p.drawImage(-bounds.x(), -bounds.y(), tile)
        p.end()
        faces[name] = sprite
    return faces


@dataclass
class CatLayers:
    face: QPixmap
    blink: QPixmap
    torso: QPixmap
    joint: QPointF
    expressions: dict[str, QPixmap] = field(default_factory=dict)
    motion: QPixmap | None = None
    face_bounds: QRect = field(default_factory=QRect)
    motion_has_targets: bool = False
    _feature_mask: QPixmap | None = field(default=None, init=False, repr=False)
    _settled_faces: dict[str, QPixmap] = field(default_factory=dict, init=False, repr=False)

    def _make_feature_mask(self):
        """Feather eyes/brows and muzzle into the original coat, inside the outline."""
        b = self.face_bounds
        tile = self.face.copy(b)
        solid = (QRegion(QBitmap.fromImage(tile.toImage().createAlphaMask()))
                 if tile.hasAlphaChannel() else QRegion(tile.rect()))
        inset = max(1, round(min(b.width(), b.height()) * .04))
        interior = solid
        for _ in range(inset):
            interior = interior & interior.translated(1, 0) & interior.translated(-1, 0)
            interior = interior & interior.translated(0, 1) & interior.translated(0, -1)
        mask = QPixmap(b.size())
        mask.fill(Qt.GlobalColor.transparent)
        p = QPainter(mask)
        p.setClipRegion(interior)
        p.setPen(Qt.PenStyle.NoPen)
        gradient = QRadialGradient(QPointF(0, 0), 1)
        gradient.setColorAt(0, Qt.GlobalColor.white)
        gradient.setColorAt(.76, Qt.GlobalColor.white)
        gradient.setColorAt(1, QColor(255, 255, 255, 0))
        for cx, cy, rx, ry in ((.34, .45, .22, .245), (.68, .45, .22, .245),
                               (.29, .595, .215, .15), (.72, .595, .215, .15),
                               (.52, .65, .205, .30)):
            p.save()
            p.translate(cx * b.width(), cy * b.height())
            p.scale(rx * b.width(), ry * b.height())
            p.setBrush(gradient)
            p.drawEllipse(QRectF(-1, -1, 2, 2))
            p.restore()
        p.end()
        return mask

    def _on_resting_head(self, patch):
        """Composite moving features in skin coordinates before scaling the head."""
        if self._feature_mask is None:
            self._feature_mask = self._make_feature_mask()
        p = QPainter(patch)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        p.drawPixmap(0, 0, self._feature_mask)
        p.end()
        result = self.face.copy()
        p = QPainter(result)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
        p.drawPixmap(self.face_bounds.topLeft(), patch)
        p.end()
        return result

    def draw_face(self, p, rect, name, amount):
        target = self.blink if name == "blink" else self.expressions.get(name, self.face)
        if amount <= 0 or target is self.face:
            p.drawPixmap(rect, self.face, QRectF(self.face.rect()))
            return

        if self.face_bounds.isEmpty():
            self.face_bounds = self.face.rect()
        bounds = QRectF(self.face_bounds)
        if amount >= 1 and name in self._settled_faces:
            sprite = self._settled_faces[name]
            p.drawPixmap(rect, sprite, QRectF(sprite.rect()))
            return
        # Only blend adjacent, feature-aligned drawings when an atlas exists.
        # Older skins interpolate their two endpoints with the same timing.
        steps = MOTION_STEPS if self.motion is not None else 1
        at = min(amount, 1.0) * steps
        left = int(at)
        fraction = at - left
        if self.motion is not None:
            columns = steps if self.motion_has_targets else steps-1
            w = self.motion.width() // columns
            h = self.motion.height() // len(MOTION_ROWS)

        def source(index):
            if index == 0:
                return self.face, bounds
            if index == steps and (self.motion is None or not self.motion_has_targets):
                return target, bounds
            return self.motion, QRectF((index-1)*w, MOTION_ROWS.index(name)*h, w, h)

        # Add weighted premultiplied pixels on transparency. Stacking two
        # translucent heads directly on the torso would show fur through them.
        def weighted(index, opacity):
            part = QPixmap(self.face_bounds.size())
            part.fill(Qt.GlobalColor.transparent)
            sampler = QPainter(part)
            sampler.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            sampler.setOpacity(opacity)
            sprite, area = source(index)
            sampler.drawPixmap(QRectF(part.rect()), sprite, area)
            sampler.end()
            return part

        mixed = weighted(left, 1-fraction)
        if fraction:
            incoming = weighted(left+1, fraction)
            blend = QPainter(mixed)
            blend.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
            blend.drawPixmap(0, 0, incoming)
            blend.end()
        sprite = self._on_resting_head(mixed)
        if amount >= 1:
            self._settled_faces[name] = sprite
        p.drawPixmap(rect, sprite, QRectF(sprite.rect()))

    @classmethod
    def split(cls, portrait: QPixmap, blink: QPixmap, source: Path | None):
        seam, outline = _DEFAULT_SEAM, None
        profile = source.with_suffix(".neck.json") if source else None
        if profile and profile.is_file():
            try:
                spec = json.loads(profile.read_text())
                points = [(float(x), float(y)) for x, y in spec["seam"]]
                if (len(points) >= 2 and points[0][0] < points[-1][0]
                        and all(0 < x < 1 and 0 < y < 1 for x, y in points)):
                    seam = points
                    if isinstance(spec.get("outline"), str):
                        outline = QColor(spec["outline"])
            except (OSError, ValueError, TypeError, KeyError):
                pass
        w, h = portrait.width(), portrait.height()
        points = [QPointF(x*w, y*h) for x, y in seam]
        left, right = points[0], points[-1]
        joint = (left + right) / 2
        cut = QPainterPath(QPointF(0, -h))
        cut.lineTo(0, left.y() - .14*h)
        cut.cubicTo(0, left.y() - .08*h, left.x() * .75, left.y() - .025*h, left.x(), left.y())
        for point in points[1:]:
            cut.lineTo(point)
        cut.cubicTo(right.x() + (w-right.x())*.25, right.y() - .025*h,
                    w, right.y() - .08*h, w, right.y() - .14*h)
        cut.lineTo(w, -h)
        cut.closeSubpath()

        mask = QPixmap(w, h)
        mask.fill(Qt.GlobalColor.transparent)
        p = QPainter(mask)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        inked = outline is not None and outline.isValid()
        feather_step = .006 * h
        if inked:
            p.fillPath(cut, Qt.GlobalColor.white)
        else:
            # A soft matte along the lower cheek follows painted fur. The
            # feather is baked once and only affects the head/torso join.
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
            for step in range(-7, 8):
                p.fillPath(cut.translated(0, step * feather_step), QColor(255, 255, 255, 17))
        p.end()

        def masked(sprite, mode):
            layer = sprite.copy()
            painter = QPainter(layer)
            painter.setCompositionMode(mode)
            painter.drawPixmap(0, 0, mask)
            painter.end()
            return layer

        mode = QPainter.CompositionMode
        if inked:
            torso = masked(portrait, mode.CompositionMode_DestinationOut)
            # Continue the chest behind the chin. A smaller head can reveal this
            # rounded neckline; the visible shoulders and chest retain their pixels.
            upper_edge = QPainterPath(left)
            upper_edge.quadTo(joint.x(), min(left.y(), right.y()) - .13*h, right.x(), right.y())
            patch = QPainterPath(upper_edge)
            for point in reversed(points):
                patch.lineTo(point)
            patch.closeSubpath()
            box = patch.boundingRect()
            below = min(h-1, max(pt.y() for pt in points) + .014*h)
            backing = QPixmap(w, h)
            backing.fill(Qt.GlobalColor.transparent)
            p = QPainter(backing)
            p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            p.setPen(QPen(outline, .011*h, cap=Qt.PenCapStyle.RoundCap))
            p.drawPath(upper_edge)
            p.setClipPath(patch)
            p.drawPixmap(box, portrait, QRectF(box.left(), below, box.width(), min(.07*h, h-below)))
            p.setClipping(False)
            p.setCompositionMode(mode.CompositionMode_DestinationIn)
            p.drawPixmap(0, 0, portrait)
            p.end()
            p = QPainter(torso)
            p.setCompositionMode(mode.CompositionMode_DestinationOver)
            p.drawPixmap(0, 0, backing)
            p.end()
        else:
            torso = _fur_torso(portrait, mask, points, feather_step)
        face = masked(portrait, mode.CompositionMode_DestinationIn)
        expressions = _expression_faces(source, face)
        bounds = QRegion(QBitmap.fromImage(face.toImage().createAlphaMask())).boundingRect()
        bounds = bounds.adjusted(-4, -4, 4, 4).intersected(face.rect())
        path = source.with_suffix(".motion.png") if source else None
        motion = None
        has_targets = False
        if expressions and path and path.is_file():
            sheet = QImage(str(path), "PNG")
            has_targets = sheet.text("typefreq-layout") == ANCHORED_LAYOUT
            columns = MOTION_STEPS if has_targets else MOTION_STEPS-1
            if (not sheet.isNull() and sheet.hasAlphaChannel() and
                    sheet.width() % columns == 0 and sheet.height() % len(MOTION_ROWS) == 0):
                motion = QPixmap.fromImage(sheet)
        return cls(face, masked(blink, mode.CompositionMode_DestinationIn), torso, joint,
                   expressions, motion, bounds, has_targets)

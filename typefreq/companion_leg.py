"""Foreleg geometry in desk coordinates, from the shoulder to the contact point."""
from __future__ import annotations

import math
from dataclasses import dataclass

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF, QTransform


class PawReach:
    def __init__(self):
        self.target = None
        self.position = None
        self.origin = None
        self.started = 0.0
        self.duration = 0.0
        self.lift = 0.0

    def follow(self, target, point, onset, now):
        if self.position is None:
            self.target, self.position = target, point
        if target != self.target:
            self.target, self.origin = target, self.position
            distance = math.dist(self.origin, point)
            self.started = min(onset, now)
            self.duration = min(.09, .025 + distance*.00055)
            self.lift = min(4.0, distance*.08)
        if self.origin is None or now >= self.started + self.duration:
            self.position, self.origin = point, None
        else:
            t = max(0.0, (now-self.started)/self.duration)
            k = t*t*(3-2*t)
            x, y = self.origin
            self.position = (x+(point[0]-x)*k, y+(point[1]-y)*k-self.lift*math.sin(math.pi*t))
        return self.position


@dataclass
class Foreleg:
    # Cross-sections of the sleeve, followed by the rigid mitten at the tip.
    sections: list[tuple[float, QPointF, QPointF]]

    @classmethod
    def place(cls, hand, shoulder, toe, size=1.0):
        root, end = QPointF(*shoulder), QPointF(*toe)
        delta = end - root
        distance = math.hypot(delta.x(), delta.y())
        aim = math.atan2(delta.x(), delta.y())
        desk_angle = max(-.58, min(.58, .55 * aim))
        clearance = min(1.0, max(0.0, (delta.y()-12*size)/(16*size)))
        angle = aim + clearance * (desk_angle-aim)
        forward = QPointF(math.sin(angle), math.cos(angle))
        tip = min(16 * size, distance * .49)
        wrist = end - tip * forward
        span = wrist - root
        length = math.hypot(span.x(), span.y())
        # Tuck the elbow to the outside of its own shoulder. The wrist turns
        # back toward the desk so the toes still face the key or mouse button.
        outward = 1 if hand else -1
        elbow = root + span * .38 + QPointF(outward * min(9*size, length*.25), min(2*size, length*.1))
        approach = wrist - forward * min(13 * size, length * .38)
        sleeve_angle = math.atan2(span.x(), span.y())
        sections = []
        for i in range(9):
            t = i / 8
            u = 1 - t
            center = root*(u**3) + elbow*(3*u*u*t) + approach*(3*u*t*t) + wrist*(t**3)
            # Distribute wrist rotation along the sleeve. Rotating the entire
            # width at a sharp bend can fold adjacent texture strips over.
            roll = sleeve_angle + (angle-sleeve_angle)*t
            normal = QPointF(math.cos(roll), -math.sin(roll))
            half = normal * (11.5 * size)
            sections.append((.64*t, center-half, center+half))
        half = QPointF(forward.y(), -forward.x()) * (11.5 * size)
        sections.append((1.0, end-half, end+half))
        return cls(sections)

    def draw_sprite(self, p, sprite, hand, toe_row=None):
        w = sprite.width()
        h = sprite.height() if toe_row is None else toe_row
        for (v0, left0, right0), (v1, left1, right1) in zip(self.sections, self.sections[1:]):
            src = QRectF(0, v0*h, w, (v1-v0)*h)
            quad = QPolygonF([left0, right0, right1, left1] if hand else
                             [right0, left0, left1, right1])
            corners = QPolygonF([src.topLeft(), src.topRight(), src.bottomRight(), src.bottomLeft()])
            transform = QTransform()
            if QTransform.quadToQuad(corners, quad, transform):
                p.save()
                p.setClipRect(quad.boundingRect().adjusted(-1, -1, 1, 1), Qt.ClipOperation.IntersectClip)
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                p.setTransform(transform, True)
                if v1 == 1:
                    src.setBottom(sprite.height())  # preserve fine fur below the contact point
                p.drawPixmap(src, sprite, src)
                p.restore()

    def draw_calico(self, p, cream, ink):
        # Draw the same bent limb with the calico's rounded, inked toes.
        _, wl, wr = self.sections[-2]
        _, tl, tr = self.sections[-1]
        tip = (tl + tr) * .5
        leg = QPainterPath(self.sections[0][1])
        for _, left, _ in self.sections[1:-1]:
            leg.lineTo(left)
        leg.cubicTo(tl, tip, tip)
        leg.cubicTo(tip, tr, wr)
        for _, _, right in reversed(self.sections[:-2]):
            leg.lineTo(right)
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.fillPath(leg, QColor(cream))
        p.setPen(QPen(QColor(ink), 1.8, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(leg)
        for f in (.38, .63):
            toe = tl + (tr-tl)*f
            wrist = wl + (wr-wl)*f
            p.setPen(QPen(QColor("#c6ac91"), 1.2, cap=Qt.PenCapStyle.RoundCap))
            p.drawLine(toe*.91+wrist*.09, toe*.71+wrist*.29)
        p.restore()

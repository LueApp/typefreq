"""Input-driven desktop cat at a mechanical keyboard, drawn in logical pixels."""
from __future__ import annotations

import math
from dataclasses import dataclass

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen

from .companion_activity import Gesture, MODIFIERS, MOUSE_LABELS, WordUpdate
from .companion_keyboard import KEYCAPS, Keycap
from .companion_leg import Foreleg, PawReach
from .companion_motion import FaceMotion
from .companion_skin import CatSkin

KEYBOARD_WIDTH = 265
WIDTH, HEIGHT = 316, 191
INK = "#312b31"
CREAM = "#fff0ce"
GINGER = "#d98246"
COAL = "#4a444b"
MINT = "#9ee5bb"
GOLD = "#ffc873"
BUTTON_COLORS = {"BTN_LEFT": GOLD, "BTN_RIGHT": MINT}
KEY_HOLD, KEY_FADE = .45, 1.15
WORD_IDLE_HOLD, WORD_END_HOLD, WORD_FADE = 2.0, 1.35, 1.65


def _fade(now, start, duration):
    t = max(0.0, min(1.0, (now-start)/duration))
    return 1 - t*t*(3-2*t)


def _shade(color, strength, shadow):
    a, b = QColor(color), QColor(shadow)
    return QColor.fromRgbF(b.redF()+(a.redF()-b.redF())*strength,
                           b.greenF()+(a.greenF()-b.greenF())*strength,
                           b.blueF()+(a.blueF()-b.blueF())*strength)


@dataclass
class Contact:
    cap: Keycap | None  # mouse contacts have no keyboard cap
    down: float
    up: float | None = None
    label_box: QRectF | None = None

    def depth(self, now):
        if self.up is None:
            return 1.0
        # Even a press and release in the same paint frame should visibly land.
        lift = max(self.down + .08, self.up)
        return 1 - min(1, max(0, (now - lift) / .12))

    def key_opacity(self, now):
        return 1.0 if self.up is None else _fade(now, self.up + KEY_HOLD, KEY_FADE)


def _place_label(preferred_x, preferred_y, width, occupied):
    preferred_x = max(2, min(KEYBOARD_WIDTH-width-2, preferred_x))
    best = QRectF(preferred_x, preferred_y, width, 14)
    best_distance = math.inf
    y = preferred_y
    while y >= 2 and preferred_y-y < best_distance:
        spans = sorted((box.left()-2, box.right()+2) for box in occupied
                       if box.top() < y+15 and box.bottom() > y-1)
        start = 2
        for left, right in [*spans, (KEYBOARD_WIDTH-2, KEYBOARD_WIDTH)]:
            if start + width <= left:
                x = max(start, min(preferred_x, left-width))
                distance = math.hypot(x-preferred_x, y-preferred_y)
                if distance < best_distance:
                    best, best_distance = QRectF(x, y, width, 14), distance
            start = max(start, right)
        y -= 16
    return best


class CatPose:
    def __init__(self, started_at=0.0):
        self.started_at = started_at
        self.face_motion = FaceMotion(started_at)
        self.paw_reaches = [PawReach(), PawReach()]
        self.posture_at = None
        self.lean = self.gaze = 0.0
        self.surprised_until = -math.inf
        self.contacts: dict[str, Contact] = {}
        self.recent_chord = ()
        self.chord_until = -math.inf
        self.released_chord = ()
        self.chord_fade_at = -math.inf
        self.last_button = ""
        self.last_key_at = -math.inf
        self.strokes = 0
        self.mouse_at = -math.inf
        self.pointer = None
        self.offset = (0.0, 0.0)
        self.kind = ""
        self.delta = 0
        self.word = ""
        self.word_until = -math.inf
        self.previous_word = ""
        self.previous_word_until = -math.inf

    def release_all(self, now):
        for code in self.contacts:
            self.release(code, now)

    def reset_inputs(self):
        self.contacts.clear()
        self.paw_reaches = [PawReach(), PawReach()]
        self.word = ""
        self.previous_word = ""
        self.recent_chord = ()
        self.released_chord = ()
        self.last_button = ""
        self.mouse_at = -math.inf
        self.last_key_at = -math.inf
        self.surprised_until = -math.inf

    def held_inputs(self):
        codes = (code for code, contact in self.contacts.items() if contact.up is None)
        return tuple(sorted(codes, key=lambda code: (code in MOUSE_LABELS, code not in MODIFIERS)))

    def press(self, code, now):
        self.released_chord = ()
        previous = self.contacts.pop(code, None)
        box = previous.label_box if previous and previous.key_opacity(now) else None
        self.contacts[code] = Contact(KEYCAPS.get(code), now, label_box=box)
        held = self.held_inputs()
        self.recent_chord = held if len(held) > 1 else ()
        # Ordinary overlapping letters keep the typing expression. React
        # to a shortcut or to the two mouse buttons going down together.
        if (any(code in MODIFIERS for code in held) and any(code not in MODIFIERS for code in held)
                or all(button in held for button in MOUSE_LABELS)):
            self.surprised_until = now + .85
        # Save the actual overlap at the input edge. An entire shortcut can
        # be pressed and released between two frames, especially during replay.
        self.chord_until = now + .36

    def release(self, code, now):
        contact = self.contacts.get(code)
        if contact is None or contact.up is not None:
            return False
        held = self.held_inputs()
        if len(held) > 1:
            self.released_chord = (self.recent_chord if now < self.chord_until
                                   and len(self.recent_chord) > len(held) else held)
            self.chord_fade_at = now + KEY_HOLD
        contact.up = now
        return True

    def chord_badge(self, now):
        chord = self.chord(now)
        if chord:
            return chord, 1.0
        opacity = _fade(now, self.chord_fade_at, KEY_FADE)
        if not opacity:
            self.released_chord = ()
        return self.released_chord, opacity

    def word_frame(self, now):
        opacity = _fade(now, self.word_until, WORD_FADE)
        previous_opacity = _fade(now, self.previous_word_until, WORD_FADE)
        if not opacity:
            self.word = ""
        if not previous_opacity:
            self.previous_word = ""
        if self.word:
            return self.word, opacity, self.previous_word, previous_opacity
        return self.previous_word, previous_opacity if self.previous_word else 0.0, "", 0.0

    def fading(self, now):
        return ((self.word and self.word_until <= now < self.word_until + WORD_FADE)
                or (self.previous_word and self.previous_word_until <= now < self.previous_word_until + WORD_FADE)
                or (self.released_chord and self.chord_fade_at <= now < self.chord_fade_at + KEY_FADE)
                or any(c.cap and c.up is not None and c.up + KEY_HOLD <= now < c.up + KEY_HOLD + KEY_FADE
                       for c in self.contacts.values()))

    def chord(self, now):
        held = self.held_inputs()
        if len(held) > 1:
            return held
        return self.recent_chord if now < self.chord_until else ()

    def mouse_buttons(self, now):
        held = tuple(code for code in MOUSE_LABELS
                     if code in self.contacts and self.contacts[code].up is None)
        if held:
            return held
        if self.last_button and now - self.mouse_at < .34:
            recent = tuple(code for code in self.chord(now) if code in MOUSE_LABELS)
            return recent or (self.last_button,)
        return ()

    def facial_expression(self, now):
        if now < self.surprised_until:
            return "surprised"
        buttons = self.mouse_buttons(now)
        if buttons:
            return "side-eye" if buttons == ("BTN_RIGHT",) else "curious"
        if self.mouse_at >= self.last_key_at and now - self.mouse_at < .85:
            return "side-eye" if self.last_button == "BTN_RIGHT" else "curious"
        if now - self.last_key_at < .75 or any(c.cap and c.up is None for c in self.contacts.values()):
            return "focused"

        # Quiet stretches between idle expressions make each one readable.
        idle = max(0.0, now - max(self.started_at, self.last_key_at, self.mouse_at))
        phase = idle % 18
        if 2.2 <= phase < 3.6:
            return "wink"
        if 8.0 <= phase < 9.4:
            return "side-eye"
        if 14.0 <= phase < 15.6:
            return "yawn"
        return "neutral"

    def face_frame(self, now, skin):
        wanted = self.facial_expression(now) if skin and skin.layers and skin.layers.expressions else "neutral"
        return self.face_motion.sample(wanted, now)

    def follow_gaze(self, lean, gaze, now):
        # The paw can strike immediately while the shoulders and head turn
        # toward it over several frames.
        follow = 1.0 if self.posture_at is None else -math.expm1(-max(0.0, now-self.posture_at)/.085)
        self.posture_at = now
        self.lean += (lean-self.lean) * follow
        self.gaze += (gaze-self.gaze) * follow
        return self.lean, self.gaze

    def keyboard_frame(self, now):
        visible = {}
        paws = [None, None]
        for code, contact in tuple(self.contacts.items()):
            depth = contact.depth(now)
            if depth <= 0:
                if contact.cap is None or not contact.key_opacity(now):
                    del self.contacts[code]
                continue
            if contact.cap is None:
                continue
            visible[code] = depth
            hand = contact.cap.hand
            previous = paws[hand]
            # A fresh strike has priority, then a held key, then a lifting paw.
            # This lets a paw return to a held modifier after hitting a letter.
            priority = (depth == 1, contact.down)
            if previous is None or priority >= (visible[previous.cap.code] == 1, previous.down):
                paws[hand] = contact
        return visible, paws

    def react(self, gesture: Gesture | WordUpdate, now: float):
        if isinstance(gesture, WordUpdate):
            self.word = gesture.text
            self.word_until = now + WORD_IDLE_HOLD
            if not self.word:
                self.previous_word = ""
            return
        if gesture.kind == "word_end":
            if self.word:
                self.previous_word = self.word
                self.previous_word_until = now + WORD_END_HOLD if now < self.word_until else self.word_until
                self.word = ""
            return
        if gesture.kind == "reset":
            self.reset_inputs()
            return
        if gesture.kind in ("tap", "hold", "release"):
            cap = KEYCAPS.get(gesture.key)
            if cap is None:
                return
            current = self.contacts.get(cap.code)
            if gesture.kind == "release":
                self.release(cap.code, now)
            elif gesture.kind == "tap" or current is None or current.up is not None:
                self.press(cap.code, now)
                if gesture.kind == "tap":
                    self.strokes += 1
                if cap.hand == 1:
                    self.mouse_at = -math.inf
                    self.last_button = ""
            self.last_key_at = now
        elif gesture.kind in ("click", "mouse_up", "scroll_x", "scroll_y"):
            if gesture.kind == "click":
                self.word = ""
                self.previous_word = ""
            if gesture.kind == "mouse_up":
                if not self.release(gesture.key, now):
                    return
            elif gesture.kind == "click" and gesture.key in MOUSE_LABELS:
                self.press(gesture.key, now)
            self.last_button = gesture.key if gesture.key in MOUSE_LABELS else ""
            self.kind = "click" if gesture.kind == "mouse_up" else gesture.kind
            if self.pointer is not None:
                dx, dy = gesture.x - self.pointer[0], gesture.y - self.pointer[1]
                self.offset = (6 * math.tanh(dx / 80), 4 * math.tanh(dy / 80))
            self.pointer = (gesture.x, gesture.y)
            self.mouse_at = now
            self.delta = gesture.delta


def _draw_word_screen(p, word, opacity, previous, previous_opacity):
    p.save()
    p.translate(210, 47)
    p.setPen(QPen(QColor(INK), 1.6))
    p.setBrush(QColor("#9aa39a"))
    p.drawRoundedRect(QRectF(43, 39, 13, 15), 2, 2)
    p.drawRoundedRect(QRectF(30, 52, 39, 4), 2, 2)
    p.setBrush(QColor("#d3c8af"))
    p.drawRoundedRect(QRectF(0, 0, 101, 42), 5, 5)
    p.setBrush(QColor("#223831"))
    p.drawRoundedRect(QRectF(5, 5, 91, 29), 3, 3)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(MINT))
    p.drawEllipse(QRectF(88, 36, 3, 3))
    font = QFont("monospace")
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPixelSize(12)
    p.setFont(font)
    text_box = QRectF(10, 6, 80, 20)
    value = p.fontMetrics().elidedText(word, Qt.TextElideMode.ElideLeft, int(text_box.width())-5)
    align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    if value and opacity < 1:
        p.setOpacity(2*opacity*(1-opacity))
        p.setPen(QColor("#10221b"))
        p.drawText(text_box.translated(1, 1.5), align, value)
    p.setOpacity(opacity)
    p.setPen(_shade("#e0f7d6", opacity, "#729b83"))
    p.drawText(text_box, align, value)
    cursor = text_box.left() + p.fontMetrics().horizontalAdvance(value) + 1
    p.fillRect(QRectF(cursor, 20, 4, 1.5), QColor(MINT))
    p.setOpacity(1-opacity)
    p.fillRect(QRectF(text_box.left()+1, 20, 4, 1.5), QColor(MINT))
    if previous:
        font.setPixelSize(9)
        p.setFont(font)
        p.setOpacity(.72*previous_opacity)
        p.setPen(_shade("#9bc7ad", previous_opacity, "#466253"))
        trail = p.fontMetrics().elidedText(previous, Qt.TextElideMode.ElideLeft, 80)
        p.drawText(QRectF(11, 23, 80, 10), align, trail)
    p.restore()


def draw_cat(p: QPainter, pose: CatPose, now: float, skin: CatSkin | None = None, *, expression=None,
             face_frame=None, show_word_screen=True):
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    def pen(color, width=1.8):
        if not color:
            return Qt.PenStyle.NoPen
        return QPen(QColor(color), width, Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)

    def path(fill, stroke, start, *segments, width=1.8):
        curve = QPainterPath(QPointF(*start))
        for segment in segments:
            if len(segment) == 6:
                curve.cubicTo(*segment)
            else:
                curve.lineTo(*segment)
        if fill:
            curve.closeSubpath()
        p.setPen(pen(stroke, width))
        p.setBrush(QColor(fill) if fill else Qt.BrushStyle.NoBrush)
        p.drawPath(curve)

    def oval(x, y, w, h, fill, stroke=None, width=1.8):
        p.setPen(pen(stroke, width))
        p.setBrush(QColor(fill))
        p.drawEllipse(QRectF(x, y, w, h))

    def line(color, a, b, width=1.6):
        path(None, color, a, b, width=width)

    def cap(x, y, w, h, fill):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(fill))
        p.drawRoundedRect(QRectF(x, y, w, h), 1.1, 1.1)

    age = max(0.0, now - pose.mouse_at)
    buttons = pose.mouse_buttons(now)
    chord, chord_opacity = pose.chord_badge(now)
    reaching = bool(buttons) or (pose.kind in ("click", "scroll_x", "scroll_y") and age < .52)
    reach = min(1.0, max(0.0, (.52 - age) / .16)) if reaching else 0.0
    if buttons:
        reach = 1.0
    visible, paws = pose.keyboard_frame(now)
    taps = [contact.depth(now) if contact else 0.0 for contact in paws]
    mx = 235 + pose.offset[0]
    my = 132 + pose.offset[1]
    idle = math.sin(now * 2)
    body_scale = skin.body_scale if skin else 1.0
    half_span = (.24 * 123 * skin.portrait.width()/skin.portrait.height() if skin else 30) * body_scale
    homes = (99 - half_span, 99 + half_span)
    offsets = [(paw.cap.contact[0]-homes[i])*taps[i] for i, paw in enumerate(paws)
               if paw and not (i == 1 and reaching)]
    if reaching:
        offsets.append((mx-homes[1])*reach)
    # Shift weight toward distant controls. Opposing chord targets share
    # the reach, and the resting paw can brace against the keyboard.
    lean = 0.0
    if offsets:
        low, high = max(offsets)-43, min(offsets)+43
        lean = (low+high)/2 if low > high else min(high, max(low, 0))
        lean = min(65, max(0, lean))

    oval(10, 157, 237, 12, "#36313b38")

    # Follow the last striking paw with the eyes.
    focus = max((c for c in paws if c), key=lambda c: c.down, default=None)
    gaze = 2.5 * reach
    if focus and not reaching:
        gaze = 2.5 * math.tanh((focus.cap.contact[0] - 92) / 42) * focus.depth(now)
    lean, gaze = pose.follow_gaze(lean, gaze, now)
    blink = now % 4.7 < .13
    legs = []
    if skin:
        torso = skin.torso_transform(lean, idle, gaze, max(taps))
    for hand, sign in enumerate((-1, 1)):
        if skin:
            shoulder = torso.map(QPointF(sign * .24, -.32))
            anchor = shoulder.x(), shoulder.y()
        else:
            anchor = homes[hand] + lean, 83
        x, y = 99 + sign*24*body_scale + .28*lean, 114 + .45*idle
        target, onset = "rest", now
        contact = paws[hand]
        if contact:
            target, onset = contact.cap.code, contact.down
            tx, ty = contact.cap.contact
            x += (tx-x) * taps[hand]
            y += (ty+1.2-y) * taps[hand]
            y -= 3 * max(0, 1-(now-onset)/.04)
        if hand == 1 and reaching:
            side = (-1 if buttons[0] == "BTN_LEFT" else 1) if len(buttons) == 1 else 0
            target, onset = ("mouse", side), pose.mouse_at
            x += (mx + 7*side - x) * reach
            y += (my - 5 - y) * reach
            flick = pose.delta * 3 * max(0, 1-age/.18)
            if pose.kind == "scroll_x":
                x += flick
            elif pose.kind == "scroll_y":
                y -= flick
        toe = pose.paw_reaches[hand].follow(target, (x,y), onset, now)
        legs.append(Foreleg.place(hand, anchor, toe, math.sqrt(body_scale)))

    def draw_legs(upper):
        p.save()
        # The ruff covers the shoulders; toes are in front of the desk.
        edge = 106  # behind the back row, including its antialiased rim
        clip = QRectF(0, -HEIGHT, WIDTH, HEIGHT+edge) if upper else QRectF(0, edge, WIDTH, HEIGHT-edge)
        p.setClipRect(clip, Qt.ClipOperation.IntersectClip)
        for hand, leg in enumerate(legs):
            if skin:
                leg.draw_sprite(p, skin.foreleg, hand, skin.toe_row)
            else:
                leg.draw_calico(p, CREAM, INK)
        p.restore()

    def behind_head():
        if show_word_screen:
            _draw_word_screen(p, *pose.word_frame(now))
        draw_legs(True)

    if skin is not None:
        if expression is not None:
            skin.draw_body(p, lean, idle, gaze, max(taps), False, expression,
                           behind_head=behind_head)
        else:
            frame = face_frame or pose.face_frame(now, skin)
            skin.draw_body(p, lean, idle, gaze, max(taps), False, frame.name, frame.amount,
                           behind_head=behind_head)
    else:
        # A hooked, dark-tipped tail behind the haunch.
        p.save()
        p.translate(135 + lean, 109)
        p.rotate(4 * idle)
        path(GINGER, INK, (-9, -4), (8, 2, 28, -3, 29, -22),
             (28, -32, 22, -38, 27, -44), (33, -50, 40, -42, 41, -32),
             (49, -1, 28, 15, 1, 12), (-9, -4))
        path(COAL, None, (28, -26), (29, -33, 22, -39, 28, -44),
             (35, -49, 39, -39, 40, -31), (36, -26, 33, -29, 28, -26))
        p.restore()

        p.save()
        p.translate(lean, 0)
        path(CREAM, INK, (68, 61), (56, 73, 45, 100, 50, 116),
             (70, 125, 120, 127, 147, 117), (149, 94, 137, 71, 126, 60))
        path(COAL, None, (128, 67), (139, 76, 146, 100, 145, 115),
             (137, 120, 125, 120, 117, 120), (125, 107, 108, 87, 128, 67))
        path("#e2c8a5", None, (73, 76), (88, 85, 113, 84, 123, 76),
             (118, 88, 92, 92, 73, 76))
        p.restore()
        behind_head()
        p.save()
        p.translate(lean, 0)

        # Ears, forehead and cheeks share one continuous silhouette.
        p.save()
        p.translate(2 * reach, idle * .65 + max(taps) * 1.4)
        path(CREAM, INK, (59, 48), (58, 36, 61, 14, 65, 10),
             (69, 9, 78, 18, 86, 25), (97, 21, 108, 22, 117, 25),
             (123, 20, 132, 10, 136, 12), (140, 19, 140, 38, 138, 48),
             (148, 63, 137, 79, 124, 83), (101, 92, 69, 83, 61, 74),
             (55, 68, 52, 58, 59, 48))
        path(GINGER, None, (60, 48), (60, 34, 62, 15, 65, 12),
             (70, 12, 80, 23, 85, 27), (88, 26, 90, 25, 93, 25),
             (90, 36, 92, 44, 85, 52), (79, 60, 64, 61, 57, 62),
             (56, 57, 57, 51, 60, 48))
        path(COAL, None, (107, 24), (112, 24, 114, 26, 118, 26),
             (125, 20, 131, 14, 135, 14), (138, 21, 138, 40, 136, 48),
             (141, 53, 142, 59, 139, 63), (132, 61, 121, 66, 114, 58),
             (109, 52, 115, 33, 107, 24))
        path("#e6a193", None, (64, 37), (65, 27, 65, 19, 67, 18),
             (72, 19, 76, 25, 79, 29))
        path("#d6a19b", None, (124, 29), (128, 24, 133, 18, 134, 19),
             (136, 24, 134, 33, 134, 38))
        for x, y in ((76, 32), (81, 35)):
            path(None, "#ab643e", (x, y), (x-1, y+4, x-2, y+6, x-5, y+8), width=2)
        for x in (76, 111):
            if blink:
                path(None, INK, (x, 54), (x+4, 57, x+9, 57, x+13, 53), width=2.3)
            else:
                oval(x, 47.5, 13.5, 13, "#f4c16a", INK)
                oval(x+5+gaze, 49 + max(taps), 5, 9, INK)
                oval(x+5+gaze, 49 + max(taps), 2.3, 2.3, "#fffaf0")
        oval(88, 57, 13, 10, "#fff8e7")
        oval(99, 57, 13, 10, "#fff8e7")
        path("#bb776d", INK, (95, 59), (102, 59), (99, 63), width=1.2)
        path(None, INK, (99, 63), (98, 67, 95, 67, 93, 65), width=1.2)
        path(None, INK, (99, 63), (100, 67, 104, 67, 106, 65), width=1.2)
        for a, b in [((72, 61), (52, 57)), ((72, 65), (51, 66)),
                     ((124, 63), (145, 60)), ((123, 67), (144, 70))]:
            line(INK, a, b, 1.2)
        p.restore()
        p.restore()

    # Perspective keyboard with raised keycaps, brass trim and a mint spacebar.
    path("#535556", INK, (17, 108), (206, 108), (225, 160), (224, 165),
         (4, 165), (3, 160))
    path("#a99b8d", INK, (17, 108), (206, 108), (225, 160), (3, 160))
    font = QFont("Sans Serif")
    font.setPixelSize(5)
    p.setFont(font)
    center = Qt.AlignmentFlag.AlignCenter
    for key in KEYCAPS.values():
        depth = visible.get(key.code, 0.0)
        y = key.y + depth * 1.2
        color = "#eee6d4"
        if key.code == "KEY_SPACE":
            color = "#a8c8b6"
        elif key.code in ("KEY_ESC", "KEY_ENTER"):
            color = "#e2ad87"
        cap(key.x, y, key.width, key.height, color)
        contact = pose.contacts.get(key.code)
        if contact:
            glow = contact.key_opacity(now) * (.68 + .32*depth)
            p.save()
            p.setOpacity(glow*(1-glow))
            cap(key.x+.8, y+1, key.width, key.height, INK)
            p.setOpacity(glow)
            cap(key.x, y, key.width, key.height, _shade((GOLD, MINT)[key.hand], glow, "#737266"))
            p.restore()
        p.setPen(QColor(INK))
        p.drawText(QRectF(key.x, y, key.width, key.height), center, key.legend)
    line("#d0bd99", (9, 162.5), (219, 162.5), 1)

    path(None, INK, (mx+1, my-10), (mx+3, 112, 259, 121, 260, 106), width=1.6)
    oval(mx-14, my-14, 28, 33, "#98b9ad", INK)
    for code, sign in (("BTN_LEFT", -1), ("BTN_RIGHT", 1)):
        inset = 1 if code in buttons else 0
        path(BUTTON_COLORS[code] if code in buttons else "#d9e5d8", "#58665e", (mx + sign, my-13+inset),
             (mx+sign*8, my-13+inset, mx+sign*13, my-7+inset, mx+sign*13, my+inset),
             (mx+sign, my+inset), width=1)
    cap(mx-1.7, my-10, 3.4, 7, INK)

    draw_legs(False)
    # Readable key names follow the contact point. The small cap remains
    # visible below the toes, even when two adjacent keys are struck together.
    font.setPixelSize(10)
    font.setBold(True)
    p.setFont(font)

    def badge(box, text, fill, foreground, strength, radius=4, alignment=center):
        p.save()
        if strength < 1:
            p.setOpacity(2*strength*(1-strength))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(INK))
            p.drawRoundedRect(box.translated(1, 1.5), radius, radius)
        p.setOpacity(strength)
        p.setPen(pen(INK, 1))
        p.setBrush(_shade(fill, strength, "#545354"))
        p.drawRoundedRect(box, radius, radius)
        p.setPen(QColor(foreground))
        p.drawText(box, alignment, text)
        p.restore()

    # keyboard_frame has already pruned expired contacts. Keep each badge
    # in its assigned space through release, even as other labels come and go.
    labels = [c for c in pose.contacts.values() if c.cap is not None]
    occupied = [c.label_box for c in labels if c.label_box is not None]
    if show_word_screen:
        occupied.append(QRectF(215, 52, 91, 29))  # the miniature screen's text area
    for contact in labels:
        key = contact.cap
        if contact.label_box is None:
            width = p.fontMetrics().horizontalAdvance(key.label) + 9
            tx, ty = key.contact
            contact.label_box = _place_label(tx-width if key.hand == 0 else tx, ty-29, width, occupied)
            occupied.append(contact.label_box)
        badge(contact.label_box, key.label, (GOLD, MINT)[key.hand], INK, contact.key_opacity(now))
    if buttons:
        label = MOUSE_LABELS[buttons[0]] if len(buttons) == 1 else "Both buttons"
        width = p.fontMetrics().horizontalAdvance(label) + 10
        box = _place_label(mx-width/2, my-44, width, occupied)
        fill = BUTTON_COLORS[buttons[0]] if len(buttons) == 1 else CREAM
        badge(box, label, fill, INK, 1.0)
    if chord and any(code in KEYCAPS for code in chord):
        labels = [MOUSE_LABELS[c] if c in MOUSE_LABELS else KEYCAPS[c].label for c in chord]
        text = " + ".join(labels)
        flags = center | Qt.TextFlag.TextWordWrap
        bounds = QFontMetricsF(font, p.device()).boundingRect(QRectF(0, 0, KEYBOARD_WIDTH-16, HEIGHT), flags, text)
        box = QRectF(0, 0, bounds.width()+12, bounds.height()+4)
        box.moveCenter(QPointF(KEYBOARD_WIDTH/2, HEIGHT-3-box.height()/2))
        badge(box, text, INK, CREAM, chord_opacity, 5, flags)
    if reaching and age < .23:
        if pose.kind == "click":
            if buttons:
                for code in buttons:
                    contact = pose.contacts.get(code)
                    if contact and now - contact.down < .18:
                        sign = -1 if code == "BTN_LEFT" else 1
                        line(BUTTON_COLORS[code], (mx+15*sign, my-6), (mx+19*sign, my-9), 2)
                        line(BUTTON_COLORS[code], (mx+16*sign, my-2), (mx+21*sign, my-2), 2)
            else:
                line("#66a98d", (mx+15, my-3), (mx+19, my-6), 2)
        else:
            p.save()
            p.translate(mx+16, my-10)
            if pose.kind == "scroll_x":
                p.rotate(90)
            p.scale(1, pose.delta)
            path(None, "#66a98d", (-3, 1), (0, -2), (3, 1), width=2)
            p.restore()

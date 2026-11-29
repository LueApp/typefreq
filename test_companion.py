import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from typefreq.companion import RecorderClient, replay_data
from typefreq.companion_activity import Gesture, WordUpdate
from typefreq.companion_keyboard import KEYCAPS
from typefreq.input_recorder import InputRecorder


class CompanionTests(unittest.TestCase):
    def test_export_uses_only_visible_gestures_in_recorded_order(self):
        recorder = InputRecorder()
        recorder.set_enabled(True)
        for source, action, data in [
            ("keyboard", "key_down", {"key": "KEY_Q", "buffer": "private"}),
            ("keyboard", "key_down", {"paused": True}),
            ("keyboard", "key_up", {}),
            ("keyboard", "key_hold", {}),
            ("tracker", "secure_context_drop", {}),
            ("tracker", "word_emitted", {"word": "private"}),
            ("mouse", "mouse_click", {"pressed": True, "x": 11, "y": 22}),
            ("mouse", "mouse_click", {"pressed": False}),
            ("mouse", "mouse_scroll", {"axis": "horizontal", "delta": -3}),
        ]:
            recorder.record(source, action, data)
        replay = replay_data(recorder.export_payload())
        self.assertEqual([g[1:] for g in replay], [
            ("tap", 0, 0, 0, "KEY_Q"), ("reset", 0, 0, 0, ""),
            ("click", 11, 22, 0, ""), ("scroll_x", 0, 0, -1, ""),
        ])
        tail = recorder.companion_activity(0, physical_keys=True)
        self.assertEqual(tail["gestures"], replay)
        anonymous = recorder.companion_activity(0)["gestures"]
        self.assertEqual(anonymous, [g[:5] for g in replay if g.kind != "reset"])
        self.assertEqual(tail["max_seq"], 9)
        self.assertEqual(recorder.companion_activity(None)["gestures"], [])
        self.assertEqual(recorder.companion_activity(9, timeout=0)["gestures"], [])

    def test_clear_wrap_disable_and_restart(self):
        recorder = InputRecorder(limit=2)
        recorder.set_enabled(True)
        for _ in range(3):
            recorder.record("keyboard", "key_down")
        self.assertEqual(len(recorder.companion_activity(0)["gestures"]), 2)
        self.assertEqual(recorder.companion_activity(100)["gestures"], [])
        recorder.set_enabled(False)
        self.assertEqual(recorder.companion_activity(1)["gestures"], [])
        recorder.clear()
        recorder.set_enabled(True)
        self.assertEqual(recorder.companion_activity(1)["gestures"], [])

    def test_older_service_advances_to_export_cursor(self):
        client = RecorderClient(8788)
        state = {"enabled": True, "max_seq": 3}
        client.get = Mock(side_effect=[
            FileNotFoundError(), state, state, dict(state, max_seq=4),
            {"enabled": True, "max_seq": 5, "entries": [
                {"seq": i, "ts": i, "source": "keyboard", "action": "key_down", "data": {"key": "KEY_J"}}
                for i in (3, 4, 5)
            ]},
        ])
        self.assertEqual(client.read(None), (True, 3, []))
        self.assertEqual(client.read(3), (True, 3, []))
        self.assertEqual(client.read(3), (True, 5, [
            Gesture(4, "tap", key="KEY_J"), Gesture(5, "tap", key="KEY_J"),
        ]))

    def test_keyed_feed_matches_replay_and_resets_after_a_gap(self):
        recorder = InputRecorder(limit=3)
        recorder.set_enabled(True)
        for action in ("key_down", "key_down", "key_hold", "key_up"):
            recorder.record("keyboard", action, {"key": "KEY_ENTER", "buffer": "private"})
        response = recorder.companion_activity(0, physical_keys=True, detailed_inputs=True, include_words=True,
                                               word_ends=True)
        batch = response["gestures"]
        self.assertEqual([g.kind for g in batch], ["reset", "tap", "hold", "release"])
        self.assertEqual(batch[1:], replay_data(recorder.export_payload()))
        client = RecorderClient(8788)
        client.get = Mock(return_value=response)
        self.assertEqual(client.read(0), (True, 4, batch))
        client.get.assert_called_once_with("/api/companion/key-activity?buttons=1&words=2&after=0")

    def test_word_screen_follows_edits_and_clears_without_reading_raw_keys(self):
        recorder = InputRecorder()
        recorder.set_enabled(True)
        for source, action, data in [
            ("keyboard", "key_down", {"key": "KEY_C", "buffer": "ignored"}),
            ("tracker", "char_buffered", {"buffer": "C"}),
            ("tracker", "char_buffered", {"buffer": "Ca"}),
            ("tracker", "backspace", {"buffer": "C"}),
            ("tracker", "backspace_repeated", {"buffer": ""}),
            ("tracker", "char_buffered", {"buffer": "Cat"}),
            ("tracker", "boundary", {"key": "KEY_SPACE"}),
            ("tracker", "ime_drop", {}),
            ("tracker", "secure_context_drop", {"buffer": "ignored"}),
        ]:
            recorder.record(source, action, data)
        opts = {"physical_keys": True, "detailed_inputs": True}
        plain = recorder.companion_activity(0, **opts)
        self.assertFalse(any(g.kind == "word" for g in plain["gestures"]))
        old = recorder.companion_activity(0, **opts, include_words=True)
        self.assertNotIn("word_end", [g.kind for g in old["gestures"]])
        full = recorder.companion_activity(0, **opts, include_words=True, word_ends=True)
        batch = full["gestures"]
        self.assertEqual([g.text for g in batch if isinstance(g, WordUpdate)], ["C", "Ca", "C", "", "Cat", ""])
        self.assertEqual([g.kind for g in batch[-3:]], ["word_end", "word", "reset"])
        self.assertEqual(batch[-1].kind, "reset")
        self.assertEqual(replay_data(recorder.export_payload()), batch)
        client = RecorderClient(8788)
        client.get = Mock(return_value=full)
        self.assertEqual(client.read(0)[2], batch)

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_word_screen_pixels_expire_and_reset(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QImage, QPainter
        from PyQt6.QtWidgets import QApplication
        from typefreq.companion_art import CatPose, HEIGHT, WIDTH, draw_cat

        app = QApplication.instance() or QApplication(["typefreq-test", "-platform", "offscreen"])
        self.assertIsNotNone(app)
        pose = CatPose()

        def display(t):
            frame = QImage(WIDTH, HEIGHT, QImage.Format.Format_ARGB32_Premultiplied)
            frame.fill(Qt.GlobalColor.transparent)
            p = QPainter(frame)
            draw_cat(p, pose, t)
            p.end()
            return frame.copy(217, 53, 85, 26)

        blank = display(1)
        pose.react(WordUpdate(1, "word", "Hello"), 1)
        self.assertNotEqual(display(1.1), blank)
        self.assertNotEqual(display(3.8), blank)
        self.assertNotEqual(display(3.8), display(3.3))
        self.assertEqual(display(4.8), blank)
        pose.react(WordUpdate(4, "word", "Hello"), 4)
        pose.react(Gesture(4.1, "reset"), 4.1)
        self.assertEqual(display(4.1), blank)

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_released_keys_and_chords_fade_without_holding_the_paws(self):
        from typefreq.companion_art import CatPose
        pose = CatPose()
        pose.react(Gesture(0, "tap", key="KEY_A"), 0)
        pose.react(Gesture(.1, "tap", key="KEY_S"), .1)
        pose.release_all(.2)
        chord = ("KEY_A", "KEY_S")
        self.assertEqual(pose.chord_badge(.55), (chord, 1))
        self.assertEqual(pose.keyboard_frame(.55), ({}, [None, None]))
        self.assertEqual(pose.held_inputs(), ())
        self.assertEqual(pose.chord(.55), ())
        for t in (.8, 1.3):
            codes, alpha = pose.chord_badge(t)
            self.assertEqual(codes, chord)
            self.assertTrue(0 < alpha < 1)
            self.assertEqual(pose.contacts["KEY_A"].key_opacity(t), alpha)
        pose.react(Gesture(1.32, "tap", key="KEY_A"), 1.32)
        self.assertEqual(pose.contacts["KEY_A"].key_opacity(1.32), 1)
        self.assertEqual(pose.chord_badge(1.32)[0], ())
        pose.keyboard_frame(2)
        self.assertNotIn("KEY_S", pose.contacts)
        pose.reset_inputs()
        self.assertFalse(pose.contacts)
        self.assertEqual(pose.chord_badge(2)[0], ())

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_new_keystrokes_keep_earlier_labels_visible_until_their_own_expiry(self):
        from PyQt6.QtCore import QRectF, Qt
        from PyQt6.QtGui import QImage, QPainter
        from PyQt6.QtWidgets import QApplication
        from typefreq.companion_art import CatPose, HEIGHT, WIDTH, draw_cat

        app = QApplication.instance() or QApplication(["typefreq-test", "-platform", "offscreen"])
        self.assertIsNotNone(app)
        pose = CatPose()

        class Painter(QPainter):
            def drawText(self, rect, flags, text):
                if self.font().pixelSize() == 10 and self.font().bold():
                    self.badges[text] = QRectF(rect), self.opacity()
                return super().drawText(rect, flags, text)

        def labels(t):
            image = QImage(WIDTH, HEIGHT, QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(Qt.GlobalColor.transparent)
            painter = Painter(image)
            painter.badges = {}
            draw_cat(painter, pose, t)
            painter.end()
            return painter.badges

        pose.react(Gesture(0, "tap", key="KEY_A"), 0)
        original = labels(.01)["A"]
        pose.react(Gesture(.08, "release", key="KEY_A"), .08)
        pose.react(Gesture(.19, "tap", key="KEY_S"), .19)
        seq = labels(.20)
        self.assertEqual(set(seq), {"A", "S"})
        self.assertEqual(seq["A"], original)
        self.assertFalse(seq["A"][0].intersects(seq["S"][0]))
        pose.react(Gesture(.22, "tap", key="KEY_D"), .22)
        chord = labels(.24)
        self.assertEqual(set(chord), {"A", "S", "D", "S + D"})
        self.assertEqual(chord["S"], seq["S"])
        self.assertTrue(all(not chord["D"][0].intersects(seq[k][0]) for k in seq))
        pose.release_all(.30)
        fading = labels(1.05)
        self.assertLess(fading["A"][1], fading["S"][1])
        pose.react(Gesture(1.1, "tap", key="KEY_A"), 1.1)
        self.assertEqual(labels(1.11)["A"], original)
        self.assertEqual(set(labels(2)), {"A"})
        pose.reset_inputs()
        self.assertEqual(labels(2.01), {})

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_completed_word_lingers_beside_new_input_and_clears_on_reset(self):
        from typefreq.companion_art import CatPose
        pose = CatPose()
        pose.react(WordUpdate(0, "word", "hello"), 0)
        pose.react(Gesture(.2, "word_end"), .2)
        self.assertEqual(pose.word_frame(1)[:2], ("hello", 1))
        pose.react(WordUpdate(1, "word", "w"), 1)
        current, alpha, old, old_alpha = pose.word_frame(2)
        self.assertEqual((current, alpha, old), ("w", 1, "hello"))
        self.assertTrue(0 < old_alpha < 1)
        pose.react(Gesture(2.1, "word_end"), 2.1)
        pose.react(Gesture(2.2, "word_end"), 2.2)
        self.assertEqual(pose.word_frame(2.2)[0], "w")
        pose.react(WordUpdate(2.3, "word", ""), 2.3)
        self.assertEqual(pose.word_frame(2.3), ("", 0, "", 0))
        pose.react(WordUpdate(3, "word", "hello"), 3)
        pose.react(Gesture(3.1, "word_end"), 3.1)
        pose.react(Gesture(3.2, "reset"), 3.2)
        self.assertEqual(pose.word_frame(3.2), ("", 0, "", 0))

    def test_mouse_edges_and_mid_shortcut_recording(self):
        recorder = InputRecorder()
        recorder.set_enabled(True)
        recorder.record("keyboard", "key_down", {"key": "KEY_C", "mods": ["KEY_LEFTCTRL"]})
        for code, pressed in (("BTN_MOUSE", True), ("BTN_RIGHT", True),
                              ("BTN_LEFT", False), ("BTN_RIGHT", False)):
            recorder.record("mouse", "mouse_click", {"button": code, "pressed": pressed, "x": 9, "y": 1})
        replay = replay_data(recorder.export_payload())
        self.assertEqual([(g.kind, g.key) for g in replay], [
            ("hold", "KEY_LEFTCTRL"), ("tap", "KEY_C"), ("click", "BTN_LEFT"),
            ("click", "BTN_RIGHT"), ("mouse_up", "BTN_LEFT"), ("mouse_up", "BTN_RIGHT"),
        ])
        self.assertEqual(recorder.companion_activity(0, physical_keys=True, detailed_inputs=True)["gestures"], replay)
        old_feed = recorder.companion_activity(0, physical_keys=True)
        self.assertEqual([g.kind for g in old_feed["gestures"]], ["tap", "click", "click"])
        # A daemon with the earlier key-only feed still has both buttons in its export.
        client = RecorderClient(8788)
        client.get = Mock(side_effect=[old_feed, {"enabled": True, "max_seq": 5}, recorder.export_payload()])
        self.assertEqual(client.read(0), (True, 5, replay))

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_actual_overlap_across_paints_and_independent_button_releases(self):
        from typefreq.companion_art import CatPose
        pose = CatPose()

        def event(t, kind, key):
            pose.react(Gesture(t, kind, key=key), t)

        # All these events can arrive before the first paint. Fading from A
        # must not turn a later S into a chord.
        event(0, "tap", "KEY_A")
        event(.01, "release", "KEY_A")
        event(.02, "tap", "KEY_S")
        self.assertEqual(pose.chord(.03), ())
        event(.04, "tap", "KEY_LEFTCTRL")
        event(.05, "tap", "KEY_LEFTSHIFT")
        triple = ("KEY_LEFTCTRL", "KEY_LEFTSHIFT", "KEY_S")
        self.assertEqual(pose.chord(.05), triple)
        event(.06, "release", "KEY_S")
        self.assertEqual(pose.chord(.065), triple[:2])
        event(.07, "release", "KEY_LEFTSHIFT")
        event(.08, "release", "KEY_LEFTCTRL")
        self.assertEqual(pose.held_inputs(), ())
        self.assertEqual(pose.chord(.09), triple)
        self.assertEqual(pose.chord(.5), ())

        event(1, "tap", "KEY_LEFTCTRL")
        event(2, "click", "BTN_RIGHT")
        self.assertEqual(pose.chord(3), ("KEY_LEFTCTRL", "BTN_RIGHT"))
        self.assertEqual(pose.mouse_buttons(3), ("BTN_RIGHT",))
        event(4, "click", "BTN_LEFT")
        self.assertEqual(set(pose.mouse_buttons(5)), {"BTN_LEFT", "BTN_RIGHT"})
        event(6, "mouse_up", "BTN_RIGHT")
        self.assertEqual(pose.mouse_buttons(6), ("BTN_LEFT",))
        self.assertEqual(pose.chord(6), ("KEY_LEFTCTRL", "BTN_LEFT"))
        pose.release_all(7)
        self.assertEqual(pose.mouse_buttons(8), ())
        event(9, "click", "BTN_LEFT")
        event(9.01, "mouse_up", "BTN_LEFT")
        event(9.02, "click", "BTN_RIGHT")
        self.assertEqual(pose.mouse_buttons(9.03), ("BTN_RIGHT",))
        self.assertEqual(pose.chord(9.03), ())
        pose.reset_inputs()
        self.assertEqual(pose.mouse_buttons(9.04), ())
        self.assertEqual(pose.chord(9.04), ())

    def test_physical_layout_and_handedness(self):
        self.assertEqual(len({cap.contact for cap in KEYCAPS.values()}), 104)
        for suffix in ("A", "Q", "S", "T", "G", "B", "5", "LEFTSHIFT", "LEFTCTRL"):
            self.assertEqual(KEYCAPS["KEY_" + suffix].hand, 0, suffix)
        for suffix in ("J", "Y", "H", "N", "6", "SPACE", "ENTER", "RIGHTSHIFT", "UP", "KP1"):
            self.assertEqual(KEYCAPS["KEY_" + suffix].hand, 1, suffix)
        self.assertLess(KEYCAPS["KEY_ENTER"].x, KEYCAPS["KEY_KPENTER"].x)
        self.assertGreater(KEYCAPS["KEY_SPACE"].width, 5 * KEYCAPS["KEY_Z"].width)

    def test_chords_same_hand_repeats_and_releases(self):
        try:
            from typefreq.companion_art import CatPose
        except ModuleNotFoundError as exc:
            if exc.name == "PyQt6":
                self.skipTest("desktop viewer needs PyQt6")
            raise
        pose = CatPose()

        def hit(kind, key, at):
            pose.react(Gesture(at, kind, key="KEY_" + key), at)

        def targets(at):
            return [p.cap.code if p else None for p in pose.keyboard_frame(at)[1]]

        hit("tap", "LEFTSHIFT", 1)
        hit("tap", "A", 2)
        hit("tap", "J", 2.1)
        self.assertEqual(targets(2.1), ["KEY_A", "KEY_J"])
        self.assertEqual(set(pose.keyboard_frame(2.1)[0]), {"KEY_A", "KEY_J", "KEY_LEFTSHIFT"})
        hit("release", "A", 2.2)
        self.assertEqual(targets(2.4), ["KEY_LEFTSHIFT", "KEY_J"])
        hit("hold", "J", 3)
        self.assertEqual(pose.strokes, 3)
        self.assertEqual(targets(10), ["KEY_LEFTSHIFT", "KEY_J"])
        hit("release", "J", 11)
        hit("tap", "J", 11.02)
        self.assertEqual(pose.strokes, 4)
        self.assertEqual(pose.contacts["KEY_J"].down, 11.02)
        hit("release", "J", 11.03)
        self.assertEqual(targets(11.05), ["KEY_LEFTSHIFT", "KEY_J"])
        self.assertEqual(targets(11.3), ["KEY_LEFTSHIFT", None])
        pose.react(Gesture(12, "reset"), 12)
        self.assertEqual(targets(12), [None, None])

    def test_empty_and_invalid_replay(self):
        self.assertEqual(replay_data({"entries": []}), [])
        with self.assertRaises(ValueError):
            replay_data({"words": []})

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_foreleg_bends_to_contact_without_folding_the_sprite(self):
        from PyQt6.QtCore import QPointF
        from typefreq.companion_leg import Foreleg

        for hand in (0, 1):
            for toe in ((4, 8), (-18, 12), (7, 31), (-75, 66), (90, 46)):
                sections = Foreleg.place(hand, (0, 0), toe).sections
                _, left, right = sections[-1]
                self.assertEqual((left+right)*.5, QPointF(*toe))
                for first, second in zip(sections, sections[1:]):
                    quad = [first[1], first[2], second[2], second[1]]
                    for i, corner in enumerate(quad):
                        u = quad[(i+1)%4] - corner
                        v = quad[(i+2)%4] - quad[(i+1)%4]
                        self.assertGreater(u.x()*v.y() - u.y()*v.x(), 0)

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_paw_retargets_from_its_current_position(self):
        from typefreq.companion_leg import PawReach
        paw = PawReach()
        rest, first, second = (72, 114), (18, 135), (96, 120)
        self.assertEqual(paw.follow("rest", rest, 0, 0), rest)
        self.assertEqual(paw.follow("A", first, 1, 1), rest)
        moving = paw.follow("A", first, 1, 1.025)
        self.assertLess(first[0], moving[0])
        self.assertLess(moving[0], rest[0])
        self.assertEqual(paw.follow("T", second, 1.025, 1.025), moving)
        self.assertEqual(paw.follow("T", second, 1.025, 1.15), second)

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_soft_neck_keeps_original_fur_under_the_head_feather(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap
        from PyQt6.QtWidgets import QApplication
        from typefreq.companion_layers import CatLayers

        app = QApplication.instance() or QApplication(["typefreq-test", "-platform", "offscreen"])
        self.assertIsNotNone(app)
        art = QPixmap(160, 160)
        art.fill(Qt.GlobalColor.transparent)
        p = QPainter(art)
        for y in range(5, 155):
            p.fillRect(12, y, 136, 1, QColor(245, 230-y//3, 130+y//2))
        p.end()
        layers = CatLayers.split(art, art, None)
        original = art.toImage()
        self.assertEqual(layers.torso.toImage().copy(0, 105, 160, 55),
                         original.copy(0, 105, 160, 55))
        for dy in (-3, 0, 3):
            frame = QImage(art.size(), QImage.Format.Format_ARGB32_Premultiplied)
            frame.fill(Qt.GlobalColor.transparent)
            p = QPainter(frame)
            p.drawPixmap(0, 0, layers.torso)
            p.drawPixmap(0, dy, layers.face)
            p.end()
            for x in range(45, 115, 2):
                for y in range(67, 91):
                    pixel = frame.pixelColor(x, y)
                    self.assertEqual(pixel.alpha(), 255)
                    if dy == 0:
                        for a, b in zip(pixel.getRgb(), original.pixelColor(x, y).getRgb()):
                            self.assertAlmostEqual(a, b, delta=1)

    def test_face_motion_eases_reverses_and_filters_short_input_noise(self):
        from typefreq.companion_motion import FaceMotion

        motion = FaceMotion(0)
        def sample(name, t):
            return motion.sample(name, t, auto_blink=False)

        sample("focused", 0)
        sample("focused", .05)
        halfway = sample("focused", .14)
        self.assertEqual(halfway.name, "focused")
        self.assertAlmostEqual(halfway.amount, .5)
        self.assertEqual(sample("curious", .14), halfway)
        self.assertEqual(sample("focused", .16).name, "focused")
        self.assertEqual(sample("focused", .3).amount, 1)
        # An interrupt starts from exactly what is currently displayed.
        unchanged = sample("surprised", .3)
        self.assertEqual((unchanged.name, unchanged.amount), ("focused", 1))
        outgoing = sample("surprised", .36)
        self.assertEqual(outgoing.name, "focused")
        self.assertTrue(0 < outgoing.amount < 1)
        incoming = sample("surprised", .46)
        self.assertEqual(incoming.name, "surprised")
        self.assertTrue(0 < incoming.amount < 1)
        self.assertEqual(sample("surprised", .68).amount, 1)

    def test_blink_closes_and_reopens_and_yawn_takes_longer(self):
        from typefreq.companion_motion import FaceMotion

        motion = FaceMotion(0)
        frames = [motion.sample("neutral", t) for t in (4.15, 4.19, 4.24, 4.28, 4.34, 4.5)]
        self.assertTrue(0 < frames[1].amount < 1)
        self.assertEqual((frames[2].name, frames[2].amount), ("blink", 1))
        self.assertTrue(0 < frames[4].amount < 1)
        self.assertEqual(frames[-1].name, "neutral")
        motion.sample("yawn", 5)
        motion.sample("yawn", 5.05)
        self.assertLess(motion.sample("yawn", 5.23).amount, .5)
        self.assertEqual(motion.sample("yawn", 5.6).amount, 1)
        self.assertEqual(motion.sample("yawn", 12).name, "yawn")

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_intermediate_faces_keep_opaque_fur_opaque(self):
        from PyQt6.QtCore import QPointF, QRectF, Qt
        from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap
        from PyQt6.QtWidgets import QApplication
        from typefreq.companion_layers import CatLayers

        app = QApplication.instance() or QApplication(["typefreq-test", "-platform", "offscreen"])
        self.assertIsNotNone(app)
        a, b = QPixmap(12, 12), QPixmap(12, 12)
        a.fill(QColor(100, 60, 20))
        b.fill(QColor(200, 120, 80))
        layers = CatLayers(a, a, a, QPointF(), {"focused": b}, face_bounds=a.rect())
        for mix in (.25, .5, .75):
            im = QImage(12, 12, QImage.Format.Format_ARGB32_Premultiplied)
            im.fill(Qt.GlobalColor.transparent)
            p = QPainter(im)
            layers.draw_face(p, QRectF(im.rect()), "focused", mix)
            p.end()
            expected = (100+100*mix, 60+60*mix, 20+60*mix, 255)
            for actual, value in zip(im.pixelColor(6, 6).getRgb(), expected):
                self.assertAlmostEqual(actual, value, delta=2)

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_face_outline_is_identical_with_different_expression_and_motion_silhouettes(self):
        from PyQt6.QtCore import QPointF, QRectF, Qt
        from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap
        from PyQt6.QtWidgets import QApplication
        from typefreq.companion_layers import CatLayers, MOTION_ROWS, MOTION_STEPS

        app = QApplication.instance() or QApplication(["typefreq-test", "-platform", "offscreen"])
        self.assertIsNotNone(app)
        face = QPixmap(40, 40)
        face.fill(Qt.GlobalColor.transparent)
        p = QPainter(face)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(200, 145, 60, 200))
        p.drawEllipse(QRectF(2.3, 1.7, 35.5, 36.0))
        p.end()
        wide = QPixmap(face.size())
        wide.fill(QColor("navy"))
        atlas = QPixmap((MOTION_STEPS-1)*12, len(MOTION_ROWS)*12)
        atlas.fill(QColor("maroon"))
        original = face.toImage()
        for motion in (None, atlas):
            layers = CatLayers(face, wide, face, QPointF(), {"yawn": wide}, motion, face.rect())
            for name in ("blink", "yawn"):
                for progress in (0.05, 0.5, 1.0):
                    im = QImage(face.size(), QImage.Format.Format_ARGB32_Premultiplied)
                    im.fill(Qt.GlobalColor.transparent)
                    p = QPainter(im)
                    layers.draw_face(p, QRectF(im.rect()), name, progress)
                    p.end()
                    self.assertEqual(im.convertToFormat(QImage.Format.Format_Alpha8),
                                     original.convertToFormat(QImage.Format.Format_Alpha8))
                    self.assertEqual(im.copy(0, 0, 40, 7), original.copy(0, 0, 40, 7))
                    self.assertNotEqual(im.pixelColor(20, 23), original.pixelColor(20, 23))

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_registered_endpoint_is_used_by_preview_and_last_transition_step(self):
        from PyQt6.QtCore import QPointF, QRectF, Qt
        from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap
        from PyQt6.QtWidgets import QApplication
        from typefreq.companion_layers import CatLayers, MOTION_ROWS, MOTION_STEPS

        app = QApplication.instance() or QApplication(["typefreq-test", "-platform", "offscreen"])
        self.assertIsNotNone(app)
        face, raw = QPixmap(40, 40), QPixmap(40, 40)
        face.fill(QColor("tan"))
        raw.fill(QColor("red"))
        for anchored in (False, True):
            cols = MOTION_STEPS if anchored else MOTION_STEPS-1
            atlas = QPixmap(cols*8, len(MOTION_ROWS)*8)
            atlas.fill(QColor("blue"))
            p = QPainter(atlas)
            p.fillRect((cols-1)*8, 5*8, 8, 8, QColor("green"))
            p.end()
            layers = CatLayers(face, raw, face, QPointF(), {"yawn": raw}, atlas, face.rect(), anchored)
            expected = QColor("green" if anchored else "red")
            for amount in (.99999, 1.0, 1.0):
                image = QImage(face.size(), QImage.Format.Format_ARGB32_Premultiplied)
                image.fill(Qt.GlobalColor.transparent)
                p = QPainter(image)
                layers.draw_face(p, QRectF(image.rect()), "yawn", amount)
                p.end()
                actual = image.pixelColor(20, 23)
                for observed, target in zip(actual.getRgb(), expected.getRgb()):
                    self.assertAlmostEqual(observed, target, delta=2)

    @unittest.skipUnless(all(find_spec(mod) for mod in ("cv2", "numpy", "PyQt6", "PIL")),
                         "requires the artwork build environment")
    def test_feature_registration_keeps_sockets_and_lip_fixed_but_allows_expression(self):
        import runpy
        register = runpy.run_path(str(Path(__file__).parent / "scripts/bake-face-motion.py"))["register_marks"]
        rest = [[68, 90, 112, 82, 116], [144, 162, 180, 84, 114],
                [128, 134], [108, 150, 146, 160]]
        yawn = [[60, 88, 100, 65, 75], [135, 160, 175, 64, 76],
                [140, 92], [100, 166, 108, 177]]
        left, right, nose, mouth = register(rest, yawn)
        for eye, neutral, source in zip((left, right), rest, yawn):
            self.assertEqual((eye[0], eye[2], eye[3]+eye[4]),
                             (neutral[0], neutral[2], neutral[3]+neutral[4]))
            self.assertEqual(eye[4]-eye[3], source[4]-source[3])
            self.assertAlmostEqual((eye[1]-eye[0])/(eye[2]-eye[0]),
                                   (source[1]-source[0])/(source[2]-source[0]))
        self.assertEqual(nose, rest[2])
        self.assertEqual((mouth[0]+mouth[1], mouth[2]), (258, 146))
        self.assertGreater(mouth[3], rest[3][3])
        self.assertLess(mouth[3], 200)

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_faces_follow_input_and_settle_into_idle(self):
        from typefreq.companion_art import CatPose

        pose = CatPose(started_at=100)
        self.assertEqual([pose.facial_expression(t) for t in (100, 103, 108.5, 115, 117)],
                         ["neutral", "wink", "side-eye", "yawn", "neutral"])
        pose.react(Gesture(120, "tap", key="KEY_A"), 120)
        pose.react(Gesture(120.1, "tap", key="KEY_S"), 120.1)
        self.assertEqual(pose.facial_expression(120.2), "focused")
        pose.react(Gesture(121, "tap", key="KEY_LEFTCTRL"), 121)
        pose.release_all(121.02)
        self.assertEqual(pose.facial_expression(121.1), "surprised")
        pose.reset_inputs()
        pose.react(Gesture(123, "click", key="BTN_RIGHT"), 123)
        self.assertEqual(pose.facial_expression(125), "side-eye")
        pose.react(Gesture(126, "mouse_up", key="BTN_RIGHT"), 126)
        pose.react(Gesture(127, "click", key="BTN_LEFT"), 127)
        self.assertEqual(pose.facial_expression(127.2), "curious")
        pose.react(Gesture(128, "mouse_up", key="BTN_LEFT"), 128)
        self.assertEqual(pose.facial_expression(142.5), "yawn")

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_expression_sheet_registers_each_face_and_falls_back_if_incomplete(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QBitmap, QColor, QImage, QPainter, QPixmap, QRegion
        from PyQt6.QtWidgets import QApplication
        from typefreq.companion_layers import EXPRESSIONS, _expression_faces

        app = QApplication.instance() or QApplication(["typefreq-test", "-platform", "offscreen"])
        self.assertIsNotNone(app)
        original = QPixmap(40, 40)
        original.fill(Qt.GlobalColor.transparent)
        p = QPainter(original)
        p.fillRect(10, 5, 16, 16, QColor("tan"))
        p.end()
        sheet = QImage(96, 64, QImage.Format.Format_ARGB32)
        sheet.fill(Qt.GlobalColor.transparent)
        with TemporaryDirectory() as tmp:
            base = Path(tmp) / "comic.png"
            path = base.with_suffix(".expressions.png")
            self.assertEqual(_expression_faces(base, original), {})
            p = QPainter(sheet)
            for i in range(5):
                p.fillRect((i % 3)*32+i, (i // 3)*32+3, 12, 13, QColor("gold"))
            p.end()
            sheet.save(str(path))
            self.assertEqual(_expression_faces(base, original), {})
            p = QPainter(sheet)
            p.fillRect(71, 41, 11, 12, QColor("brown"))
            p.end()
            sheet.save(str(path))
            faces = _expression_faces(base, original)
            self.assertEqual(tuple(faces), EXPRESSIONS)
            for face in faces.values():
                box = QRegion(QBitmap.fromImage(face.toImage().createAlphaMask())).boundingRect()
                self.assertEqual(box.getRect(), (10, 5, 16, 16))

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_style_menu_switches_without_reset_and_remembers_choice(self):
        from PyQt6.QtCore import QPoint, QSettings
        from PyQt6.QtGui import QContextMenuEvent
        from PyQt6.QtWidgets import QApplication, QMenu
        from typefreq.companion_window import CatWindow

        app = QApplication.instance() or QApplication(["typefreq-test", "-platform", "offscreen"])
        self.assertIsNotNone(app)
        styles = {"Portrait": object(), "Comic": object()}
        event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint())

        def choose_comic(menu, _point):
            submenu = next(a.menu() for a in menu.actions() if a.text() == "Cat style")
            portrait, comic = submenu.actions()
            self.assertTrue(portrait.isChecked())
            self.assertEqual(comic.text(), "Comic")
            return comic

        with TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "cat.ini"), QSettings.Format.IniFormat)
            with patch("typefreq.companion_window.QSettings", return_value=settings):
                window = CatWindow(None, 1, styles=styles)
                pose = window.pose
                with patch.object(QMenu, "exec", choose_comic):
                    window.contextMenuEvent(event)
                self.assertIs(window.pose, pose)
                self.assertIs(window.skin, styles["Comic"])
                self.assertEqual(settings.value("style"), "Comic")
                self.assertIs(CatWindow([], 1, styles=styles).skin, styles["Comic"])
                self.assertIs(CatWindow(None, 1, styles={"Portrait": styles["Portrait"]}).skin, styles["Portrait"])

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_personal_skin_renders_complete_chord_and_rejects_an_empty_tile(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QColor, QImage, QPainter
        from PyQt6.QtWidgets import QApplication
        from typefreq.companion_art import CatPose, HEIGHT, WIDTH, draw_cat
        from typefreq.companion_skin import CatSkin

        app = QApplication.instance() or QApplication(["typefreq-test", "-platform", "offscreen"])
        self.assertIsNotNone(app)
        sheet = QImage(64, 64, QImage.Format.Format_ARGB32)
        sheet.fill(Qt.GlobalColor.transparent)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "skin.png"
            brush = QPainter(sheet)
            for x, y in ((4, 3), (37, 3), (10, 35)):
                brush.fillRect(x, y, 15, 26, QColor("tan"))
            brush.end()
            sheet.save(str(path))
            with self.assertRaisesRegex(ValueError, "each quadrant"):
                CatSkin.load(path)
            brush = QPainter(sheet)
            brush.fillRect(36, 36, 19, 22, QColor("tan"))
            brush.end()
            sheet.save(str(path))
            skin = CatSkin.load(path)
        self.assertEqual(skin.portrait.size(), skin.blink.size())
        pose = CatPose()
        for key in ("KEY_LEFTCTRL", "KEY_J"):
            pose.react(Gesture(1, "tap", key=key), 1)
        frame = QImage(WIDTH, HEIGHT, QImage.Format.Format_ARGB32)
        frame.fill(Qt.GlobalColor.transparent)
        painter = QPainter(frame)
        draw_cat(painter, pose, 1.1, skin)
        painter.end()
        badge_width = sum(frame.pixelColor(x, HEIGHT-10).alpha() > 128 for x in range(WIDTH))
        self.assertGreater(badge_width, 40)

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_bundled_comic_loads_its_preset_and_honors_saved_edits(self):
        from PyQt6.QtCore import QSettings
        from PyQt6.QtWidgets import QApplication
        from typefreq.companion_skin import BUNDLED_COMIC, COMIC_PRESET, CatSkin
        from typefreq.companion_window import CatWindow

        app = QApplication.instance() or QApplication(["typefreq-test", "-platform", "offscreen"])
        self.assertIsNotNone(app)
        skin = CatSkin.load(BUNDLED_COMIC)
        self.assertTrue(skin.layers.motion_has_targets)
        self.assertEqual(len(skin.layers.expressions), 6)
        with TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "cat.ini"), QSettings.Format.IniFormat)
            with patch("typefreq.companion_window.QSettings", return_value=settings):
                window = CatWindow([], 1, styles={"Comic": skin})
                self.assertEqual(window.style_name, COMIC_PRESET["style"])
                self.assertEqual(window.show_word_screen, COMIC_PRESET["show_word_screen"])
                self.assertEqual(window.percentages, (COMIC_PRESET["head_percent"], COMIC_PRESET["body_percent"]))
                self.assertEqual(window.head_aspect_percent, COMIC_PRESET["head_aspect_percent"])
                self.assertEqual(window.head_spacing_px, COMIC_PRESET["head_spacing_px"])
                settings.setValue(window.proportions_group + "/head", 91)
                window.load_style("Comic", skin)
                self.assertEqual(window.percentages[0], 91)

    @unittest.skipUnless(find_spec("PyQt6"), "desktop viewer needs PyQt6")
    def test_proportions_adjust_separately_and_persist_only_on_save(self):
        from PyQt6.QtCore import QSettings, Qt
        from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap
        from PyQt6.QtWidgets import QApplication, QDialog
        from typefreq.companion_editor import ProportionsEditor
        from typefreq.companion_skin import CatSkin
        from typefreq.companion_window import CatWindow

        app = QApplication.instance() or QApplication(["typefreq-test", "-platform", "offscreen"])
        self.assertIsNotNone(app)
        sprite = QPixmap(60, 100)
        sprite.fill(Qt.GlobalColor.transparent)
        painter = QPainter(sprite)
        painter.fillRect(10, 5, 40, 18, QColor("red"))
        # Wide cyan shoulders straddle the chin horizontally. A row-based
        # deformation would scale them along with the narrower red face.
        painter.fillRect(0, 40, 60, 16, QColor("cyan"))
        painter.fillRect(10, 72, 40, 18, QColor("blue"))
        painter.end()
        empty = QPixmap(sprite.size())
        empty.fill(Qt.GlobalColor.transparent)

        def render(scaled):
            image = QImage(200, 180, QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            painter.translate(0, 38)
            scaled.draw_body(painter, 0, 0, 0, 0, False)
            painter.end()
            return image

        with TemporaryDirectory() as tmp:
            skin = CatSkin(sprite, sprite, empty, empty, Path(tmp) / "comic.png")
            other = CatSkin(sprite, sprite, sprite, sprite, Path(tmp) / "skin.png")
            settings = QSettings(str(Path(tmp) / "cat.ini"), QSettings.Format.IniFormat)
            with patch("typefreq.companion_window.QSettings", return_value=settings):
                window = CatWindow(None, 1, skin)
                original_pose = window.pose

                def save(editor):
                    editor.head.setValue(135)
                    editor.body.setValue(85)
                    editor.spacing.setValue(7)
                    return QDialog.DialogCode.Accepted

                with patch.object(ProportionsEditor, "exec", save):
                    window.edit_proportions()
                im = render(window.skin)
                for y, expected in ((49, 40*1.35*1.23), (141, 40*.85*1.23)):
                    width = sum(im.pixelColor(x, y).alpha() > 128 for x in range(im.width()))
                    self.assertAlmostEqual(width, expected, delta=1)
                # Both directions translate the fully opaque face by exactly
                # the requested distance, including when its scale is non-unit.
                lowered = render(skin.with_proportions(135, 85, -5))
                self.assertEqual(im.copy(60, 37, 80, 23), lowered.copy(60, 49, 80, 23))
                self.assertEqual(im.copy(0, 135, 200, 35), lowered.copy(0, 135, 200, 35))
                smaller = render(skin.with_proportions(70, 85))
                self.assertNotEqual(im.copy(60, 20, 80, 60), smaller.copy(60, 20, 80, 60))
                self.assertEqual(im.copy(0, 126, 200, 44), smaller.copy(0, 126, 200, 44))
                self.assertEqual(im.pixelColor(72, 107), QColor("cyan"))
                self.assertEqual(im.copy(68, 106, 9, 8), smaller.copy(68, 106, 9, 8))
                self.assertIs(window.pose, original_pose)
                self.assertEqual(window.skin.portrait.size(), window.skin.blink.size())
                self.assertIs(window.skin.foreleg, skin.foreleg)
                self.assertIs(window.skin.tail, skin.tail)
                reopened = CatWindow([], 1, skin)
                self.assertEqual(reopened.percentages, (135, 85))
                self.assertEqual(reopened.head_spacing_px, 7)
                self.assertIs(CatWindow([], 1, other).skin, other)

                def widen(editor):
                    self.assertEqual(editor.aspect.value(), 100)
                    editor.aspect.setValue(121)
                    return QDialog.DialogCode.Accepted

                with patch.object(ProportionsEditor, "exec", widen):
                    window.edit_proportions()
                wider = render(window.skin)

                def face_size(image):
                    # Count the red marker at half coverage, including antialiased edges.
                    def is_red(x, y):
                        color = image.pixelColor(x, y)
                        return (color.alpha() >= 128 and color.red() == 255
                                and color.green() == color.blue() == 0)
                    points = [(x, y) for y in range(image.height()) for x in range(image.width())
                              if is_red(x, y)]
                    xs, ys = zip(*points)
                    return max(xs)-min(xs)+1, max(ys)-min(ys)+1

                old_width, old_height = face_size(im)
                width, height = face_size(wider)
                self.assertGreater(width, old_width)
                self.assertLess(height, old_height)
                self.assertAlmostEqual(width, 40*1.35*1.23*1.1, delta=1)
                self.assertAlmostEqual(height, 18*1.35*1.23/1.1, delta=1)
                self.assertEqual(im.copy(0, 126, 200, 44), wider.copy(0, 126, 200, 44))
                self.assertEqual(CatWindow([], 1, skin).head_aspect_percent, 121)
                self.assertEqual(CatWindow([], 1, other).head_aspect_percent, 100)

                def cancel(editor):
                    self.assertEqual(editor.aspect.value(), 121)
                    editor.reset()
                    self.assertEqual(editor.percentages, (100, 100))
                    self.assertEqual(editor.spacing.value(), 0)
                    self.assertEqual(editor.aspect.value(), 100)
                    self.assertIs(editor.preview.skin, skin)
                    return QDialog.DialogCode.Rejected

                with patch.object(ProportionsEditor, "exec", cancel):
                    window.edit_proportions()
                self.assertEqual(window.percentages, (135, 85))
                self.assertEqual(window.head_spacing_px, 7)
                self.assertEqual(window.head_aspect_percent, 121)
                self.assertEqual(CatWindow([], 1, skin).percentages, (135, 85))

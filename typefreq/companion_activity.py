"""Translate the existing recorder format into desktop cat gestures."""
from __future__ import annotations

import math
from typing import NamedTuple

from .companion_keyboard import KEYCAPS
from .keymap import ALT_KEYS, CTRL_KEYS, META_KEYS, SHIFT_KEYS

MODIFIERS = CTRL_KEYS | ALT_KEYS | SHIFT_KEYS | META_KEYS
MOUSE_LABELS = {"BTN_LEFT": "Left click", "BTN_RIGHT": "Right click"}


class Gesture(NamedTuple):
    ts: float
    kind: str
    x: int = 0
    y: int = 0
    delta: int = 0
    key: str = ""  # physical evdev key or mouse button


class WordUpdate(NamedTuple):
    ts: float
    kind: str
    text: str


_WORD_EDITS = {"char_buffered", "backspace", "backspace_repeated"}
_WORD_SEPARATORS = {
    "KEY_SPACE", "KEY_ENTER", "KEY_KPENTER", "KEY_DOT", "KEY_COMMA", "KEY_SEMICOLON",
    "KEY_SLASH", "KEY_LEFTBRACE", "KEY_RIGHTBRACE", "KEY_BACKSLASH", "KEY_GRAVE", "KEY_EQUAL",
}
_WORD_CLEARS = {
    "boundary", "idle_reset", "ime_drop", "completion_clear", "cancel_shortcut",
    "shortcut_backspace", "word_nav", "shortcut_flush", "unknown_key_flush",
    "pause_hotkey", "paused_drop", "backspace_repeat_ambiguous",
}


def gestures(entries, *, physical_keys=True, detailed_inputs=True, include_words=False,
             word_ends=False) -> list[Gesture | WordUpdate]:
    result = []
    first_key = True
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        ts = entry.get("ts")
        data = entry.get("data")
        if not isinstance(ts, (float, int)) or not math.isfinite(ts) or not isinstance(data, dict):
            continue
        source, action = entry.get("source"), entry.get("action")
        reset = ((source == "keyboard" and data.get("paused"))
                 or (source == "tracker" and action == "secure_context_drop")
                 or (source == "system" and action == "input_recording_enabled"))
        if reset:
            first_key = True
            if physical_keys and (not result or result[-1].kind != "reset"):
                result.append(Gesture(ts, "reset"))
        elif include_words and source == "tracker":
            if action in _WORD_EDITS:
                value = data.get("buffer")
                if isinstance(value, str):
                    word = value[-64:]
                    if not all(ch.isascii() and (ch.isalnum() or ch in "'-") for ch in word):
                        word = ""
                    result.append(WordUpdate(ts, "word", word))
            elif (word_ends and action == "boundary" and isinstance(data.get("key"), str)
                  and data["key"] in _WORD_SEPARATORS):
                result.append(Gesture(ts, "word_end"))
            elif action in _WORD_CLEARS or (word_ends and action in ("word_suppressed", "word_skipped_after_nav")):
                result.append(WordUpdate(ts, "word", ""))
        elif source == "keyboard":
            if physical_keys:
                key = data.get("key")
                if key == "KEY_MENU":
                    key = "KEY_COMPOSE"
                kind = {"key_down": "tap", "key_up": "release", "key_hold": "hold"}.get(action)
                if kind and isinstance(key, str) and key in KEYCAPS:
                    # An export or live poll may begin midway through a shortcut.
                    # The tracker snapshots modifiers immediately before this edge.
                    mods = data.get("mods")
                    if detailed_inputs and first_key and isinstance(mods, list):
                        for mod in mods:
                            if isinstance(mod, str) and mod in MODIFIERS and mod != key:
                                result.append(Gesture(ts, "hold", key=mod))
                    first_key = False
                    result.append(Gesture(ts, kind, key=key))
            elif action == "key_down":
                result.append(Gesture(ts, "tap"))
        elif source == "mouse":
            x, y = data.get("x", 0), data.get("y", 0)
            if not isinstance(x, int) or not isinstance(y, int):
                continue
            if action == "mouse_click":
                button = data.get("button")
                if button == "BTN_MOUSE":  # Linux alias for BTN_LEFT
                    button = "BTN_LEFT"
                pressed = data.get("pressed")
                if physical_keys and detailed_inputs and isinstance(button, str) and button in MOUSE_LABELS:
                    if isinstance(pressed, bool):
                        result.append(Gesture(ts, "click" if pressed else "mouse_up", x, y, key=button))
                elif pressed is True:
                    result.append(Gesture(ts, "click", x, y))
            elif action == "mouse_scroll" and isinstance(data.get("delta"), int) and data["delta"]:
                axis = "scroll_x" if data.get("axis") == "horizontal" else "scroll_y"
                result.append(Gesture(ts, axis, x, y, 1 if data["delta"] > 0 else -1))
    return result

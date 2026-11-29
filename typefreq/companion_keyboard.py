"""Physical US QWERTY keycaps shared by the recorder projection and the cat."""
from __future__ import annotations

from dataclasses import dataclass

from .keymap import BASE


@dataclass(frozen=True)
class Keycap:
    code: str
    legend: str
    label: str
    hand: int  # 0 = screen-left, 1 = screen-right
    x: float
    y: float
    width: float
    height: float

    @property
    def contact(self):
        # A toe lands on the back edge, leaving the face of the key visible.
        return self.x + self.width / 2, self.y + 1.5


# Widths use conventional keyboard units. Keypad + and Enter span two rows.
_WIDTHS = {
    "TAB": 1.5, "BACKSLASH": 1.5, "BACKSPACE": 2, "CAPSLOCK": 1.75,
    "ENTER": 2.25, "LEFTSHIFT": 2.25, "RIGHTSHIFT": 2.75, "SPACE": 6.25,
    "LEFTCTRL": 1.25, "RIGHTCTRL": 1.25, "LEFTALT": 1.25, "RIGHTALT": 1.25,
    "LEFTMETA": 1.25, "RIGHTMETA": 1.25, "COMPOSE": 1.25, "KP0": 2,
}
_LABELS = {
    "ESC": ("Esc", "Esc"), "GRAVE": ("`", "`"), "EQUAL": ("=", "="),
    "BACKSPACE": ("←", "Backspace"), "TAB": ("⇥", "Tab"), "LEFTBRACE": ("[", "["),
    "RIGHTBRACE": ("]", "]"), "BACKSLASH": ("\\", "\\"), "CAPSLOCK": ("⇪", "Caps Lock"),
    "SEMICOLON": (";", ";"), "ENTER": ("↵", "Enter"), "LEFTSHIFT": ("⇧", "L Shift"),
    "RIGHTSHIFT": ("⇧", "R Shift"), "COMMA": (",", ","), "DOT": (".", "."), "SLASH": ("/", "/"),
    "LEFTCTRL": ("Ctl", "L Ctrl"), "RIGHTCTRL": ("Ctl", "R Ctrl"),
    "LEFTALT": ("Alt", "L Alt"), "RIGHTALT": ("Alt", "R Alt"),
    "LEFTMETA": ("◆", "L Super"), "RIGHTMETA": ("◆", "R Super"),
    "SPACE": ("", "Space"), "COMPOSE": ("≡", "Menu"),
    "SYSRQ": ("Prt", "PrtSc"), "SCROLLLOCK": ("Scr", "Scroll Lock"), "PAUSE": ("Ⅱ", "Pause"),
    "INSERT": ("Ins", "Insert"), "DELETE": ("Del", "Delete"), "HOME": ("↖", "Home"),
    "END": ("↘", "End"), "PAGEUP": ("⇞", "Page Up"), "PAGEDOWN": ("⇟", "Page Down"),
    "LEFT": ("←", "←"), "RIGHT": ("→", "→"), "UP": ("↑", "↑"), "DOWN": ("↓", "↓"),
    "NUMLOCK": ("Num", "Num Lock"), "KPSLASH": ("/", "Num /"),
    "KPASTERISK": ("*", "Num *"), "KPMINUS": ("−", "Num −"), "KPPLUS": ("+", "Num +"),
    "KPDOT": (".", "Num ."), "KPENTER": ("↵", "Num Enter"),
}


def _layout():
    caps = {}

    def row(level, start, left, right):
        col = start
        pitch = 8.2 + .22 * level
        for hand, names in enumerate((left, right)):
            for name in names.split():
                code = "KEY_" + name
                units = _WIDTHS.get(name, 1)
                text = BASE.get(code, name).upper()
                legend, label = _LABELS.get(name, (text, text))
                if name.startswith("KP") and name[2:].isdigit():
                    legend, label = name[2:], "Num " + name[2:]
                caps[code] = Keycap(
                    code, legend, label, hand, 19 - 1.85 * level + col * pitch,
                    111 + level * 8.1, units * pitch - 1.15,
                    14.5 if name in ("KPPLUS", "KPENTER") else 6.4,
                )
                col += units

    row(0, 0, "ESC", "")
    row(0, 2, "F1 F2 F3 F4", "")
    row(0, 6.5, "F5", "F6 F7 F8")
    row(0, 11, "", "F9 F10 F11 F12")
    row(1, 0, "GRAVE 1 2 3 4 5", "6 7 8 9 0 MINUS EQUAL BACKSPACE")
    row(2, 0, "TAB Q W E R T", "Y U I O P LEFTBRACE RIGHTBRACE BACKSLASH")
    row(3, 0, "CAPSLOCK A S D F G", "H J K L SEMICOLON APOSTROPHE ENTER")
    row(4, 0, "LEFTSHIFT Z X C V B", "N M COMMA DOT SLASH RIGHTSHIFT")
    row(5, 0, "LEFTCTRL LEFTMETA LEFTALT", "SPACE RIGHTALT RIGHTMETA COMPOSE RIGHTCTRL")
    row(0, 15.4, "", "SYSRQ SCROLLLOCK PAUSE")
    row(1, 15.4, "", "INSERT HOME PAGEUP")
    row(2, 15.4, "", "DELETE END PAGEDOWN")
    row(4, 16.4, "", "UP")
    row(5, 15.4, "", "LEFT DOWN RIGHT")
    row(1, 18.8, "", "NUMLOCK KPSLASH KPASTERISK KPMINUS")
    row(2, 18.8, "", "KP7 KP8 KP9 KPPLUS")
    row(3, 18.8, "", "KP4 KP5 KP6")
    row(4, 18.8, "", "KP1 KP2 KP3 KPENTER")
    row(5, 18.8, "", "KP0 KPDOT")
    return caps


KEYCAPS = _layout()

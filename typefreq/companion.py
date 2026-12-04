"""A desktop cat that follows live input or replays an input recorder export."""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import threading
import time
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from . import DISPLAY_NAME
from .companion_activity import Gesture, WordUpdate, gestures


class RecorderClient:
    def __init__(self, port):
        self.port = port
        self.legacy = False

    def get(self, path):
        # A direct loopback connection also works on desktops with an HTTP proxy.
        conn = HTTPConnection("127.0.0.1", self.port, timeout=13)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            if response.status == 404:
                raise FileNotFoundError(path)
            if response.status != 200:
                raise OSError(f"The typing service returned HTTP {response.status}")
            return json.load(response)
        finally:
            conn.close()

    def read(self, after):
        if not self.legacy:
            query = "?buttons=1&words=2" + ("" if after is None else f"&after={after}")
            try:
                data = self.get("/api/companion/key-activity" + query)
                if data.get("button_events") and data.get("word_events") and data.get("word_end_events"):
                    batch = [WordUpdate(*g) if g[1] == "word" else Gesture(*g) for g in data["gestures"]]
                    if after is not None and after > data["max_seq"]:
                        batch.insert(0, Gesture(time.time(), "reset"))
                    return data["enabled"], data["max_seq"], batch
            except FileNotFoundError:
                pass
            self.legacy = True

        # Older daemons only have a cursor and a full debug export. Fetch the
        # export only on change, project it immediately and discard raw entries.
        state = self.get("/api/debug/input-recorder")
        cursor = state["max_seq"]
        if after is None or after == cursor or not state["enabled"]:
            return state["enabled"], cursor, []
        if after > cursor:
            self.legacy = False  # re-detect capabilities after a daemon restart
            return state["enabled"], cursor, [Gesture(time.time(), "reset")]
        snap = self.get("/api/debug/input-recorder/export")
        entries = snap["entries"]
        batch = gestures((e for e in entries if e["seq"] > after), include_words=True, word_ends=True) if snap["enabled"] else []
        if entries and entries[0]["seq"] > after + 1:
            batch.insert(0, Gesture(entries[0]["ts"], "reset"))
        return snap["enabled"], snap["max_seq"], batch


def follow(client, deliver, stop):
    after = None
    last_activity = 0.0
    while not stop.is_set():
        try:
            enabled, after, batch = client.read(after)
            status = "Following live input" if enabled else "Input recorder is off"
            deliver(status, batch)
            if batch:
                last_activity = time.monotonic()
            if client.legacy:
                delay = .12 if time.monotonic() - last_activity < 3 else .35
            else:
                delay = .045  # batch high-rate scroll bursts between long polls
        except (OSError, HTTPException, ValueError, KeyError, TypeError):
            deliver("Waiting for the typing service", [])
            after, client.legacy, delay = None, False, 2.0
        stop.wait(delay)


def replay_data(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
        raise ValueError("expected an input recorder export with an entries list")
    events = gestures(payload["entries"], include_words=True, word_ends=True)
    first = next((i for i, g in enumerate(events) if g.kind not in ("reset", "release", "mouse_up", "word_end")
                  and not (isinstance(g, WordUpdate) and not g.text)), len(events))
    return events[first:]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--replay", type=Path, metavar="FILE", help="play a saved recorder export")
    modes.add_argument("--recent", action="store_true", help="play the recorder's current buffer once")
    parser.add_argument("--skin", type=Path, metavar="PNG", help="use a personal 2×2 cat sprite sheet")
    parser.add_argument("--speed", type=float, default=1, help="replay speed multiplier (default 1)")
    parser.add_argument("--port", type=int, default=os.getenv("TYPEFREQ_PORT", os.getenv("KEYFREQ_PORT", "8788")))
    args = parser.parse_args(argv)
    if not math.isfinite(args.speed) or args.speed <= 0:
        parser.error("--speed must be a positive, finite number")
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    client = RecorderClient(args.port)
    recording = None
    try:
        if args.replay:
            with args.replay.open(encoding="utf-8") as f:
                recording = replay_data(json.load(f))
        elif args.recent:
            recording = replay_data(client.get("/api/debug/input-recorder/export"))
    except (OSError, HTTPException, ValueError) as exc:
        parser.exit(1, f"Cannot open recording: {exc}\n")

    # XWayland permits placement and dragging of an always-on-top tool window.
    if os.environ.get("WAYLAND_DISPLAY") and os.environ.get("DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    try:
        from PyQt6.QtWidgets import QApplication
        from .companion_skin import BUNDLED_COMIC, CatSkin
        from .companion_window import CatWindow
    except ImportError as exc:
        parser.exit(1, f"The desktop cat needs PyQt6 (Ubuntu: python3-pyqt6). {exc}\n")
    app = QApplication([sys.argv[0]])
    app.setApplicationName(DISPLAY_NAME)
    app.setDesktopFileName("typefreq-cat")
    data_home = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share")
    skin_dir = data_home / "typefreq-cat"
    comic = skin_dir / "comic.png"
    paths = {"Portrait": skin_dir / "skin.png", "Comic": comic if comic.is_file() else BUNDLED_COMIC}
    if args.skin:
        paths = {"Custom": args.skin.expanduser()}
    styles = {}
    for name, path in paths.items():
        if not args.skin and not path.is_file():
            continue
        try:
            styles[name] = CatSkin.load(path)
        except ValueError as exc:
            if args.skin:
                parser.exit(1, f"Cannot load cat artwork: {exc}\n")
            print(f"Skipping {name} artwork: {exc}", file=sys.stderr)
    window = CatWindow(recording, args.speed, styles=styles)
    window.show()
    stop = threading.Event()
    if recording is None:
        threading.Thread(target=follow, args=(client, window.received.emit, stop), daemon=True).start()
    app.aboutToQuit.connect(stop.set)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

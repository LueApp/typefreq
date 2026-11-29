"""Bounded debug log for input events.

The recorder is intentionally in-memory and disabled by default. It is for
short-lived diagnostics, not analytics storage.
"""
from __future__ import annotations

import time
from collections import deque
from threading import Condition
from typing import Any

from .companion_activity import Gesture, gestures


class InputRecorder:
    """Thread-safe bounded event recorder for keyboard/mouse debugging."""

    def __init__(self, limit: int = 2000) -> None:
        self.limit = max(1, int(limit))
        self._enabled = False
        self._entries: deque[dict[str, Any]] = deque(maxlen=self.limit)
        self._seq = 0
        self._lock = Condition()

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def set_enabled(self, value: bool) -> None:
        with self._lock:
            self._enabled = bool(value)
            self._lock.notify_all()

    def record(self, source: str, action: str, data: dict[str, Any] | None = None) -> None:
        with self._lock:
            if not self._enabled:
                return
            self._seq += 1
            self._entries.append(
                {
                    "seq": self._seq,
                    "ts": round(time.time(), 3),
                    "source": str(source),
                    "action": str(action),
                    "data": _json_safe(data or {}),
                }
            )
            self._lock.notify_all()

    def companion_activity(self, after: int | None, timeout: float = 10.0, *,
                           physical_keys=False, detailed_inputs=False, include_words=False,
                           word_ends=False) -> dict:
        """Tail the existing ring. A new viewer starts at the current cursor."""
        with self._lock:
            if after == self._seq:
                enabled = self._enabled
                self._lock.wait_for(
                    lambda: self._seq != after or self._enabled != enabled, timeout
                )
            cursor, enabled = self._seq, self._enabled
            recent = []
            if enabled and after is not None and after < cursor:
                for entry in reversed(self._entries):
                    if entry["seq"] <= after:
                        break
                    recent.append(entry)
        include_words = include_words and physical_keys and detailed_inputs
        batch = gestures(reversed(recent), physical_keys=physical_keys, detailed_inputs=detailed_inputs,
                         include_words=include_words, word_ends=word_ends)
        if physical_keys:
            if recent and recent[-1]["seq"] > after + 1:
                batch.insert(0, Gesture(recent[-1]["ts"], "reset"))
        else:
            batch = [g[:5] for g in batch]  # original anonymous wire format
        payload = {"enabled": enabled, "max_seq": cursor, "gestures": batch}
        if detailed_inputs:
            payload["button_events"] = True
        if include_words:
            payload["word_events"] = True
            if word_ends:
                payload["word_end_events"] = True
        return payload

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            entries = list(self._entries)
            return {
                "enabled": self._enabled,
                "count": len(entries),
                "limit": self.limit,
                "max_seq": self._seq,
                "entries": entries,
            }

    def export_payload(self) -> dict[str, Any]:
        snap = self.snapshot()
        return {
            "generated_at": round(time.time(), 3),
            **snap,
        }


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    return str(value)

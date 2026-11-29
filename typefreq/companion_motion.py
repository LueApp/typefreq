"""Elapsed-time playback of registered facial in-betweens."""
from dataclasses import dataclass


@dataclass(frozen=True)
class FaceFrame:
    name: str
    amount: float


class FaceMotion:
    def __init__(self, now):
        self.last = self.requested_at = now
        self.requested = self.goal = self.branch = "neutral"
        self.phase = 0.0
        self.next_blink = now + 4.1
        self.blink_until = float("-inf")
        self.blinks = 0

    @property
    def moving(self):
        return (self.goal == "blink" or self.requested != self.goal or self.branch != self.goal or
                (self.branch != "neutral" and self.phase < 1))

    def sample(self, wanted, now, *, auto_blink=True):
        dt = max(0.0, now - self.last)
        self.last = now
        # Ease out the current drawing to the shared resting pose. Retargets
        # keep the phase reached on screen, including a mid-stroke reversal.
        if self.branch != self.goal:
            release = {"blink": .12, "yawn": .35}.get(self.branch, .21 if self.goal == "neutral" else .13)
            remaining = self.phase * release
            if dt >= remaining:
                dt -= remaining
                self.branch, self.phase = self.goal, 0.0
            else:
                self.phase -= dt / release
                dt = 0.0
        if self.branch == self.goal and self.branch != "neutral":
            attack = {"blink": .075, "surprised": .14, "wink": .23, "yawn": .46}.get(self.branch, .18)
            self.phase = min(1.0, self.phase + dt / attack)

        if auto_blink and wanted == "neutral":
            if (now >= self.next_blink and self.branch == self.goal == self.requested == "neutral"
                    and now - self.requested_at >= .35):
                self.blink_until = now + .115
                self.next_blink = now + (4.6, 5.4, 4.1)[self.blinks % 3]
                self.blinks += 1
            if now < self.blink_until:
                wanted = "blink"
        else:
            self.blink_until = float("-inf")
        if wanted != self.requested:
            self.requested, self.requested_at = wanted, now
        # Filter fleeting input changes. Shortcuts and the timed blink have
        # their own hold windows and can start immediately.
        settle = .09 if wanted == "neutral" else .045
        if wanted in ("blink", "surprised") or now-self.requested_at >= settle or self.goal == "blink":
            self.goal = wanted

        eased = self.phase*self.phase * (3 - 2*self.phase)
        return FaceFrame(self.branch, eased)

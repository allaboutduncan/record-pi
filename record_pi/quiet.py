"""When the turntable goes quiet and when the sound comes back, told to Foreground's now-playing widget.

Between two songs on a side the needle runs through a quiet groove for a few seconds; a fade-out makes the
quiet longer. The listen loop cannot hear that: it judges a whole 12-second sample at once. This watches the
stream as it arrives, 50 ms at a time, so Foreground can move on to the next song on the side the moment
the sound comes back (it decides; this only reports what it hears):

  quiet  {"for": seconds}    the sound has stayed under the silence threshold for QUIET_AFTER seconds
  sound  {"after": seconds}  the sound is back, after that long under the threshold; no "after" the first
                             time sound is heard, since there is nothing to measure from

A dip shorter than QUIET_AFTER is not reported, and sound must last SOUND_AFTER to count, so a click in
the quiet groove is not taken for the next song. Posts go out on a thread of their own, in order, so a
slow Foreground never holds up the audio.
"""
import array
import logging
import math
import sys
import threading
import time
from collections import deque

from .capture import CHANNELS, RATE

log = logging.getLogger("record_pi.quiet")

QUIET_AFTER = 1.0       # seconds under the threshold before the quiet is reported
SOUND_AFTER = 0.2       # seconds over it before the sound counts as back
BYTES_PER_SECOND = RATE * CHANNELS * 2
FULL_SCALE = 32768.0
KEEP_POSTS = 20         # posts waiting while Foreground cannot be reached; older ones are dropped


def level(pcm: bytes) -> float:
    """RMS level of 16-bit PCM over all channels, in dBFS; -120 for digital silence."""
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) - len(pcm) % 2])
    if sys.byteorder == "big":
        samples.byteswap()
    if not samples:
        return -120.0
    square = sum(value * value for value in samples) / len(samples)
    return max(-120.0, 10 * math.log10(square / (FULL_SCALE * FULL_SCALE))) if square > 0 else -120.0


class QuietWatch:
    def __init__(self, reporter, silence_dbfs: float, start_sender: bool = True):
        self.reporter = reporter
        self.silence_dbfs = silence_dbfs
        self._elapsed = 0.0          # seconds of audio heard, the clock everything here is measured in
        self._hearing = None         # True sound, False quiet, None not known yet
        self._below_since = None     # when the level last went under the threshold, while it stays there
        self._above_since = None     # when it last went over, while it stays there
        self._quiet_since = None     # when the reported quiet began
        self._outbox = deque(maxlen=KEEP_POSTS)
        self._condition = threading.Condition()
        if start_sender:
            threading.Thread(target=self._send_forever, name="record-pi-quiet", daemon=True).start()

    def feed(self, chunk: bytes) -> None:
        """Take a chunk of the stream. Called on the stream's thread; never blocks on the network."""
        if not chunk:
            return
        start = self._elapsed
        self._elapsed += len(chunk) / BYTES_PER_SECOND
        if level(chunk) < self.silence_dbfs:
            self._above_since = None
            if self._below_since is None:
                self._below_since = start
            if self._hearing is not False and self._elapsed - self._below_since >= QUIET_AFTER - 1e-9:
                self._hearing, self._quiet_since = False, self._below_since
                self._queue("quiet", {"for": round(self._elapsed - self._below_since, 1)})
        else:
            self._below_since = None
            if self._above_since is None:
                self._above_since = start
            if self._hearing is not True and self._elapsed - self._above_since >= SOUND_AFTER - 1e-9:
                data = {} if self._quiet_since is None else {"after": round(self._above_since - self._quiet_since, 1)}
                self._hearing, self._quiet_since = True, None
                self._queue("sound", data)

    def _queue(self, event: str, data: dict) -> None:
        with self._condition:
            self._outbox.append((event, data))
            self._condition.notify()

    def take(self, timeout: float | None = None):
        """The oldest post waiting, as (event, data), or None. The sender thread's half; tests call it directly."""
        with self._condition:
            if not self._outbox and timeout:
                self._condition.wait(timeout)
            return self._outbox.popleft() if self._outbox else None

    def send(self, post) -> bool:
        event, data = post
        return self.reporter.quiet(data["for"]) if event == "quiet" else self.reporter.sound(data.get("after"))

    def _send_forever(self) -> None:
        while True:
            post = self.take(timeout=1.0)
            if post is not None:
                try:
                    self.send(post)
                except Exception:  # never let the sender die
                    log.exception("could not tell Foreground about the quiet")

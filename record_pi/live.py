"""The live sound, sent to Foreground's visualizer so its MilkDrop presets move with the record.

The stream hands every chunk of the turntable's audio to LiveAudio.feed. Twenty times a second it takes the
newest 1024 stereo samples (23 ms, what MilkDrop looks at per frame) and makes a frame:

  l, r  the waveform of each channel, averaged 8 samples at a time down to 128 points, as signed bytes
        (-128 to 127, full scale) in base64. That keeps everything under 2.7 kHz: the bass and middle.
  hi    how much is above that, from 0 to 1: the RMS of the difference between neighbouring samples.
        The page adds noise of that size back, so cymbals and hi-hats still show.

Every 100 ms the frames made since the last post go to Foreground as one `levels` event on the
`visualizer` widget, on a thread of their own so a slow answer never holds the audio up. Nothing is
sent while the turntable is silent (after a 2-second tail), and a failed post waits 5 s before the next.
"""
import array
import base64
import logging
import math
import sys
import threading
import time

from .capture import CHANNELS, RATE

log = logging.getLogger("record_pi.live")

FRAMES_PER_SECOND = 20
WINDOW = 1024                  # stereo samples in a frame
DECIMATE = 8                   # WINDOW / DECIMATE points per channel are sent
POST_SECONDS = 0.1
TAIL_SECONDS = 2.0             # keep sending this long after the sound drops below the silence threshold
RETRY_SECONDS = 5.0
FULL_SCALE = 32768.0
STEP_BYTES = RATE * CHANNELS * 2 // FRAMES_PER_SECOND
WINDOW_BYTES = WINDOW * CHANNELS * 2


def _signed_byte(value: float) -> int:
    return max(-128, min(127, int(round(value / 256))))


def frame(pcm: bytes) -> tuple[dict, float]:
    """One frame from WINDOW stereo 16-bit samples, and its level in dBFS."""
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) - len(pcm) % 4])
    if sys.byteorder == "big":
        samples.byteswap()
    left, right = samples[0::2], samples[1::2]
    count = len(left)
    points_l, points_r = bytearray(), bytearray()
    for start in range(0, count - count % DECIMATE, DECIMATE):
        points_l.append(_signed_byte(sum(left[start:start + DECIMATE]) / DECIMATE) & 0xFF)
        points_r.append(_signed_byte(sum(right[start:start + DECIMATE]) / DECIMATE) & 0xFF)
    square = diff_square = 0.0
    previous = None
    for index in range(count):
        mono = (left[index] + right[index]) / 2
        square += mono * mono
        if previous is not None:
            diff_square += (mono - previous) ** 2
        previous = mono
    rms = math.sqrt(square / count) if count else 0.0
    hi = math.sqrt(diff_square / max(1, count - 1)) / FULL_SCALE
    level = 20 * math.log10(rms / FULL_SCALE) if rms > 0 else -120.0
    data = {
        "l": base64.b64encode(bytes(points_l)).decode("ascii"),
        "r": base64.b64encode(bytes(points_r)).decode("ascii"),
        "hi": round(min(1.0, hi), 3),
    }
    return data, level


class LiveAudio:
    def __init__(self, reporter, silence_dbfs: float, clock=time.monotonic, start_sender=True):
        self.reporter = reporter
        self.silence_dbfs = silence_dbfs
        self._clock = clock
        self._pending = bytearray()      # audio since the last frame was taken
        self._window = bytearray()       # the newest WINDOW_BYTES of audio
        self._frames = []                # made, not yet handed to the sender
        self._loud_at = None             # when the sound was last above the threshold
        self._batch_at = None            # when the current batch was started
        self._outbox = None              # the newest batch waiting to be posted
        self._condition = threading.Condition()
        self._wait_until = 0.0
        self.posted = 0
        if start_sender:
            threading.Thread(target=self._send_forever, name="record-pi-live", daemon=True).start()

    def feed(self, chunk: bytes) -> None:
        """Take a chunk of the stream. Called on the stream's thread; never blocks on the network."""
        self._window += chunk
        if len(self._window) > WINDOW_BYTES:
            del self._window[: len(self._window) - WINDOW_BYTES]
        self._pending += chunk
        while len(self._pending) >= STEP_BYTES:
            del self._pending[:STEP_BYTES]
            self._make_frame()

    def _make_frame(self) -> None:
        if len(self._window) < WINDOW_BYTES:
            return
        now = self._clock()
        data, level = frame(bytes(self._window))
        if level >= self.silence_dbfs:
            self._loud_at = now
        if self._loud_at is None or now - self._loud_at > TAIL_SECONDS:
            self._frames, self._batch_at = [], None
            return
        if self._batch_at is None:
            self._batch_at = now
        self._frames.append(data)
        if now - self._batch_at >= POST_SECONDS - 1e-6 or len(self._frames) >= int(FRAMES_PER_SECOND * POST_SECONDS):
            with self._condition:
                self._outbox = {"rate": FRAMES_PER_SECOND, "frames": self._frames}   # an unsent older batch is dropped
                self._condition.notify()
            self._frames, self._batch_at = [], None

    def take(self, timeout: float | None = None) -> dict | None:
        """The newest batch waiting, if any. The sender thread's half; tests call it directly."""
        with self._condition:
            if self._outbox is None and timeout:
                self._condition.wait(timeout)
            batch, self._outbox = self._outbox, None
            return batch

    def send(self, batch: dict) -> bool:
        if self._clock() < self._wait_until:
            return False
        ok = self.reporter.live(batch)
        if ok:
            self.posted += 1
        else:
            self._wait_until = self._clock() + RETRY_SECONDS
        return ok

    def _send_forever(self) -> None:
        while True:
            batch = self.take(timeout=1.0)
            if batch is not None:
                try:
                    self.send(batch)
                except Exception:  # never let the sender die
                    log.exception("could not send the live sound")

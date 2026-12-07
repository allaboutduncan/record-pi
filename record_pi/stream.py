"""One arecord that runs as long as the service does, so the turntable can be heard by two things at once.

Only one program can record from an ALSA device. Instead of a new arecord for each sample, the service
keeps one running and splits what it hears: the listen loop takes samples from it for Shazam (`record`,
as Capture does), and every chunk is also handed to `on_audio`, which sends the live sound to Foreground's
visualizer. The CLI's check, once and levels keep using Capture, with the service stopped.
"""
import io
import logging
import subprocess
import threading
import time
import wave
from collections import deque

from .capture import CHANNELS, RATE, CaptureError, explain

log = logging.getLogger("record_pi.stream")

BYTES_PER_SECOND = RATE * CHANNELS * 2
CHUNK_BYTES = BYTES_PER_SECOND // 20      # 50 ms of audio per read
KEEP_SECONDS = 40                         # enough for the longest sample (30 s) and a little more
EXTRA_SECONDS = 10                        # how long past a sample's length record() waits for audio
RESTART_FIRST_SECONDS = 2                 # after arecord stops, start it again after this...
RESTART_MAX_SECONDS = 30                  # ...doubling up to this


class StreamCapture:
    def __init__(self, device: str, on_audio=None, popen=subprocess.Popen, clock=time.monotonic, sleep=time.sleep):
        self.device = device
        self._on_audio = on_audio
        self._popen = popen
        self._clock = clock
        self._sleep = sleep
        self._condition = threading.Condition()
        self._chunks = deque()        # (offset of its first byte, chunk) for the last KEEP_SECONDS of audio
        self._kept = 0                # bytes in _chunks
        self._written = 0             # bytes heard since the start
        self._error = None            # why arecord last stopped, for record() to report
        self._process = None
        self._stopped = False
        self._thread = None

    def command(self) -> list:
        return ["arecord", "-q", "-D", self.device, "-f", "S16_LE", "-r", str(RATE), "-c", str(CHANNELS), "-t", "raw", "-"]

    # ---- the reader ----

    def start(self) -> "StreamCapture":
        self._thread = threading.Thread(target=self._read_forever, name="record-pi-stream", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stopped = True
        process = self._process
        if process is not None:
            try:
                process.terminate()
            except OSError:
                pass
        with self._condition:
            self._condition.notify_all()

    def _read_forever(self) -> None:
        wait = 0
        while not self._stopped:
            heard = self._read_once()
            if self._stopped:
                return
            wait = RESTART_FIRST_SECONDS if heard else min(RESTART_MAX_SECONDS, (wait * 2) or RESTART_FIRST_SECONDS)
            log.warning("%s; starting it again in %d s", self._error, wait)
            self._sleep(wait)

    def _read_once(self) -> bool:
        """Run arecord until it stops. True when it gave any audio."""
        heard = False
        try:
            self._process = self._popen(self.command(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except FileNotFoundError:
            self._fail("arecord is not installed (sudo apt install alsa-utils)")
            return False
        except OSError as exc:
            self._fail(f"arecord could not be run: {exc}")
            return False
        process = self._process
        try:
            while not self._stopped:
                chunk = process.stdout.read(CHUNK_BYTES)
                if not chunk:
                    break
                heard = True
                self._take(chunk)
        finally:
            try:
                process.kill()
            except OSError:
                pass
            said = b""
            try:
                said = process.stderr.read() or b""
            except (OSError, ValueError):
                pass
            process.wait()
        lines = said.decode("utf-8", "replace").strip().splitlines()
        self._fail(f"recording from {self.device} stopped: {explain(lines[-1]) if lines else 'no reason given'}")
        return heard

    def _fail(self, reason: str) -> None:
        with self._condition:
            self._error = reason
            self._condition.notify_all()

    def _take(self, chunk: bytes) -> None:
        with self._condition:
            self._chunks.append((self._written, chunk))
            self._written += len(chunk)
            self._kept += len(chunk)
            while self._kept - len(self._chunks[0][1]) >= KEEP_SECONDS * BYTES_PER_SECOND:
                self._kept -= len(self._chunks.popleft()[1])
            self._condition.notify_all()
        if self._on_audio is not None:
            try:
                self._on_audio(chunk)
            except Exception:  # the live feed may never stop the listening
                log.exception("the live audio feed failed")

    # ---- what the listen loop asks for ----

    def record(self, seconds: int) -> bytes:
        """The next `seconds` of audio, as 16-bit stereo WAV bytes, like Capture.record."""
        if isinstance(seconds, bool) or not isinstance(seconds, int) or seconds < 1:
            raise ValueError("seconds must be a whole number above zero")
        need = seconds * BYTES_PER_SECOND
        deadline = self._clock() + seconds + EXTRA_SECONDS
        with self._condition:
            start = self._written
            while self._written - start < need:
                left = deadline - self._clock()
                if left <= 0 or self._stopped:
                    reason = self._error or f"no audio from {self.device}"
                    raise CaptureError(reason)
                self._condition.wait(min(left, 1.0))
            end = start + need
            pcm = b"".join(chunk[max(0, start - at):end - at] for at, chunk in self._chunks
                           if at < end and at + len(chunk) > start)
        out = io.BytesIO()
        with wave.open(out, "wb") as writer:
            writer.setnchannels(CHANNELS)
            writer.setsampwidth(2)
            writer.setframerate(RATE)
            writer.writeframes(pcm)
        return out.getvalue()

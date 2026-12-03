"""The listen loop: is the turntable selected, is there sound, what is it, tell Foreground.

Every outside part is handed in, so the loop runs the same against real hardware and against
fakes. One call to step() is one pass; it returns how long to wait before the next.
"""
import logging
import time

from .capture import CaptureError
from .levels import LevelError, dbfs
from .recognizers.base import RecognizerUnavailable

log = logging.getLogger("record_pi.loop")

PROBE_SECONDS = 2         # while silent: listen this long...
PROBE_WAIT_SECONDS = 5    # ...this often, so a needle drop is caught quickly
RETRY_FIRST_SECONDS = 30  # after Shazam fails, wait this long before asking again...
RETRY_MAX_SECONDS = 300   # ...doubling up to this


def _key(track) -> tuple[str, str]:
    """What makes two answers the same track: title and artist, as Foreground compares them, minus case."""
    return track.title.strip().casefold(), track.artist.strip().casefold()


class Listener:
    def __init__(self, receiver, capture, recognizer, reporter, sample_seconds: int, interval_seconds: int,
                 silence_dbfs: float, confirm_matches: int = 1, clock=time.monotonic):
        self.receiver, self.capture, self.recognizer, self.reporter = receiver, capture, recognizer, reporter
        self.sample_seconds = sample_seconds
        self.interval_seconds = interval_seconds
        self.silence_dbfs = silence_dbfs
        self.confirm_matches = confirm_matches
        self._clock = clock
        self._hearing = False       # sound was heard on the last pass
        self._announced = None      # key of the last track Foreground accepted
        self._candidate = None      # key of the track waiting to be confirmed
        self._agreeing = 0          # samples in a row that named the candidate
        self._retry_at = 0.0        # do not ask the recognizer before this
        self.retry_wait = 0         # the current wait after a recognizer failure
        self._stopped = False

    # ---- one pass ----

    def step(self) -> float:
        """Run one pass. Returns the seconds to wait before the next."""
        try:
            return self._step()
        except (CaptureError, LevelError) as exc:
            log.warning("could not listen: %s", exc)
        except Exception:  # nothing a part does may end the service
            log.exception("a pass failed")
        return self.interval_seconds

    def _silent(self) -> None:
        if self._hearing:
            log.info("silence")
        self._hearing = False
        self._announced = self._candidate = None  # the next record is announced even if it is the same one
        self._agreeing = 0

    def _step(self) -> float:
        if self.receiver.selected() is False:
            self._silent()
            return self.interval_seconds
        if not self._hearing:
            if dbfs(self.capture.record(PROBE_SECONDS)) < self.silence_dbfs:
                return PROBE_WAIT_SECONDS
            log.info("sound")
            self._hearing = True
        began = self._clock()
        sample = self.capture.record(self.sample_seconds)
        if dbfs(sample) < self.silence_dbfs:
            self._silent()
            return PROBE_WAIT_SECONDS
        matched, offset = self._identify(sample)
        # The offset is where the sample began; the track has moved on while it was recorded and identified.
        position = None if offset is None else offset + (self._clock() - began)
        self.reporter.audio(matched, position)
        return max(0, self.interval_seconds - self.sample_seconds)

    def _identify(self, sample: bytes) -> tuple[bool | None, float | None]:
        """Ask what the sample is and announce a new track.

        Returns (matched, offset). matched: True matched, False no match, None could not ask.
        offset: seconds into the track at which the sample began, only for the track Foreground is showing.
        """
        if self._clock() < self._retry_at:
            return None, None
        try:
            track = self.recognizer.identify(sample)
        except RecognizerUnavailable as exc:
            self.retry_wait = min(RETRY_MAX_SECONDS, self.retry_wait * 2 or RETRY_FIRST_SECONDS)
            self._retry_at = self._clock() + self.retry_wait
            log.warning("recognizer unavailable (%s); asking again in %d s", exc, self.retry_wait)
            return None, None
        self.retry_wait, self._retry_at = 0, 0.0
        if track is None:
            self._candidate, self._agreeing = None, 0
            return False, None
        key = _key(track)
        if key != self._announced:
            self._agreeing = self._agreeing + 1 if key == self._candidate else 1
            self._candidate = key
            if self._agreeing >= self.confirm_matches and self.reporter.track(track):
                log.info("now playing: %s by %s", track.title, track.artist)
                self._announced = key
        return True, track.offset if key == self._announced else None

    # ---- forever ----

    def stop(self) -> None:
        self._stopped = True

    def run(self, sleep=time.sleep) -> None:
        while not self._stopped:
            sleep(self.step())

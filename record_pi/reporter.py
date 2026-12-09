"""Tell Foreground what was heard, as events posted to its now-playing widget."""
import json
import logging
import urllib.error
import urllib.request

from .recognizers.base import Track

log = logging.getLogger("record_pi.reporter")
TIMEOUT_SECONDS = 6
WIDGET = "now-playing"
LIVE_WIDGET = "visualizer"
LIVE_TIMEOUT_SECONDS = 1   # live sound is only worth anything now


class Reporter:
    def __init__(self, url: str, token: str, opener=urllib.request.urlopen, widget: str = WIDGET,
                 timeout: float = TIMEOUT_SECONDS):
        self._endpoint = f"{url.rstrip('/')}/api/events/{widget}"
        self._timeout = timeout
        self._token = token
        self._open = opener
        self._last_failure = None

    def _post(self, event: str, data: dict) -> bool:
        body = json.dumps({"event": event, "data": data}).encode("utf-8")
        request = urllib.request.Request(self._endpoint, data=body, method="POST", headers={
            "Authorization": f"Bearer {self._token}", "Content-Type": "application/json",
        })
        try:
            with self._open(request, timeout=self._timeout) as response:
                status = getattr(response, "status", 200)
            failure = None if 200 <= status < 300 else f"Foreground answered {status}"
        except urllib.error.HTTPError as exc:
            said = exc.read(300).decode("utf-8", "replace").strip()
            failure = f"Foreground answered {exc.code}: {said}" if said else f"Foreground answered {exc.code}"
        except Exception as exc:  # unreachable, timed out, not Foreground
            failure = f"Foreground could not be reached: {exc}"
        if failure and failure != self._last_failure:
            log.warning("%s", failure)  # once, not on every pass
        elif not failure and self._last_failure:
            log.info("Foreground is accepting events again")
        self._last_failure = failure
        return failure is None

    def track(self, track: Track) -> bool:
        """The recognized track changed. True when Foreground accepted it."""
        return self._post("track", {"title": track.title, "artist": track.artist, "album": track.album, "art_url": track.art_url})

    def audio(self, matched: bool | None, position: float | None = None, track: Track | None = None) -> bool:
        """Sound was heard. matched: True recognized, False not recognized, None could not ask.

        track is what the sample matched, sent as its title and artist, so Foreground can tell whether the
        match is for the song it shows. position is how many seconds into that song playback is right now.
        Both are only sent with a match.
        """
        data = {} if matched is None else {"matched": matched}
        if matched is True and track is not None:
            data["title"], data["artist"] = track.title, track.artist
        if matched is True and position is not None:
            data["position"] = round(position, 1)
        return self._post("audio", data)

    def quiet(self, seconds: float) -> bool:
        """The sound has stayed under the silence threshold this many seconds."""
        return self._post("quiet", {"for": round(seconds, 1)})

    def sound(self, after: float | None = None) -> bool:
        """The sound is back, after this many seconds of quiet (None: there was no quiet to measure)."""
        return self._post("sound", {} if after is None else {"after": round(after, 1)})

    def live(self, batch: dict) -> bool:
        """Frames of the live sound, for the visualizer: {"rate", "frames": [{"l", "r", "hi"}]}."""
        return self._post("levels", batch)

    def ping(self) -> bool:
        """Check the address and token with an event no widget acts on."""
        return self._post("record-pi-check", {})

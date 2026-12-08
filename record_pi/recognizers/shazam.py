"""Shazam, through the ShazamIO library. Shazam's API is unofficial and can change without notice,
so its answer is read defensively: anything unexpected is "no match" or "unavailable", never a crash."""
import asyncio

from .base import RecognizerUnavailable, Track

TIMEOUT_SECONDS = 20


def _text(value) -> str | None:
    if not isinstance(value, str):
        return None
    return value.strip() or None


def _album(sections) -> str | None:
    for section in sections if isinstance(sections, list) else []:
        metadata = section.get("metadata") if isinstance(section, dict) else None
        for item in metadata if isinstance(metadata, list) else []:
            if isinstance(item, dict) and item.get("title") == "Album":
                return _text(item.get("text"))
    return None


def _cover(images) -> str | None:
    if not isinstance(images, dict):
        return None
    for key in ("coverarthq", "coverart"):
        url = _text(images.get(key))
        if url and url.startswith("https://"):
            return url
    return None


MAX_OFFSET_SECONDS = 6 * 3600


def _offset(matches) -> float | None:
    """Where in the track the sample began, from the first match."""
    first = matches[0] if isinstance(matches, list) and matches else None
    value = first.get("offset") if isinstance(first, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= MAX_OFFSET_SECONDS:
        return None
    return float(value)


def parse(answer: object) -> Track | None:
    """Read Shazam's answer. None means Shazam answered and knows no match."""
    if not isinstance(answer, dict):
        raise RecognizerUnavailable("Shazam's answer was not an object")
    track = answer.get("track")
    if not isinstance(track, dict):
        return None
    title, artist = _text(track.get("title")), _text(track.get("subtitle"))
    if not title or not artist:
        return None
    return Track(title, artist, _album(track.get("sections")), _cover(track.get("images")), _offset(answer.get("matches")))


# shazamio on its own tries a request 20 times, waiting up to 60 s between tries, and counts 429 (too many
# requests) among the answers worth trying again. A throttled Pi then only ever saw our TimeoutError, never
# why. Here a 429 is reported at once (the listen loop backs off from 30 s to 5 minutes), and a server error
# or dropped connection is tried once more, quickly.
RETRY_ATTEMPTS = 2
RETRY_STATUSES = {500, 502, 503, 504}


def _shazam():
    # imported late: it is large, and tests of other parts never need it
    from aiohttp_retry import ExponentialRetry
    from shazamio import HTTPClient, Shazam
    retry = ExponentialRetry(attempts=RETRY_ATTEMPTS, start_timeout=0.5, max_timeout=2, statuses=RETRY_STATUSES)
    return Shazam(http_client=HTTPClient(retry_options=retry))


class ShazamRecognizer:
    def __init__(self, client=_shazam):
        self._client = client

    async def _ask(self, wav: bytes) -> object:
        async with self._client() as shazam:
            return await asyncio.wait_for(shazam.recognize(wav), TIMEOUT_SECONDS)

    def identify(self, wav: bytes) -> Track | None:
        try:
            answer = asyncio.run(self._ask(wav))
        except Exception as exc:  # no network, throttled, a changed API, a sample it cannot fingerprint
            raise RecognizerUnavailable(f"{type(exc).__name__}: {exc}".rstrip(": ")) from None
        return parse(answer)

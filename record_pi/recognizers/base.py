"""What every recognizer looks like to the rest of record-pi."""
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Track:
    title: str
    artist: str
    album: str | None = None
    art_url: str | None = None
    offset: float | None = None  # seconds into the track at which the sample began, when the service says


class RecognizerUnavailable(Exception):
    """The service could not be asked or its answer made no sense. Not the same as "no match"."""


class Recognizer(Protocol):
    def identify(self, wav: bytes) -> Track | None:
        """The track in this WAV sample, or None when the service knows no match.

        Raises RecognizerUnavailable when the service cannot be asked.
        """

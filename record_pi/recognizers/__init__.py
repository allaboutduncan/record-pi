"""Recognizers turn a WAV sample into a Track. To add one: a file here, and a name below."""
from .base import Recognizer


def make_recognizer(name: str) -> Recognizer:
    if name == "shazam":
        from .shazam import ShazamRecognizer
        return ShazamRecognizer()
    raise ValueError(f"unknown recognizer '{name}'")

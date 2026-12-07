"""Read and check config.yaml. Every problem is found before any is reported."""
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import yaml

DEFAULT_PATH = "/etc/record-pi/config.yaml"
RECOGNIZERS = ("shazam",)
PLACEHOLDER_TOKEN = "change-me"


class ConfigError(Exception):
    """The configuration cannot be used. `problems` lists everything wrong with it."""

    def __init__(self, problems: list[str]):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


@dataclass(frozen=True)
class Config:
    foreground_url: str
    foreground_token: str
    receiver_address: str
    receiver_zone: str
    receiver_input: str
    device: str
    sample_seconds: int
    interval_seconds: int
    silence_dbfs: float
    recognizer: str
    confirm_matches: int
    live_audio: bool = True


def _section(raw: dict, name: str, problems: list[str]) -> dict:
    value = raw.get(name, {})
    if value is None:
        return {}
    if not isinstance(value, dict):
        problems.append(f"{name} must be a group of settings")
        return {}
    return value


def _text(section: dict, name: str, key: str, default: str, problems: list[str], pattern: str | None = None) -> str:
    value = section.get(key, default)
    if value is None:
        value = default
    if not isinstance(value, str):
        problems.append(f"{name}.{key} must be text")
        return default
    value = value.strip()
    if pattern and value and not re.fullmatch(pattern, value):
        problems.append(f"{name}.{key} '{value}' has characters that are not allowed")
        return default
    return value


def _number(section: dict, name: str, key: str, default, low, high, problems: list[str], whole: bool = True):
    value = section.get(key, default)
    kinds = (int,) if whole else (int, float)
    if isinstance(value, bool) or not isinstance(value, kinds):
        problems.append(f"{name}.{key} must be a {'whole ' if whole else ''}number")
        return default
    if not low <= value <= high:
        problems.append(f"{name}.{key} must be between {low} and {high}")
        return default
    return value if whole else float(value)


def parse_config(raw: object) -> Config:
    """Turn the parsed YAML into a Config, or raise ConfigError listing everything wrong."""
    if not isinstance(raw, dict):
        raise ConfigError(["the file must hold groups of settings (foreground, receiver, audio, recognizer)"])
    problems: list[str] = []
    foreground = _section(raw, "foreground", problems)
    receiver = _section(raw, "receiver", problems)
    audio = _section(raw, "audio", problems)
    recognizer = _section(raw, "recognizer", problems)

    url = _text(foreground, "foreground", "url", "", problems).rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        problems.append("foreground.url must be an http or https address, such as http://192.168.1.10:8080")
    token = _text(foreground, "foreground", "token", "", problems)
    if not token or token == PLACEHOLDER_TOKEN:
        problems.append("foreground.token must be set to Foreground's EVENT_TOKEN")

    address = _text(receiver, "receiver", "address", "", problems, r"[A-Za-z0-9.\-]+(:\d{1,5})?")
    zone = _text(receiver, "receiver", "zone", "main", problems, r"[A-Za-z0-9_]+") or "main"
    wanted_input = _text(receiver, "receiver", "input", "av4", problems) or "av4"

    device = _text(audio, "audio", "device", "plughw:1,0", problems, r"[A-Za-z0-9_:,.=\-]+")
    if not device:
        problems.append("audio.device must name an ALSA device, such as plughw:1,0")
    sample = _number(audio, "audio", "sample_seconds", 12, 3, 30, problems)
    interval = _number(audio, "audio", "interval_seconds", 30, 5, 3600, problems)
    if interval < sample:
        problems.append("audio.interval_seconds must be at least audio.sample_seconds")
    silence = _number(audio, "audio", "silence_dbfs", -45.0, -100, 0, problems, whole=False)

    name = _text(recognizer, "recognizer", "name", "shazam", problems) or "shazam"
    if name not in RECOGNIZERS:
        problems.append(f"recognizer.name must be one of: {', '.join(RECOGNIZERS)}")
    confirm = _number(recognizer, "recognizer", "confirm_matches", 1, 1, 5, problems)
    live = foreground.get("live_audio", True)
    if not isinstance(live, bool):
        problems.append("foreground.live_audio must be true or false")
        live = True

    if problems:
        raise ConfigError(problems)
    return Config(url, token, address, zone, wanted_input, device, sample, interval, silence, name, confirm, live)


def load_config(path: str | Path) -> Config:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError([f"{path} not found"]) from None
    except OSError as exc:
        raise ConfigError([f"{path} cannot be read: {exc.strerror or exc}"]) from None
    try:
        raw = yaml.safe_load(text)
    except Exception as exc:  # PyYAML raises more than YAMLError on odd input
        raise ConfigError([f"{path} is not valid YAML: {str(exc).splitlines()[0]}"]) from None
    return parse_config(raw)

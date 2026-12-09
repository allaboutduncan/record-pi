"""The record-pi command: run the service, or check its parts by hand."""
import argparse
import logging
import os
import sys
from dataclasses import dataclass

from .capture import Capture, CaptureError
from .config import DEFAULT_PATH, Config, ConfigError, load_config
from .levels import LevelError, dbfs
from .live import LiveAudio
from .quiet import QuietWatch
from .loop import Listener
from .receiver import Receiver
from .recognizers import make_recognizer
from .recognizers.base import RecognizerUnavailable
from .reporter import LIVE_TIMEOUT_SECONDS, LIVE_WIDGET, Reporter
from .stream import StreamCapture


@dataclass
class Parts:
    config: Config
    receiver: object
    capture: object
    recognizer: object
    reporter: object


def build_parts(config: Config) -> Parts:
    return Parts(
        config,
        receiver=Receiver(config.receiver_address, config.receiver_zone, config.receiver_input),
        capture=Capture(config.device),
        recognizer=make_recognizer(config.recognizer),
        reporter=Reporter(config.foreground_url, config.foreground_token),
    )


def _heard(level: float, threshold: float) -> str:
    return f"{level:6.1f} dBFS, {'sound' if level >= threshold else 'silence'} (threshold {threshold:g})"


def _describe(track) -> str:
    return f"{track.title} by {track.artist}" + (f", from {track.album}" if track.album else "")


def check(parts: Parts, out=print) -> int:
    """Try each part once and say which work. Records one full sample, so it takes a little while."""
    config, failed = parts.config, False
    sample = None
    try:
        sample = parts.capture.record(config.sample_seconds)
        out(f"ok    audio       {config.device}: {_heard(dbfs(sample), config.silence_dbfs)}")
    except (CaptureError, LevelError) as exc:
        sample, failed = None, True
        out(f"FAIL  audio       {exc}")

    if not parts.receiver.address:
        out("skip  receiver    no address set, so only the silence threshold decides")
    else:
        status = parts.receiver.status()
        if status is None:
            failed = True
            out(f"FAIL  receiver    no answer from {parts.receiver.address}; is it a MusicCast receiver with network standby on?")
        else:
            where = "selected" if parts.receiver.selected() else f"not on {parts.receiver.wanted_input}, so record-pi would wait"
            out(f"ok    receiver    {status['power']}, input {status['input']} ({where})")

    if sample is None:
        out("skip  recognizer  no sample to send")
    else:
        try:
            track = parts.recognizer.identify(sample)
            out(f"ok    recognizer  {config.recognizer} answered: {_describe(track) if track else 'no match for this sample'}")
        except RecognizerUnavailable as exc:
            failed = True
            out(f"FAIL  recognizer  {config.recognizer}: {exc}")

    if parts.reporter.ping():
        out(f"ok    Foreground  {config.foreground_url} accepted the token")
    else:
        failed = True
        out(f"FAIL  Foreground  {config.foreground_url} did not accept a test event; check the address and token")
    return 1 if failed else 0


def once(parts: Parts, out=print, save: str | None = None) -> int:
    """Record one sample, say how loud it was and what it is. Tells Foreground nothing."""
    config = parts.config
    try:
        sample = parts.capture.record(config.sample_seconds)
        level = dbfs(sample)
    except (CaptureError, LevelError) as exc:
        out(f"could not listen: {exc}")
        return 1
    out(f"level: {_heard(level, config.silence_dbfs)}")
    if save:
        with open(save, "wb") as handle:
            handle.write(sample)
        out(f"saved: {save}")
    try:
        track = parts.recognizer.identify(sample)
    except RecognizerUnavailable as exc:
        out(f"{config.recognizer} could not be asked: {exc}")
        return 1
    if track is None:
        out("no match")
    else:
        out(f"title:  {track.title}\nartist: {track.artist}\nalbum:  {track.album or '-'}\ncover:  {track.art_url or '-'}")
        if track.offset is None:
            out("position: not given (lyrics in Foreground cannot follow the music without it)")
        else:
            out(f"position: {int(track.offset) // 60}:{int(track.offset) % 60:02d} into the track when the sample began")
    return 0


def levels(parts: Parts, out=print, count: int | None = None) -> int:
    """Print the loudness once a second, for choosing silence_dbfs. Ctrl-C stops it."""
    threshold = parts.config.silence_dbfs
    done = 0
    try:
        while count is None or done < count:
            level = dbfs(parts.capture.record(1))
            bar = "#" * max(0, int((level + 80) / 2))
            out(f"{_heard(level, threshold)}  {bar}")
            done += 1
    except (CaptureError, LevelError) as exc:
        out(f"could not listen: {exc}")
        return 1
    except KeyboardInterrupt:
        pass
    return 0


def stream_for(config: Config, stream_class=StreamCapture, live_class=LiveAudio, reporter_class=Reporter,
               quiet_class=QuietWatch):
    """The one arecord the service keeps running. What it hears is also watched for quiet (the gaps between
    songs, told to now-playing) and, when wanted, split off to the visualizer as the live sound."""
    quiet = quiet_class(reporter_class(config.foreground_url, config.foreground_token), config.silence_dbfs)
    feeds = [quiet.feed]
    if config.live_audio:
        reporter = reporter_class(config.foreground_url, config.foreground_token, widget=LIVE_WIDGET, timeout=LIVE_TIMEOUT_SECONDS)
        feeds.append(live_class(reporter, config.silence_dbfs).feed)

    def on_audio(chunk: bytes) -> None:
        for feed in feeds:
            try:
                feed(chunk)
            except Exception:  # one listener failing must not starve the other
                logging.getLogger("record_pi").exception("an audio feed failed")

    return stream_class(config.device, on_audio=on_audio)


def run(parts: Parts, out=print, stream_for=stream_for) -> int:
    """Listen until stopped. This is what the service runs."""
    config = parts.config
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s", stream=sys.stderr)
    logging.getLogger("record_pi").info(
        "listening on %s every %d s, reporting to %s, receiver check %s, live sound to the visualizer %s",
        config.device, config.interval_seconds, config.foreground_url,
        f"on ({config.receiver_address}, {config.receiver_input})" if config.receiver_address else "off",
        "on" if config.live_audio else "off",
    )
    stream = stream_for(config).start()   # one arecord for the whole run: samples and the live sound share it
    listener = Listener(parts.receiver, stream, parts.recognizer, parts.reporter, config.sample_seconds,
                        config.interval_seconds, config.silence_dbfs, config.confirm_matches)
    try:
        listener.run()
    except KeyboardInterrupt:
        pass
    finally:
        stream.stop()
    return 0


COMMANDS = {"run": run, "check": check, "once": once, "levels": levels}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="record-pi", description="Identify the record that is playing and tell Foreground.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, function in COMMANDS.items():
        sub = commands.add_parser(name, help=(function.__doc__ or name).splitlines()[0])
        sub.add_argument("--config", default=None, help=f"path to config.yaml (default: $RECORD_PI_CONFIG or {DEFAULT_PATH})")
        if name == "once":
            sub.add_argument("--save", default=None, metavar="FILE", help="also save the sample as a WAV file")
    args = parser.parse_args(argv)
    path = args.config or os.environ.get("RECORD_PI_CONFIG") or DEFAULT_PATH
    try:
        config = load_config(path)
    except ConfigError as exc:
        print(f"record-pi: {len(exc.problems)} problem(s) in the configuration:", file=sys.stderr)
        for problem in exc.problems:
            print(f"  - {problem}", file=sys.stderr)
        return 2
    extra = {"save": args.save} if args.command == "once" else {}
    return COMMANDS[args.command](build_parts(config), out=print, **extra)


if __name__ == "__main__":
    sys.exit(main())

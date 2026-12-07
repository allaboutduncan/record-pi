"""The one arecord the service keeps open: samples for Shazam and every chunk for the live sound."""
import io
import struct
import wave

import pytest

from record_pi.capture import CaptureError
from record_pi.stream import BYTES_PER_SECOND, CHUNK_BYTES, KEEP_SECONDS, StreamCapture


def pcm(seconds, value=1000):
    frames = int(seconds * BYTES_PER_SECOND // 4)
    return struct.pack(f"<{frames * 2}h", *([value] * frames * 2))


class Process:
    def __init__(self, audio=b"", stderr=b""):
        self.stdout, self.stderr = io.BytesIO(audio), io.BytesIO(stderr)
        self.killed = False

    def kill(self):
        self.killed = True

    def terminate(self):
        self.killed = True

    def wait(self):
        return 0


class Popen:
    """Hands out the given processes in turn, then ones that say the device is gone."""

    def __init__(self, *processes, raises=None):
        self.processes, self.raises, self.commands = list(processes), raises, []

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        if self.raises:
            raise self.raises
        return self.processes.pop(0) if self.processes else Process(stderr=b"arecord: audio open error: No such device\n")


def run_reader(stream):
    """Read what the fake processes give, on this thread, until they run out."""
    stream._read_once()
    while stream._popen.processes:
        stream._read_once()


def test_runs_one_raw_arecord_on_the_device():
    stream = StreamCapture("plughw:CARD=Dongle,DEV=0", popen=Popen())
    assert stream.command() == ["arecord", "-q", "-D", "plughw:CARD=Dongle,DEV=0", "-f", "S16_LE", "-r", "44100",
                                "-c", "2", "-t", "raw", "-"]


def test_every_chunk_goes_to_the_live_feed():
    heard = []
    stream = StreamCapture("x", on_audio=heard.append, popen=Popen(Process(pcm(1))))
    run_reader(stream)
    assert b"".join(heard) == pcm(1) and len(heard[0]) == CHUNK_BYTES


def test_a_live_feed_that_raises_does_not_stop_the_recording():
    def boom(chunk):
        raise RuntimeError("no")
    stream = StreamCapture("x", on_audio=boom, popen=Popen(Process(pcm(1))))
    run_reader(stream)
    assert stream._written == len(pcm(1))


def test_record_returns_the_next_seconds_as_wav(monkeypatch):
    import threading
    stream = StreamCapture("x", popen=Popen(Process(pcm(0.5, 5) + pcm(3, 7))))
    got = {}
    reader = threading.Thread(target=lambda: got.setdefault("wav", stream.record(2)))
    reader.start()
    import time
    time.sleep(0.05)               # record() is waiting before any audio arrives
    stream._read_once()
    reader.join(5)
    with wave.open(io.BytesIO(got["wav"]), "rb") as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (2, 2, 44100)
        frames = w.readframes(w.getnframes())
    assert len(frames) == 2 * BYTES_PER_SECOND and frames == (pcm(0.5, 5) + pcm(3, 7))[: 2 * BYTES_PER_SECOND]


def test_only_the_last_seconds_are_kept():
    stream = StreamCapture("x", popen=Popen(Process(pcm(KEEP_SECONDS + 5))))
    run_reader(stream)
    assert KEEP_SECONDS * BYTES_PER_SECOND <= stream._kept < (KEEP_SECONDS * BYTES_PER_SECOND + CHUNK_BYTES * 2)


def ticking():
    """A clock that moves on 10 s each time it is read, so record() gives up at once."""
    now = {"t": 0.0}

    def clock():
        now["t"] += 10
        return now["t"]
    return clock


def test_no_audio_names_why():
    stream = StreamCapture("plughw:3,0", popen=Popen(Process(stderr=b"arecord: main:850: audio open error: Device or resource busy\n")),
                           clock=ticking())
    stream._read_once()
    with pytest.raises(CaptureError) as caught:
        stream.record(2)
    assert "Device or resource busy" in str(caught.value) and "sudo systemctl stop record-pi" in str(caught.value)


def test_arecord_missing_is_named():
    stream = StreamCapture("x", popen=Popen(raises=FileNotFoundError()), clock=ticking())
    stream._read_once()
    with pytest.raises(CaptureError, match="arecord is not installed"):
        stream.record(1)


@pytest.mark.parametrize("seconds", [0, -1, 1.5, True])
def test_only_whole_positive_seconds(seconds):
    with pytest.raises(ValueError):
        StreamCapture("x", popen=Popen()).record(seconds)


def test_arecord_is_started_again_after_it_stops_waiting_longer_each_time_it_gives_nothing():
    waits = []
    popen = Popen(Process(pcm(0.2)), Process(), Process(), Process(pcm(0.2)))
    stream = StreamCapture("x", popen=popen, sleep=waits.append)

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 5:
            stream._stopped = True

    stream._sleep = sleep
    stream._read_forever()
    assert waits == [2, 4, 8, 2, 4] and len(popen.commands) == 5

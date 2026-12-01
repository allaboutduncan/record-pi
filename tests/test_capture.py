import subprocess
import types

import pytest

from record_pi.capture import Capture, CaptureError

from .helpers import wav


class Runner:
    def __init__(self, stdout=b"", returncode=0, stderr=b"", raises=None):
        self.calls, self.stdout, self.returncode, self.stderr, self.raises = [], stdout, returncode, stderr, raises

    def __call__(self, command, **kwargs):
        self.calls.append((command, kwargs))
        if self.raises:
            raise self.raises
        return types.SimpleNamespace(stdout=self.stdout, returncode=self.returncode, stderr=self.stderr)


def test_records_with_arecord_and_returns_the_wav():
    runner = Runner(stdout=wav(0.1, 0.5))
    sample = Capture("plughw:1,0", runner=runner).record(12)
    command, kwargs = runner.calls[0]
    assert command == ["arecord", "-q", "-D", "plughw:1,0", "-f", "S16_LE", "-r", "44100", "-c", "2", "-d", "12", "-t", "wav", "-"]
    assert kwargs["timeout"] == 22 and kwargs["capture_output"] is True
    assert sample == runner.stdout


@pytest.mark.parametrize("seconds", [0, -1, 1.5, True])
def test_only_whole_positive_seconds_can_be_recorded(seconds):
    with pytest.raises(ValueError):
        Capture("plughw:1,0", runner=Runner()).record(seconds)


def test_a_failed_recording_names_what_arecord_said():
    runner = Runner(returncode=1, stderr=b"arecord: main:830: audio open error: No such file or directory\n")
    with pytest.raises(CaptureError, match="audio open error: No such file or directory"):
        Capture("plughw:9,0", runner=runner).record(2)


def test_arecord_missing_hanging_or_silent_are_named_errors():
    with pytest.raises(CaptureError, match="arecord is not installed"):
        Capture("x", runner=Runner(raises=FileNotFoundError())).record(2)
    with pytest.raises(CaptureError, match="did not finish"):
        Capture("x", runner=Runner(raises=subprocess.TimeoutExpired("arecord", 12))).record(2)
    with pytest.raises(CaptureError, match="no audio"):
        Capture("x", runner=Runner(stdout=b"")).record(2)


def test_a_busy_device_says_the_service_probably_has_it():
    runner = Runner(returncode=1, stderr=b"arecord: main:850: audio open error: Device or resource busy\n")
    with pytest.raises(CaptureError) as caught:
        Capture("plughw:0,0", runner=runner).record(2)
    assert "Device or resource busy" in str(caught.value)
    assert "sudo systemctl stop record-pi" in str(caught.value)

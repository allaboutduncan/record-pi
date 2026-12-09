import pytest

from record_pi import cli
from record_pi.capture import CaptureError
from record_pi.config import parse_config
from record_pi.recognizers.base import RecognizerUnavailable, Track

from .helpers import wav

CONFIG = parse_config({"foreground": {"url": "http://10.0.0.2:8675", "token": "t0ken"}, "receiver": {"address": "10.0.0.9"}})


class Fakes:
    def __init__(self):
        self.sound = wav(0.05, 0.3)
        self.receiver_status = {"response_code": 0, "power": "on", "input": "av4"}
        self.playing = Track("So What", "Miles Davis", "Kind of Blue", None, 73.4)
        self.accepts = True
        self.address = "10.0.0.9"
        self.wanted_input = "av4"
        self.recorded = []

    # receiver
    def status(self):
        return self.receiver_status

    def selected(self):
        return None if self.receiver_status is None else (self.receiver_status["power"] == "on" and self.receiver_status["input"] == "av4")

    # capture
    def record(self, seconds):
        self.recorded.append(seconds)
        if isinstance(self.sound, Exception):
            raise self.sound
        return self.sound

    # recognizer
    def identify(self, sample):
        if isinstance(self.playing, Exception):
            raise self.playing
        return self.playing

    # reporter
    def ping(self):
        return self.accepts

    def parts(self):
        return cli.Parts(CONFIG, receiver=self, capture=self, recognizer=self, reporter=self)


def run(command, fakes, **kwargs):
    lines = []
    code = command(fakes.parts(), out=lines.append, **kwargs)
    return code, "\n".join(lines)


def test_check_passes_when_every_part_answers():
    code, text = run(cli.check, Fakes())
    assert code == 0
    assert "ok    audio" in text and "-13.5 dBFS" in text and "sound" in text
    assert "ok    receiver" in text and "on, input av4" in text
    assert "ok    recognizer" in text and "So What by Miles Davis" in text
    assert "ok    Foreground" in text and "FAIL" not in text


def test_check_names_each_part_that_fails_and_still_checks_the_rest():
    fakes = Fakes()
    fakes.receiver_status = None
    fakes.playing = RecognizerUnavailable("no route")
    fakes.accepts = False
    code, text = run(cli.check, fakes)
    assert code == 1
    assert "FAIL  receiver" in text and "10.0.0.9" in text
    assert "FAIL  recognizer" in text and "no route" in text
    assert "FAIL  Foreground" in text and "http://10.0.0.2:8675" in text
    assert "ok    audio" in text and "t0ken" not in text


def test_check_without_a_sample_skips_the_recognizer():
    fakes = Fakes()
    fakes.sound = CaptureError("recording from plughw:1,0 failed: audio open error")
    code, text = run(cli.check, fakes)
    assert code == 1 and "FAIL  audio" in text and "audio open error" in text and "skip  recognizer" in text


def test_check_reports_silence_another_input_and_no_match_without_calling_them_failures():
    fakes = Fakes()
    fakes.sound = wav(0.05, 0.0)
    fakes.receiver_status = {"response_code": 0, "power": "on", "input": "hdmi1"}
    fakes.playing = None
    code, text = run(cli.check, fakes)
    assert code == 0
    assert "silence" in text and "input hdmi1" in text and "not on av4" in text and "no match" in text


def test_check_says_when_the_receiver_check_is_off():
    fakes = Fakes()
    fakes.address = ""
    code, text = run(cli.check, fakes)
    assert "skip  receiver" in text and code == 0


def test_once_prints_what_it_heard_and_can_save_the_sample(tmp_path):
    fakes = Fakes()
    target = tmp_path / "sample.wav"
    code, text = run(cli.once, fakes, save=str(target))
    assert code == 0 and fakes.recorded == [12]
    assert "-13.5 dBFS" in text and "So What" in text and "Miles Davis" in text and "Kind of Blue" in text
    assert "position: 1:13 into the track" in text
    assert target.read_bytes() == fakes.sound


def test_once_says_when_shazam_gave_no_position():
    fakes = Fakes()
    fakes.playing = Track("So What", "Miles Davis")
    assert "position: not given" in run(cli.once, fakes)[1]


def test_once_reports_no_match_and_failures():
    fakes = Fakes()
    fakes.playing = None
    assert "no match" in run(cli.once, fakes)[1]
    fakes.playing = RecognizerUnavailable("throttled")
    code, text = run(cli.once, fakes)
    assert code == 1 and "throttled" in text
    fakes.sound = CaptureError("device busy")
    code, text = run(cli.once, fakes)
    assert code == 1 and "device busy" in text


def test_levels_prints_one_reading_a_second_marked_against_the_threshold():
    fakes = Fakes()
    code, text = run(cli.levels, fakes, count=2)
    lines = text.splitlines()
    assert code == 0 and fakes.recorded == [1, 1]
    assert sum("-13.5 dBFS" in line and "sound" in line for line in lines) == 2
    fakes.sound = wav(0.05, 0.0)
    assert "silence" in run(cli.levels, fakes, count=1)[1]


def test_main_reports_every_config_problem_and_exits_2(tmp_path, capsys):
    path = tmp_path / "config.yaml"
    path.write_text("foreground:\n  url: nope\n")
    assert cli.main(["check", "--config", str(path)]) == 2
    err = capsys.readouterr().err
    assert "foreground.url" in err and "foreground.token" in err


def test_main_runs_the_named_command_with_parts_built_from_the_config(tmp_path, capsys, monkeypatch):
    path = tmp_path / "config.yaml"
    path.write_text("foreground:\n  url: http://10.0.0.2:8675\n  token: abc\n")
    seen = {}

    def fake_once(parts, out, save=None):
        seen["parts"], seen["save"] = parts, save
        out("heard")
        return 0

    monkeypatch.setitem(cli.COMMANDS, "once", fake_once)
    assert cli.main(["once", "--config", str(path), "--save", "x.wav"]) == 0
    assert seen["save"] == "x.wav" and seen["parts"].config.foreground_token == "abc"
    assert seen["parts"].capture.device == "plughw:1,0" and "heard" in capsys.readouterr().out


def test_the_config_path_can_come_from_the_environment(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("RECORD_PI_CONFIG", str(tmp_path / "missing.yaml"))
    assert cli.main(["check"]) == 2 and "missing.yaml not found" in capsys.readouterr().err


def test_no_command_prints_help_and_exits_2(capsys):
    with pytest.raises(SystemExit) as caught:
        cli.main([])
    assert caught.value.code == 2


def test_run_listens_through_one_stream_with_the_quiet_watched_and_the_live_sound_split_off(monkeypatch):
    from record_pi.config import parse_config as parse

    made = {}

    class Stream:
        def __init__(self, device, on_audio=None):
            made["device"], made["on_audio"], made["stopped"] = device, on_audio, False

        def start(self):
            return self

        def stop(self):
            made["stopped"] = True

        def record(self, seconds):
            raise KeyboardInterrupt   # end the run at the first sample

    class Live:
        def __init__(self, reporter, silence):
            made["reporter"], made["silence"] = reporter, silence

        def feed(self, chunk):
            made.setdefault("live_chunks", []).append(chunk)

    class Quiet:
        def __init__(self, reporter, silence):
            made["quiet_reporter"] = reporter

        def feed(self, chunk):
            made.setdefault("quiet_chunks", []).append(chunk)
            raise RuntimeError("a broken feed")    # must not keep the chunk from the live sound

    def stream_for(config):
        return cli.stream_for(config, stream_class=Stream, live_class=Live, quiet_class=Quiet)

    fakes = Fakes()
    fakes.receiver_status = None
    assert cli.run(fakes.parts(), stream_for=stream_for) == 0
    assert made["device"] == "plughw:1,0" and made["stopped"] is True and made["on_audio"] is not None
    assert made["reporter"]._endpoint == "http://10.0.0.2:8675/api/events/visualizer" and made["silence"] == -45.0
    assert made["quiet_reporter"]._endpoint == "http://10.0.0.2:8675/api/events/now-playing"
    made["on_audio"](b"abcd")
    assert made["quiet_chunks"] == [b"abcd"] and made["live_chunks"] == [b"abcd"]

    quiet = parse({"foreground": {"url": "http://10.0.0.2:8675", "token": "t", "live_audio": False}})
    made.clear()
    cli.stream_for(quiet, stream_class=Stream, live_class=Live, quiet_class=Quiet)
    assert made["on_audio"] is not None and "reporter" not in made and "quiet_reporter" in made

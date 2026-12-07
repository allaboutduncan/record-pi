import pytest

from record_pi.config import Config, ConfigError, load_config, parse_config

GOOD = {"foreground": {"url": "http://10.0.0.2:8675/", "token": "t0ken"}}


def test_defaults_fill_everything_but_the_foreground_address_and_token():
    config = parse_config(GOOD)
    assert config == Config(
        foreground_url="http://10.0.0.2:8675", foreground_token="t0ken",
        receiver_address="", receiver_zone="main", receiver_input="av4",
        device="plughw:1,0", sample_seconds=12, interval_seconds=30, silence_dbfs=-45.0,
        recognizer="shazam", confirm_matches=1, live_audio=True,
    )


def test_live_audio_can_be_switched_off_and_must_be_true_or_false():
    assert parse_config({"foreground": {**GOOD["foreground"], "live_audio": False}}).live_audio is False
    with pytest.raises(ConfigError, match="live_audio must be true or false"):
        parse_config({"foreground": {**GOOD["foreground"], "live_audio": "yes"}})


def test_every_setting_can_be_set():
    config = parse_config({
        "foreground": {"url": "https://fg.example.com", "token": "x"},
        "receiver": {"address": "10.0.0.9", "zone": "zone2", "input": "AUDIO1"},
        "audio": {"device": "hw:2,0", "sample_seconds": 10, "interval_seconds": 45, "silence_dbfs": -38.5},
        "recognizer": {"name": "shazam", "confirm_matches": 2},
    })
    assert (config.receiver_address, config.receiver_zone, config.receiver_input) == ("10.0.0.9", "zone2", "AUDIO1")
    assert (config.device, config.sample_seconds, config.interval_seconds, config.silence_dbfs) == ("hw:2,0", 10, 45, -38.5)
    assert config.confirm_matches == 2


def test_every_problem_is_reported_in_one_message():
    with pytest.raises(ConfigError) as caught:
        parse_config({
            "foreground": {"url": "ftp://x", "token": ""},
            "receiver": {"address": "10.0.0.9/../x", "zone": "main zone"},
            "audio": {"sample_seconds": 25, "interval_seconds": 20, "silence_dbfs": "loud", "device": ""},
            "recognizer": {"name": "magic", "confirm_matches": 0},
        })
    message = str(caught.value)
    for part in ("foreground.url", "foreground.token", "receiver.address", "receiver.zone", "audio.device",
                 "audio.silence_dbfs", "audio.interval_seconds", "recognizer.name", "recognizer.confirm_matches"):
        assert part in message, part
    assert len(caught.value.problems) == 9


@pytest.mark.parametrize("raw", [None, [], "x", {"foreground": "x"}, {"audio": []}])
def test_a_file_of_the_wrong_shape_is_a_config_error_not_a_crash(raw):
    with pytest.raises(ConfigError):
        parse_config(raw)


@pytest.mark.parametrize("section,key,value", [
    ("audio", "sample_seconds", 2), ("audio", "sample_seconds", True), ("audio", "silence_dbfs", 3),
    ("audio", "interval_seconds", 5000), ("recognizer", "confirm_matches", 9),
])
def test_out_of_range_numbers_are_refused(section, key, value):
    with pytest.raises(ConfigError, match=f"{section}.{key}"):
        parse_config({**GOOD, section: {key: value}})


def test_the_placeholder_token_is_refused():
    with pytest.raises(ConfigError, match="foreground.token"):
        parse_config({"foreground": {"url": "http://10.0.0.2", "token": "change-me"}})


def test_load_reads_a_file_and_reports_a_missing_or_broken_one(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("foreground:\n  url: http://10.0.0.2:8675\n  token: abc\n")
    assert load_config(path).foreground_token == "abc"
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.yaml")
    path.write_text("foreground: [unclosed\n")
    with pytest.raises(ConfigError, match="not valid YAML"):
        load_config(path)


def test_the_example_config_is_valid_once_the_token_is_changed():
    import pathlib

    import yaml
    raw = yaml.safe_load((pathlib.Path(__file__).parent.parent / "config.example.yaml").read_text())
    raw["foreground"]["token"] = "real"
    assert parse_config(raw) == parse_config({"foreground": {"url": "http://192.168.1.10:8080", "token": "real"}})

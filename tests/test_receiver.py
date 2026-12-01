import io
import json

import pytest

from record_pi.receiver import Receiver


class Opener:
    def __init__(self, answer=None, raises=None):
        self.urls, self.answer, self.raises = [], answer, raises

    def __call__(self, url, timeout=None):
        self.urls.append((url, timeout))
        if self.raises:
            raise self.raises
        body = self.answer if isinstance(self.answer, bytes) else json.dumps(self.answer).encode()
        return io.BytesIO(body)


def status(power="on", selected="av4", code=0):
    return {"response_code": code, "power": power, "input": selected, "volume": 80}


def test_on_and_on_the_turntable_input_is_yes():
    opener = Opener(status())
    assert Receiver("10.0.0.9", "main", "av4", opener=opener).selected() is True
    assert opener.urls == [("http://10.0.0.9/YamahaExtendedControl/v1/main/getStatus", 4)]


def test_the_zone_is_part_of_the_address_and_input_names_ignore_case():
    opener = Opener(status(selected="AV4"))
    assert Receiver("10.0.0.9", "zone2", "Av4 ", opener=opener).selected() is True
    assert "/v1/zone2/getStatus" in opener.urls[0][0]


@pytest.mark.parametrize("answer", [status(power="standby"), status(selected="hdmi1"), status(power="off")])
def test_standby_or_another_input_is_no(answer):
    assert Receiver("10.0.0.9", "main", "av4", opener=Opener(answer)).selected() is False


@pytest.mark.parametrize("answer", [b"<html>", [], {}, status(code=3), {"response_code": 0, "power": 1, "input": None}])
def test_an_answer_that_makes_no_sense_is_unknown(answer):
    assert Receiver("10.0.0.9", "main", "av4", opener=Opener(answer)).selected() is None


def test_a_receiver_that_cannot_be_reached_is_unknown():
    assert Receiver("10.0.0.9", "main", "av4", opener=Opener(raises=OSError("timed out"))).selected() is None


def test_no_address_means_no_check_and_always_yes():
    opener = Opener(status(power="standby"))
    assert Receiver("", "main", "av4", opener=opener).selected() is True and opener.urls == []

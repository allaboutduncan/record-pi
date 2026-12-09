import io
import json
import logging
import urllib.error

from record_pi.recognizers.base import Track
from record_pi.reporter import Reporter


class Opener:
    def __init__(self, status=202, raises=None):
        self.requests, self.status, self.raises = [], status, raises

    def __call__(self, request, timeout=None):
        self.requests.append((request, timeout))
        if self.raises:
            raise self.raises
        response = io.BytesIO(b'{"ok": true}')
        response.status = self.status
        return response

    def sent(self, n=0):
        request = self.requests[n][0]
        return request.full_url, request.get_method(), dict(request.header_items()), json.loads(request.data)


def reporter(opener):
    return Reporter("http://10.0.0.2:8675", "t0ken", opener=opener)


def test_track_posts_the_event_in_foregrounds_format():
    opener = Opener()
    assert reporter(opener).track(Track("So What", "Miles Davis", "Kind of Blue", "https://x.example/a.jpg")) is True
    url, method, headers, body = opener.sent()
    assert (url, method) == ("http://10.0.0.2:8675/api/events/now-playing", "POST")
    assert headers["Authorization"] == "Bearer t0ken" and headers["Content-type"] == "application/json"
    assert body == {"event": "track", "data": {"title": "So What", "artist": "Miles Davis", "album": "Kind of Blue", "art_url": "https://x.example/a.jpg"}}
    assert opener.requests[0][1] == 6


def test_a_track_without_album_or_cover_sends_nulls():
    opener = Opener()
    reporter(opener).track(Track("So What", "Miles Davis"))
    assert opener.sent()[3]["data"] == {"title": "So What", "artist": "Miles Davis", "album": None, "art_url": None}


def test_audio_says_matched_missed_or_nothing():
    opener = Opener()
    r = reporter(opener)
    assert r.audio(True) and r.audio(False) and r.audio(None)
    assert [opener.sent(n)[3] for n in range(3)] == [
        {"event": "audio", "data": {"matched": True}}, {"event": "audio", "data": {"matched": False}}, {"event": "audio", "data": {}},
    ]


def test_audio_can_say_how_far_into_the_track_playback_is():
    opener = Opener()
    r = reporter(opener)
    r.audio(True, position=73.44)
    r.audio(True, position=None)
    r.audio(False, position=12.0)       # a position with no match means nothing: left out
    assert [opener.sent(n)[3]["data"] for n in range(3)] == [{"matched": True, "position": 73.4}, {"matched": True}, {"matched": False}]


def test_a_refused_or_failed_post_is_false_and_never_raises(caplog):
    refused = urllib.error.HTTPError("http://x", 401, "UNAUTHORIZED", {}, io.BytesIO(b'{"error": "missing or wrong token"}'))
    with caplog.at_level(logging.WARNING):
        assert reporter(Opener(raises=refused)).audio(True) is False
        assert reporter(Opener(raises=OSError("no route to host"))).track(Track("a", "b")) is False
        assert reporter(Opener(status=500)).audio(True) is False
    assert "401" in caplog.text and "missing or wrong token" in caplog.text and "no route to host" in caplog.text
    assert "t0ken" not in caplog.text


def test_the_same_failure_is_logged_once_until_a_post_works(caplog):
    opener = Opener(raises=OSError("no route to host"))
    r = reporter(opener)
    with caplog.at_level(logging.INFO):
        r.audio(True); r.audio(True); r.audio(True)
        assert caplog.text.count("no route to host") == 1
        opener.raises = None
        assert r.audio(True) is True
        assert "again" in caplog.text
        opener.raises = OSError("no route to host")
        r.audio(True)
    assert caplog.text.count("no route to host") == 2


def test_ping_checks_the_token_without_bringing_anything_forward():
    opener = Opener()
    assert reporter(opener).ping() is True
    assert opener.sent()[3] == {"event": "record-pi-check", "data": {}}


def test_audio_names_the_song_it_matched():
    opener = Opener()
    r = reporter(opener)
    r.audio(True, position=10.0, track=Track("So What", "Miles Davis"))
    r.audio(False, track=Track("So What", "Miles Davis"))       # no match names nothing
    assert [opener.sent(n)[3]["data"] for n in range(2)] == [
        {"matched": True, "title": "So What", "artist": "Miles Davis", "position": 10.0}, {"matched": False}]


def test_quiet_and_sound_go_to_now_playing():
    opener = Opener()
    r = reporter(opener)
    assert r.quiet(1.04) and r.sound(17.96) and r.sound()
    assert [opener.sent(n)[3] for n in range(3)] == [
        {"event": "quiet", "data": {"for": 1.0}}, {"event": "sound", "data": {"after": 18.0}}, {"event": "sound", "data": {}}]
    assert opener.sent()[0] == "http://10.0.0.2:8675/api/events/now-playing"

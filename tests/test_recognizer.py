import asyncio

import pytest

from record_pi.recognizers import make_recognizer
from record_pi.recognizers.base import RecognizerUnavailable, Track
from record_pi.recognizers.shazam import ShazamRecognizer, _shazam, parse

ANSWER = {
    "matches": [{"id": "1", "offset": 12.3}],
    "track": {
        "key": "5933917", "title": " So What ", "subtitle": "Miles Davis",
        "images": {"coverart": "https://is1.mzstatic.com/a/400x400cc.jpg", "coverarthq": "https://is1.mzstatic.com/a/800x800cc.jpg"},
        "sections": [
            {"type": "SONG", "metadata": [{"title": "Album", "text": "Kind of Blue"}, {"title": "Released", "text": "1959"}]},
            {"type": "LYRICS", "text": ["..."]},
        ],
    },
}


def test_a_match_becomes_title_artist_album_and_cover():
    assert parse(ANSWER) == Track("So What", "Miles Davis", "Kind of Blue", "https://is1.mzstatic.com/a/800x800cc.jpg", 12.3)


@pytest.mark.parametrize("matches", [None, [], "x", [7], [{}], [{"offset": "soon"}], [{"offset": -4}], [{"offset": True}], [{"offset": 90000}]])
def test_a_missing_or_odd_position_is_left_out(matches):
    track = parse({"matches": matches, "track": ANSWER["track"]})
    assert track.title == "So What" and track.offset is None


def test_the_position_is_where_in_the_track_the_sample_began():
    assert parse({"matches": [{"offset": 73}, {"offset": 5}], "track": ANSWER["track"]}).offset == 73.0


def test_the_smaller_cover_is_used_when_there_is_no_large_one():
    answer = {"track": dict(ANSWER["track"], images={"coverart": "https://x.example/a.jpg"})}
    assert parse(answer).art_url == "https://x.example/a.jpg"


@pytest.mark.parametrize("images", [None, {}, {"coverarthq": "http://plain.example/a.jpg"}, {"coverarthq": 5}, "x"])
def test_a_missing_or_unsafe_cover_is_left_out(images):
    assert parse({"track": dict(ANSWER["track"], images=images)}).art_url is None


@pytest.mark.parametrize("sections", [None, [], "x", [7, {"metadata": "x"}, {"metadata": [3, {"title": "Album"}, {"title": "Label", "text": "Columbia"}]}]])
def test_a_missing_album_is_left_out(sections):
    track = parse({"track": dict(ANSWER["track"], sections=sections)})
    assert track.album is None and track.title == "So What"


@pytest.mark.parametrize("answer", [
    {"matches": [], "tagid": "x"}, {}, {"track": None}, {"track": "x"},
    {"track": {"title": "", "subtitle": "Miles Davis"}}, {"track": {"title": "So What"}}, {"track": {"title": 5, "subtitle": 6}},
])
def test_no_match_or_a_track_without_title_and_artist_is_nothing(answer):
    assert parse(answer) is None


@pytest.mark.parametrize("answer", [None, [], "x", 5])
def test_an_answer_that_is_not_an_object_means_shazam_is_not_working(answer):
    with pytest.raises(RecognizerUnavailable):
        parse(answer)


class FakeShazam:
    """Stands in for shazamio.Shazam."""

    def __init__(self, answer=None, raises=None):
        self.answer, self.raises, self.heard = answer, raises, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def recognize(self, data):
        self.heard.append(data)
        if self.raises:
            raise self.raises
        return self.answer


def test_identify_hands_the_sample_to_shazam_and_reads_the_answer():
    fake = FakeShazam(ANSWER)
    track = ShazamRecognizer(client=lambda: fake).identify(b"RIFFwav")
    assert fake.heard == [b"RIFFwav"] and track.title == "So What"


def test_identify_returns_nothing_for_no_match():
    assert ShazamRecognizer(client=lambda: FakeShazam({"matches": []})).identify(b"x") is None


@pytest.mark.parametrize("error", [OSError("no route"), TimeoutError(), RuntimeError("HTTP 429"), ValueError("bad signature")])
def test_any_failure_means_unavailable_which_is_not_the_same_as_no_match(error):
    with pytest.raises(RecognizerUnavailable) as caught:
        ShazamRecognizer(client=lambda: FakeShazam(raises=error)).identify(b"x")
    assert type(error).__name__ in str(caught.value)


def test_a_recognizer_is_made_by_name():
    assert isinstance(make_recognizer("shazam"), ShazamRecognizer)
    with pytest.raises(ValueError, match="magic"):
        make_recognizer("magic")


def test_the_real_library_is_what_identify_uses_by_default():
    import shazamio
    assert isinstance(ShazamRecognizer()._client(), shazamio.Shazam)


def test_a_throttled_request_is_reported_at_once_not_retried_into_a_timeout():
    """shazamio retries a 429 up to 20 times by itself, which only ever showed up as our TimeoutError."""
    import time
    from aiohttp import web
    from shazamio.exceptions import RateLimited

    asked = []

    async def throttled(request):
        asked.append(request.method)
        return web.Response(status=429)

    async def go():
        app = web.Application()
        app.router.add_post("/", throttled)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = runner.addresses[0][1]
        try:
            async with _shazam() as shazam:
                began = time.monotonic()
                with pytest.raises(RateLimited):
                    await shazam.http_client.request("POST", f"http://127.0.0.1:{port}/", json={})
                return time.monotonic() - began
        finally:
            await runner.cleanup()

    took = asyncio.run(go())
    assert asked == ["POST"] and took < 2


def test_a_server_error_is_tried_again_a_little_but_well_inside_the_timeout():
    from record_pi.recognizers.shazam import TIMEOUT_SECONDS
    options = _shazam().http_client.retry_options
    assert 429 not in options.statuses and 503 in options.statuses
    waits = sum(options.get_timeout(attempt) for attempt in range(1, options.attempts + 1))
    assert options.attempts <= 3 and waits < TIMEOUT_SECONDS / 4

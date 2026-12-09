"""The listen loop, with every outside part faked."""
import pytest

from record_pi.capture import CaptureError
from record_pi.loop import PROBE_SECONDS, PROBE_WAIT_SECONDS, Listener
from record_pi.recognizers.base import RecognizerUnavailable, Track

from .helpers import wav

LOUD, QUIET = wav(0.05, 0.3), wav(0.05, 0.0)
SO_WHAT = Track("So What", "Miles Davis", "Kind of Blue", "https://x.example/a.jpg")
FREDDIE = Track("Freddie Freeloader", "Miles Davis", "Kind of Blue", None)


class Parts:
    """A receiver, sound card, recognizer and Foreground that do what the test says."""

    def __init__(self, confirm=1):
        self.on = True                # what the receiver says: True, False or None
        self.sound = LOUD             # what the sound card hears
        self.playing = SO_WHAT        # what Shazam answers: a Track, None, or an exception to raise
        self.accepts = True           # whether Foreground takes posts
        self.recorded, self.asked, self.posts, self.positions, self.named = [], 0, [], [], []
        self.real_time = 0            # 1 makes recording and asking take time on the clock
        self.now = 1000.0
        self.listener = Listener(receiver=self, capture=self, recognizer=self, reporter=self, sample_seconds=12,
                                 interval_seconds=30, silence_dbfs=-45.0, confirm_matches=confirm, clock=lambda: self.now)

    def selected(self):
        return self.on

    def record(self, seconds):
        self.recorded.append(seconds)
        self.now += seconds * self.real_time      # recording takes as long as it records
        if isinstance(self.sound, Exception):
            raise self.sound
        return self.sound

    def identify(self, sample):
        self.asked += 1
        self.now += 3 * self.real_time                # asking takes a few seconds
        if isinstance(self.playing, Exception):
            raise self.playing
        return self.playing

    def track(self, track):
        self.posts.append(("track", track.title) if self.accepts else ("track-failed", track.title))
        return self.accepts

    def audio(self, matched, position=None, track=None):
        self.posts.append(("audio", matched))
        self.positions.append(position)
        self.named.append(track.title if track else None)
        return self.accepts

    def passes(self, count):
        return [self.listener.step() for _ in range(count)]


def test_receiver_off_or_on_another_input_records_nothing():
    parts = Parts()
    parts.on = False
    assert parts.listener.step() == 30
    assert parts.recorded == [] and parts.posts == []


def test_a_receiver_that_cannot_be_reached_does_not_stop_listening():
    parts = Parts()
    parts.on = None
    parts.listener.step()
    assert parts.posts == [("track", "So What"), ("audio", True)]


def test_silence_is_checked_in_short_samples_and_posts_nothing():
    parts = Parts()
    parts.sound = QUIET
    assert parts.passes(3) == [PROBE_WAIT_SECONDS] * 3
    assert parts.recorded == [PROBE_SECONDS] * 3 and parts.asked == 0 and parts.posts == []


def test_sound_after_silence_starts_a_full_sample_in_the_same_pass():
    parts = Parts()
    parts.sound = QUIET
    parts.listener.step()
    parts.sound = LOUD
    wait = parts.listener.step()
    assert parts.recorded == [PROBE_SECONDS, PROBE_SECONDS, 12]
    assert parts.posts == [("track", "So What"), ("audio", True)] and wait == 0


def test_while_a_record_plays_each_pass_is_one_full_sample():
    parts = Parts()
    parts.passes(3)
    assert parts.recorded == [PROBE_SECONDS, 12, 12, 12]
    assert parts.posts == [("track", "So What"), ("audio", True), ("audio", True), ("audio", True)]


def test_the_first_track_after_silence_is_announced_on_the_first_match():
    parts = Parts()
    parts.listener.step()
    assert parts.posts == [("track", "So What"), ("audio", True)]


def test_a_track_that_is_showing_is_replaced_only_when_two_samples_in_a_row_agree():
    parts = Parts()
    parts.passes(2)                              # So What, heard twice: settled
    parts.playing = FREDDIE
    parts.listener.step()                        # heard once: not believed yet
    assert [post for post in parts.posts if post[0] == "track"] == [("track", "So What")]
    parts.listener.step()                        # heard again: believed
    parts.listener.step()
    assert [post for post in parts.posts if post[0] == "track"] == [("track", "So What"), ("track", "Freddie Freeloader")]
    assert parts.posts[-3:] == [("track", "Freddie Freeloader"), ("audio", True), ("audio", True)]


def test_one_wrong_match_in_the_middle_of_a_song_changes_nothing(caplog):
    import logging
    parts = Parts()
    parts.passes(2)
    with caplog.at_level(logging.INFO):
        for wrong in (Track("Amoureux solitaires", "Lio"), SO_WHAT, Track("One On One", "The Knocks"), SO_WHAT):
            parts.playing = wrong
            parts.listener.step()
    assert [post for post in parts.posts if post[0] == "track"] == [("track", "So What")]
    assert "Amoureux solitaires by Lio" in caplog.text and "once" in caplog.text


def test_two_different_wrong_matches_in_a_row_change_nothing():
    parts = Parts()
    parts.passes(2)
    for wrong in (Track("Amoureux solitaires", "Lio"), Track("One On One", "The Knocks"), SO_WHAT):
        parts.playing = wrong
        parts.listener.step()
    assert [post for post in parts.posts if post[0] == "track"] == [("track", "So What")]


def test_a_miss_between_two_matches_of_a_new_track_restarts_the_count():
    parts = Parts()
    parts.passes(2)
    for heard in (FREDDIE, None, FREDDIE):
        parts.playing = heard
        parts.listener.step()
    assert [post for post in parts.posts if post[0] == "track"] == [("track", "So What")]
    parts.listener.step()
    assert parts.posts[-2:] == [("track", "Freddie Freeloader"), ("audio", True)]


def test_a_first_track_heard_only_once_is_replaced_only_when_two_samples_in_a_row_agree():
    # A track heard once is not settled, but it is showing. Replacing it on one different answer let a
    # noisy run of matches flip the screen on every sample (right, wrong, wrong, right, wrong...).
    parts = Parts()
    parts.listener.step()                        # So What, heard once
    for wrong in (Track("Amoureux solitaires", "Lio"), Track("One On One", "The Knocks"), SO_WHAT,
                  Track("Wrong", "Nobody"), Track("Also wrong", "Nobody"), Track("Wrong again", "Nobody")):
        parts.playing = wrong
        parts.listener.step()
    assert [post for post in parts.posts if post[0] == "track"] == [("track", "So What")]


def test_a_wrong_first_guess_gives_way_when_two_samples_in_a_row_agree():
    parts = Parts()
    parts.playing = Track("Amoureux solitaires", "Lio")
    parts.listener.step()
    parts.playing = SO_WHAT
    assert parts.listener.step() == 0            # one sample disagrees: ask again at once
    assert [post for post in parts.posts if post[0] == "track"] == [("track", "Amoureux solitaires")]
    parts.listener.step()
    assert [post for post in parts.posts if post[0] == "track"] == [("track", "Amoureux solitaires"), ("track", "So What")]


def test_when_unsure_the_next_sample_is_taken_at_once():
    parts = Parts()
    assert parts.listener.step() == 0            # first track, heard once: check it straight away
    assert parts.listener.step() == 18           # heard twice: back to the usual pace
    parts.playing = FREDDIE
    assert parts.listener.step() == 0            # a different answer: ask again at once
    assert parts.listener.step() == 18           # confirmed by that second sample


def test_quick_samples_are_limited_so_a_muddle_cannot_flood_shazam():
    parts = Parts()
    parts.passes(2)
    waits = []
    for n in range(6):                           # a different wrong answer every time
        parts.playing = Track(f"Wrong {n}", "Nobody")
        waits.append(parts.listener.step())
    assert waits == [0, 0, 18, 18, 18, 18]
    parts.playing = SO_WHAT
    assert parts.listener.step() == 18
    parts.playing = FREDDIE
    assert parts.listener.step() == 0            # sure again in between, so quick samples are allowed again


def test_the_same_title_and_artist_in_other_letter_case_is_the_same_track():
    parts = Parts()
    parts.listener.step()
    parts.playing = Track("SO WHAT ", " miles davis", "Another pressing", None)
    parts.listener.step()
    assert [post for post in parts.posts if post[0] == "track"] == [("track", "So What")]


def test_no_match_reports_sound_that_was_not_recognized():
    parts = Parts()
    parts.playing = None
    parts.listener.step()
    assert parts.posts == [("audio", False)]


def test_a_full_sample_that_turns_out_silent_goes_back_to_short_checks():
    parts = Parts()
    parts.listener.step()
    parts.sound = QUIET
    assert parts.listener.step() == PROBE_WAIT_SECONDS
    parts.listener.step()
    assert parts.recorded == [PROBE_SECONDS, 12, 12, PROBE_SECONDS] and parts.posts == [("track", "So What"), ("audio", True)]


def test_after_silence_the_same_record_is_announced_again():
    parts = Parts()
    parts.listener.step()
    parts.sound = QUIET
    parts.listener.step()
    parts.sound = LOUD
    parts.listener.step()
    assert [post for post in parts.posts if post[0] == "track"] == [("track", "So What")] * 2


def test_a_track_foreground_did_not_accept_is_sent_again_next_pass():
    parts = Parts()
    parts.accepts = False
    parts.listener.step()
    parts.accepts = True
    parts.passes(2)
    assert parts.posts == [("track-failed", "So What"), ("audio", True), ("track", "So What"), ("audio", True), ("audio", True)]


def test_shazam_out_of_reach_reports_sound_without_a_miss_and_waits_longer_each_time():
    parts = Parts()
    parts.playing = RecognizerUnavailable("no route")
    parts.listener.step()                       # asked, failed: next ask no sooner than 30 s on
    assert parts.asked == 1 and parts.posts == [("audio", None)]
    parts.now += 20
    parts.listener.step()                       # too soon: not asked
    assert parts.asked == 1 and parts.posts[-1] == ("audio", None)
    parts.now += 15
    parts.listener.step()                       # asked again, failed again: now 60 s
    assert parts.asked == 2
    parts.now += 45
    parts.listener.step()
    assert parts.asked == 2
    parts.now += 20
    parts.playing = SO_WHAT
    parts.listener.step()                       # back: asked, and the wait is forgotten
    assert parts.asked == 3 and parts.posts[-2:] == [("track", "So What"), ("audio", True)]
    parts.playing = RecognizerUnavailable("again")
    parts.listener.step()
    parts.now += 31
    parts.listener.step()
    assert parts.asked == 5


def test_the_wait_for_shazam_stops_growing_at_five_minutes():
    parts = Parts()
    parts.playing = RecognizerUnavailable("down")
    for _ in range(12):
        parts.listener.step()
        parts.now += 4000
    assert parts.listener.retry_wait == 300


def test_confirm_matches_two_announces_on_the_second_agreeing_sample():
    parts = Parts(confirm=2)
    parts.listener.step()
    assert parts.posts == [("audio", True)]
    parts.playing = FREDDIE                     # a different answer: start counting again
    parts.listener.step()
    parts.listener.step()
    assert parts.posts == [("audio", True), ("audio", True), ("track", "Freddie Freeloader"), ("audio", True)]


def test_a_miss_between_two_matches_restarts_the_count():
    parts = Parts(confirm=2)
    parts.listener.step()
    parts.playing = None
    parts.listener.step()
    parts.playing = SO_WHAT
    parts.listener.step()
    assert not [post for post in parts.posts if post[0] == "track"]
    parts.listener.step()
    assert parts.posts[-2:] == [("track", "So What"), ("audio", True)]


def test_a_recording_failure_waits_and_tries_again_without_crashing():
    parts = Parts()
    parts.sound = CaptureError("device busy")
    assert parts.listener.step() == 30
    parts.sound = LOUD
    parts.listener.step()
    assert parts.posts == [("track", "So What"), ("audio", True)]


def test_a_sample_that_cannot_be_measured_is_treated_like_a_recording_failure():
    parts = Parts()
    parts.sound = b"not a wav"
    assert parts.listener.step() == 30 and parts.posts == []


def test_a_surprise_from_any_part_is_logged_and_the_loop_goes_on(caplog):
    parts = Parts()
    parts.playing = KeyError("surprise")
    assert parts.listener.step() == 30
    parts.playing = SO_WHAT
    parts.listener.step()
    assert parts.posts[-1] == ("audio", True) and "surprise" in caplog.text


def test_run_sleeps_what_each_pass_asks_and_stops_when_told():
    parts = Parts()
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        if len(slept) == 3:
            parts.listener.stop()

    parts.listener.run(sleep=sleep)
    assert slept == [0, 18, 18]


# ---- position in the track, for lyrics ----

AT_73 = Track("So What", "Miles Davis", "Kind of Blue", None, 73.0)


def test_the_position_sent_is_where_the_track_is_by_the_time_it_is_posted():
    parts = Parts()
    parts.playing = AT_73
    parts.real_time = 1
    parts.listener.step()
    # The sample began 73 s in; recording took 12 s and asking 3 s, so the track is now 88 s in.
    assert parts.posts == [("track", "So What"), ("audio", True)] and parts.positions == [88.0]


def test_no_position_is_sent_when_shazam_gave_none_or_there_was_no_match():
    parts = Parts()
    parts.listener.step()
    parts.playing = None
    parts.listener.step()
    assert parts.positions == [None, None]


def test_every_match_is_reported_with_its_title_and_position_announced_or_not():
    # Foreground may be showing a song it guessed is next on the side; it needs every match, named, to confirm
    # or correct the guess, before record-pi itself is sure enough to announce it.
    parts = Parts(confirm=2)
    parts.playing = AT_73
    parts.listener.step()                    # first sample: not announced yet
    parts.listener.step()                    # second: announced
    assert parts.positions == [73.0, 73.0] and parts.named == ["So What", "So What"]
    assert parts.posts.count(("track", "So What")) == 1
    parts.accepts = False
    parts.playing = Track("Freddie Freeloader", "Miles Davis", None, None, 10.0)
    parts.listener.step()                    # heard once
    parts.listener.step()                    # heard twice, but Foreground refused the new track
    assert parts.positions[-2:] == [10.0, 10.0] and parts.named[-2:] == ["Freddie Freeloader"] * 2


def test_no_match_and_no_answer_name_nothing():
    parts = Parts()
    parts.playing = None
    parts.listener.step()
    parts.playing = RecognizerUnavailable("down")
    parts.listener.step()
    assert parts.named == [None, None]

"""The quiet between songs, watched 50 ms at a time and told to now-playing."""
import struct

from record_pi.quiet import QuietWatch, level

CHUNK = 0.05                    # seconds in a chunk, as the stream reads them
RATE = 44100


def chunk(amplitude):
    """50 ms of 16-bit stereo at a steady level: amplitude is a fraction of full scale."""
    value = int(amplitude * 32767)
    count = int(CHUNK * RATE)
    return struct.pack(f"<{count * 2}h", *([value, -value] * count))


LOUD, GROOVE = chunk(0.1), chunk(0.002)      # about -20 dBFS and -54 dBFS, as measured on a real turntable


class Reporter:
    def __init__(self):
        self.posts = []

    def quiet(self, seconds):
        self.posts.append(("quiet", seconds))
        return True

    def sound(self, after=None):
        self.posts.append(("sound", after))
        return True


def watch():
    reporter = Reporter()
    return QuietWatch(reporter, -33.0, start_sender=False), reporter


def play(w, piece, seconds):
    for _ in range(round(seconds / CHUNK)):
        w.feed(piece)


def drain(w, reporter):
    while (post := w.take()) is not None:
        w.send(post)
    return reporter.posts


def test_level_reads_like_record_pi_levels():
    assert -21 < level(LOUD) < -19 and -55 < level(GROOVE) < -53 and level(chunk(0)) == -120.0


def test_a_gap_between_songs_is_reported_as_quiet_then_sound_after_it():
    w, reporter = watch()
    play(w, LOUD, 3)
    play(w, GROOVE, 18)
    play(w, LOUD, 1)
    assert drain(w, reporter) == [("sound", None), ("quiet", 1.0), ("sound", 18.0)]


def test_a_short_dip_is_not_quiet_and_a_click_is_not_sound():
    w, reporter = watch()
    play(w, LOUD, 1)
    play(w, GROOVE, 0.5)         # a pause inside a song
    play(w, LOUD, 1)
    play(w, GROOVE, 3)
    play(w, LOUD, 0.1)           # a click in the groove
    play(w, GROOVE, 2)
    assert drain(w, reporter) == [("sound", None), ("quiet", 1.0)]


def test_quiet_from_the_start_is_reported_once():
    w, reporter = watch()
    play(w, GROOVE, 10)
    assert drain(w, reporter) == [("quiet", 1.0)]


def test_posts_wait_in_order_and_the_oldest_go_when_too_many_wait():
    w, reporter = watch()
    for _ in range(30):
        play(w, LOUD, 0.5)
        play(w, GROOVE, 1.5)
    posts = drain(w, reporter)
    assert len(posts) == 20 and posts[-1][0] == "quiet"

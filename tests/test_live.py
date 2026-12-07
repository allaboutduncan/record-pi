"""The live sound: frames of the turntable's audio, posted to Foreground's visualizer."""
import base64
import math
import struct

from record_pi.live import FRAMES_PER_SECOND, STEP_BYTES, WINDOW, LiveAudio, frame
from record_pi.reporter import Reporter


def stereo(seconds, left, right=None, rate=44100):
    """16-bit stereo PCM; left and right are functions of the sample index giving -1..1."""
    right = right or left
    values = []
    for n in range(int(seconds * rate)):
        values += [int(left(n) * 32767), int(right(n) * 32767)]
    return struct.pack(f"<{len(values)}h", *values)


def points(text):
    return [b - 256 if b > 127 else b for b in base64.b64decode(text)]


def test_a_frame_is_128_points_a_channel_and_a_treble_figure():
    data, level = frame(stereo(WINDOW / 44100, lambda n: 0.5, lambda n: -0.25))
    assert len(points(data["l"])) == 128 and len(points(data["r"])) == 128
    assert set(points(data["l"])) == {64} and set(points(data["r"])) == {-32}
    assert data["hi"] == 0 and -19 < level < -17      # the level is of left and right mixed: 0.125


def test_bass_keeps_its_shape_and_treble_shows_in_hi():
    bass, _ = frame(stereo(WINDOW / 44100, lambda n: 0.8 * math.sin(2 * math.pi * 60 * n / 44100)))
    treble, _ = frame(stereo(WINDOW / 44100, lambda n: 0.8 * math.sin(2 * math.pi * 9000 * n / 44100)))
    assert max(points(bass["l"])) > 60 and bass["hi"] < 0.02
    assert max(abs(p) for p in points(treble["l"])) < 40 and treble["hi"] > 0.5


def test_silence_level_is_the_floor():
    assert frame(bytes(WINDOW * 4))[1] == -120.0


class Sent:
    def __init__(self, ok=True):
        self.batches, self.ok = [], ok

    def live(self, batch):
        self.batches.append(batch)
        return self.ok


def feed(live, pcm, chunk=4410):
    for start in range(0, len(pcm), chunk):
        live.feed(pcm[start:start + chunk])


def loud(seconds):
    return stereo(seconds, lambda n: 0.5 * math.sin(2 * math.pi * 110 * n / 44100))


def test_twenty_frames_a_second_go_out_two_at_a_time():
    now = {"t": 0.0}
    live = LiveAudio(Sent(), -45, clock=lambda: now["t"], start_sender=False)
    batches = []
    for step in range(FRAMES_PER_SECOND):
        now["t"] = step / FRAMES_PER_SECOND
        live.feed(loud(STEP_BYTES / 4 / 44100) if step else loud(0.1))
        batch = live.take()
        if batch:
            batches.append(batch)
    assert batches and all(b["rate"] == 20 and len(b["frames"]) == 2 for b in batches)
    assert {"l", "r", "hi"} == set(batches[0]["frames"][0])
    assert 8 <= len(batches) <= 11


def test_nothing_is_sent_for_silence_but_a_tail_follows_the_sound():
    now = {"t": 0.0}
    live = LiveAudio(Sent(), -45, clock=lambda: now["t"], start_sender=False)
    feed(live, bytes(44100 * 4))                       # a second of silence
    assert live.take() is None
    feed(live, loud(0.2))
    assert live.take() is not None
    now["t"] = 1.0
    feed(live, bytes(4410 * 4))                        # quiet, but within the tail
    assert live.take() is not None
    now["t"] = 3.5
    feed(live, bytes(4410 * 4))
    assert live.take() is None


def test_only_the_newest_batch_waits():
    now = {"t": 0.0}
    live = LiveAudio(Sent(), -45, clock=lambda: now["t"], start_sender=False)
    feed(live, loud(0.5))
    assert live.take() is not None and live.take() is None


def test_a_failed_post_waits_five_seconds_before_the_next():
    now = {"t": 0.0}
    sent = Sent(ok=False)
    live = LiveAudio(sent, -45, clock=lambda: now["t"], start_sender=False)
    batch = {"rate": 20, "frames": []}
    assert live.send(batch) is False and live.send(batch) is False and len(sent.batches) == 1
    now["t"] = 5.1
    sent.ok = True
    assert live.send(batch) is True and live.posted == 1


def test_posted_as_a_levels_event_on_the_visualizer():
    import io
    import json
    seen = []

    def opener(request, timeout=None):
        seen.append((request, timeout))
        response = io.BytesIO(b"{}")
        response.status = 202
        return response

    reporter = Reporter("http://10.0.0.2:8675", "t0ken", opener=opener, widget="visualizer", timeout=1)
    assert reporter.live({"rate": 20, "frames": [{"l": "AA==", "r": "AA==", "hi": 0.1}]})
    request, timeout = seen[0]
    assert request.full_url == "http://10.0.0.2:8675/api/events/visualizer" and timeout == 1
    assert json.loads(request.data) == {"event": "levels", "data": {"rate": 20, "frames": [{"l": "AA==", "r": "AA==", "hi": 0.1}]}}

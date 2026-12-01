import pytest

from record_pi.levels import FLOOR_DBFS, LevelError, dbfs

from .helpers import wav


def test_digital_silence_reads_as_the_floor():
    assert dbfs(wav(0.2, 0.0)) == FLOOR_DBFS == -120.0


def test_a_full_scale_sine_reads_about_minus_three():
    assert dbfs(wav(0.5, 1.0)) == pytest.approx(-3.01, abs=0.05)


def test_a_tenth_of_full_scale_is_twenty_decibels_lower():
    assert dbfs(wav(0.5, 0.1)) == pytest.approx(-23.01, abs=0.1)


def test_stereo_and_mono_agree():
    assert dbfs(wav(0.3, 0.25, channels=1)) == pytest.approx(dbfs(wav(0.3, 0.25, channels=2)), abs=0.01)


def test_arecord_streams_with_a_wrong_length_in_the_header_still_read():
    sample = bytearray(wav(0.3, 0.5))
    sample[4:8] = (0x7FFFFFFF).to_bytes(4, "little")       # arecord writes these when it streams to a pipe
    sample[40:44] = (0x7FFFFFFF).to_bytes(4, "little")
    assert dbfs(bytes(sample)) == pytest.approx(-9.03, abs=0.1)


@pytest.mark.parametrize("data", [b"", b"not a wav file at all", wav(0.0, 0.5)])
def test_an_empty_or_damaged_sample_is_a_named_error(data):
    with pytest.raises(LevelError):
        dbfs(data)


def test_eight_bit_audio_is_refused():
    import io
    import wave
    out = io.BytesIO()
    with wave.open(out, "wb") as writer:
        writer.setnchannels(1); writer.setsampwidth(1); writer.setframerate(8000); writer.writeframes(b"\x80" * 800)
    with pytest.raises(LevelError, match="16-bit"):
        dbfs(out.getvalue())

"""How loud a WAV sample is, in dBFS: 0 is the loudest a file can hold, silence is far below."""
import array
import io
import math
import sys
import wave

FLOOR_DBFS = -120.0
FULL_SCALE = 32768.0


class LevelError(Exception):
    """The sample cannot be measured."""


def dbfs(wav_bytes: bytes) -> float:
    """RMS level of 16-bit WAV audio over all channels. Never below FLOOR_DBFS."""
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as reader:
            width = reader.getsampwidth()
            frames = reader.readframes(reader.getnframes())
    except (wave.Error, EOFError, ValueError) as exc:
        raise LevelError(f"not a WAV sample: {exc}") from None
    if width != 2:
        raise LevelError("only 16-bit audio can be measured")
    samples = array.array("h")
    samples.frombytes(frames[: len(frames) - len(frames) % 2])
    if sys.byteorder == "big":
        samples.byteswap()
    if not samples:
        raise LevelError("the sample holds no audio")
    mean_square = sum(value * value for value in samples) / len(samples)
    if mean_square <= 0:
        return FLOOR_DBFS
    return max(FLOOR_DBFS, 10 * math.log10(mean_square / (FULL_SCALE * FULL_SCALE)))

"""Things several tests need: WAV samples made in memory."""
import io
import math
import struct
import wave


def wav(seconds=1.0, amplitude=0.0, channels=2, rate=44100, frequency=440.0) -> bytes:
    """A sine wave. amplitude is a fraction of full scale; 0 is digital silence."""
    frames = int(seconds * rate)
    samples = []
    for n in range(frames):
        value = int(round(amplitude * 32767 * math.sin(2 * math.pi * frequency * n / rate)))
        samples.extend([value] * channels)
    out = io.BytesIO()
    with wave.open(out, "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return out.getvalue()

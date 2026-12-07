"""Record a few seconds from an ALSA device by running arecord."""
import subprocess

RATE = 44100
CHANNELS = 2
EXTRA_SECONDS = 10  # how long past the recording arecord may take before it is given up on


class CaptureError(Exception):
    """A recording could not be made."""


def explain(reason: str) -> str:
    """arecord's last line, with what to do when the device is busy."""
    if "busy" in reason.lower():  # one program at a time can record from a device
        reason += (". Something else is recording from it, most likely the record-pi service: "
                   "sudo systemctl stop record-pi, and start it again afterwards")
    return reason


class Capture:
    def __init__(self, device: str, runner=subprocess.run):
        self.device = device
        self._run = runner

    def record(self, seconds: int) -> bytes:
        """Record `seconds` of 16-bit stereo audio and return it as WAV bytes."""
        if isinstance(seconds, bool) or not isinstance(seconds, int) or seconds < 1:
            raise ValueError("seconds must be a whole number above zero")
        command = ["arecord", "-q", "-D", self.device, "-f", "S16_LE", "-r", str(RATE), "-c", str(CHANNELS),
                   "-d", str(seconds), "-t", "wav", "-"]
        try:
            done = self._run(command, capture_output=True, timeout=seconds + EXTRA_SECONDS)
        except FileNotFoundError:
            raise CaptureError("arecord is not installed (sudo apt install alsa-utils)") from None
        except subprocess.TimeoutExpired:
            raise CaptureError(f"recording from {self.device} did not finish") from None
        except OSError as exc:
            raise CaptureError(f"arecord could not be run: {exc}") from None
        if done.returncode != 0:
            said = (done.stderr or b"").decode("utf-8", "replace").strip().splitlines()
            reason = explain(said[-1]) if said else "no reason given"
            raise CaptureError(f"recording from {self.device} failed: {reason}")
        if not done.stdout:
            raise CaptureError(f"recording from {self.device} returned no audio")
        return done.stdout

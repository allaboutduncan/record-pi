"""Ask a Yamaha MusicCast receiver whether it is on and set to the turntable's input."""
import json
import urllib.request

TIMEOUT_SECONDS = 4


class Receiver:
    def __init__(self, address: str, zone: str, wanted_input: str, opener=urllib.request.urlopen):
        self.address = address.strip()
        self.zone = zone.strip()
        self.wanted_input = wanted_input.strip().lower()
        self._open = opener

    @property
    def url(self) -> str:
        return f"http://{self.address}/YamahaExtendedControl/v1/{self.zone}/getStatus"

    def status(self) -> dict | None:
        """The receiver's own answer, or None when it cannot be reached or makes no sense."""
        try:
            with self._open(self.url, timeout=TIMEOUT_SECONDS) as response:
                answer = json.loads(response.read().decode("utf-8"))
        except Exception:  # unreachable, asleep, not a MusicCast device
            return None
        if not isinstance(answer, dict) or answer.get("response_code") != 0:
            return None
        if not isinstance(answer.get("power"), str) or not isinstance(answer.get("input"), str):
            return None
        return answer

    def selected(self) -> bool | None:
        """True: on and on the input. False: off or elsewhere. None: could not tell.

        With no address there is nothing to ask, so the answer is always True.
        """
        if not self.address:
            return True
        answer = self.status()
        if answer is None:
            return None
        return answer["power"].lower() == "on" and answer["input"].strip().lower() == self.wanted_input

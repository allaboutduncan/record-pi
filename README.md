# record-pi

A small service for a Raspberry Pi that listens to a turntable, asks Shazam what is playing, and tells [Foreground](https://github.com/allaboutduncan/foreground), which shows the track on an always-on screen.

```
Turntable → phono preamp → RCA Y-splitters → receiver (as before)
                                  └→ USB audio dongle → Pi (record-pi) → Foreground → TV
                                                              ↕
                                                           Shazam
```

Every 30 seconds while a record plays, record-pi records 12 seconds, identifies it, and posts the result to Foreground's `now-playing` widget. Foreground does the rest: it shows the track, keeps the history, and sends the record view back to the grid after 5 minutes of silence.

## What you need

- A Raspberry Pi with Wi-Fi, running **Raspberry Pi OS Lite (64-bit)**. Built for a Pi Zero 2 W.
- A USB audio input (any RCA-to-USB capture dongle) fed with **line level** audio: after the phono preamp, not straight from the turntable. A micro-USB OTG adapter if the Pi is a Zero.
- RCA Y-splitters, so the receiver still gets the signal.
- A running Foreground with `EVENT_TOKEN` set and the `now-playing` widget placed.
- Optional: a Yamaha MusicCast receiver. record-pi can then stay quiet unless the receiver is on and set to the turntable's input.

## Install

On the Pi:

```bash
sudo apt-get install -y git
git clone https://github.com/allaboutduncan/record-pi.git
cd record-pi
sudo bash deploy/install.sh
```

The installer adds `alsa-utils`, puts the program in `/opt/record-pi`, copies the example configuration to `/etc/record-pi/config.yaml` and enables the service. It does not start it. Installing the Python packages takes several minutes on a Zero 2 W. Run it again after `git pull` to upgrade; it keeps your configuration.

## Set up

1. **Find the dongle.** `arecord -l` lists capture devices. `card 1, device 0` is `plughw:1,0`.
2. **Edit the configuration.** `sudo nano /etc/record-pi/config.yaml`

   | Setting | Meaning |
   | --- | --- |
   | `foreground.url` | Where Foreground is reached from the Pi, such as `http://192.168.1.10:8080` |
   | `foreground.token` | Foreground's `EVENT_TOKEN` |
   | `receiver.address` | The Yamaha receiver's IP address. Leave empty to skip the receiver check. |
   | `receiver.zone` | `main` unless the turntable plays in another zone |
   | `receiver.input` | The input the turntable is on, as the receiver names it: `av4`, `audio1`, `phono` |
   | `audio.device` | The dongle, from step 1 |
   | `audio.sample_seconds` | Length of each sample. Shazam fingerprints 12 seconds. |
   | `audio.interval_seconds` | How often a sample starts while a record plays. Default 30. |
   | `audio.silence_dbfs` | Anything quieter is silence. Set in step 3. |
   | `recognizer.confirm_matches` | How many samples in a row must agree before the first track after silence is announced. 1 is the first match; 2 is slower to start but never shows a wrong first guess. Replacing a track that is already showing always takes two. |

3. **Pick the silence threshold.** `sudo record-pi levels` prints the loudness once a second. Note the number with the needle up, then in the lead-in groove, then in a quiet passage of music. Set `silence_dbfs` between the first two. If music reads below about -40, raise the dongle's input level with `alsamixer`.
4. **Check every part.** `sudo record-pi check` records one sample and tries the receiver, Shazam and Foreground. Every line should start with `ok` (or `skip` for a receiver you did not set).
5. **Start it.** `sudo systemctl start record-pi`, then `journalctl -u record-pi -f` to watch.

Only one program can record from the dongle at a time, so `levels`, `check` and `once` need the service stopped first: `sudo systemctl stop record-pi`, and `start` it again afterwards.

`sudo record-pi once --save sample.wav` records one sample, prints what Shazam makes of it (including how far into the track it was), and saves it so you can listen for hum or clipping. It tells Foreground nothing.

## How it decides

1. If the receiver says it is off or on another input, do nothing. If the receiver cannot be reached, carry on.
2. While silent, listen for 2 seconds every 5. When there is sound, record a full sample at once.
3. Ask Shazam. A new track is posted as `track`; every sample with sound is posted as `audio`.
   - The first match after silence is announced at once.
   - Shazam names a wrong track now and then. Once a track has been heard in two samples in a row, it is only replaced when two samples in a row agree on a different one, so a single wrong answer mid-song changes nothing.
   - Whenever record-pi is unsure (a first match not yet backed up, or a different answer waiting for a second), it takes the next sample straight away instead of waiting, at most twice in a row. A real track change is therefore announced about 15 seconds after it is first heard.
4. A sample below the threshold goes back to step 2. The next record is announced again even if it is the same one.

If Shazam cannot be reached or refuses, record-pi keeps telling Foreground there is sound, without counting it as a miss, and waits longer before asking again: 30 seconds, doubling to 5 minutes. If Foreground cannot be reached, the track is sent again on the next pass.

### Events sent to Foreground

All go to `POST <foreground.url>/api/events/now-playing` with `Authorization: Bearer <token>`.

| Body | When |
| --- | --- |
| `{"event":"track","data":{"title","artist","album","art_url"}}` | The recognized track changed |
| `{"event":"audio","data":{"matched":true,"position":88.0}}` | A sample had sound and was recognized. `position` is how many seconds into the track playback is at the moment of posting; Foreground uses it to follow lyrics. It is left out when Shazam gives none. |
| `{"event":"audio","data":{"matched":false}}` | A sample had sound and was not recognized |
| `{"event":"audio","data":{}}` | A sample had sound and Shazam could not be asked |

## Things to know

- **Shazam is reached through [ShazamIO](https://github.com/shazamio/ShazamIO), which uses Shazam's unofficial API.** It can change or throttle without notice. Recognizers sit behind one small interface (`record_pi/recognizers/base.py`); a service with an official API would be one more file there and a new `recognizer.name`.
- The receiver check needs the receiver's **network standby** on, or it stops answering when it is off. An unreachable receiver is treated as "carry on", so the silence threshold still decides.
- Whatever plays on the turntable's input is identified, record or not.

## Development

```bash
pip install -e ".[dev]"
pytest
```

The tests need no Pi, receiver, sound card or network: every outside part is handed to the code that uses it and replaced with a fake.

| File | Responsibility |
| --- | --- |
| `record_pi/config.py` | Read and check `config.yaml`; report every problem at once |
| `record_pi/levels.py` | Loudness of a WAV sample in dBFS |
| `record_pi/capture.py` | Record from an ALSA device with `arecord` |
| `record_pi/receiver.py` | Ask a Yamaha MusicCast receiver for power and input |
| `record_pi/recognizers/` | The `Recognizer` interface and the Shazam adapter |
| `record_pi/reporter.py` | Post events to Foreground |
| `record_pi/loop.py` | The listen loop |
| `record_pi/cli.py` | `record-pi run`, `check`, `once`, `levels` |
| `deploy/` | The systemd unit and the installer |

## Not yet verified on real hardware

Written and tested against fakes and against a local Foreground. Still to be confirmed on a Pi: recording through `arecord` from a real dongle, the Yamaha status answer and its input names, Shazam's live answers and how it treats a request every 30 seconds, and how long a pass takes on a Zero 2 W.

## License

MIT

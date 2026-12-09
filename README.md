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

- A Raspberry Pi with Wi-Fi, running **Raspberry Pi OS Lite (64-bit)**. Built for a Pi Zero 2 W. A Pi 4 can also [show Foreground on the TV](#show-foreground-on-the-tv) over HDMI.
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
   - Shazam names a wrong track now and then. A track that is showing, even one heard only once, is only replaced when two samples in a row agree on a different one, so scattered wrong answers mid-song change nothing. A wrong first guess is therefore corrected after two samples, about 25 seconds.
   - Whenever record-pi is unsure (a first match not yet backed up, or a different answer waiting for a second), it takes the next sample straight away instead of waiting, at most twice in a row. A real track change is therefore announced about 15 seconds after it is first heard.
4. A sample below the threshold goes back to step 2. The next record is announced again even if it is the same one.

If Shazam cannot be reached or refuses, record-pi keeps telling Foreground there is sound, without counting it as a miss, and waits longer before asking again: 30 seconds, doubling to 5 minutes. If Foreground cannot be reached, the track is sent again on the next pass.

### The live sound, for Foreground's visualizer

The service keeps one `arecord` running for as long as it runs, and splits what it hears: the samples above are taken from it, and the same sound goes live to Foreground's `visualizer` widget, so its MilkDrop patterns move with the record. Only one program can record from the dongle, so this is the only way both can hear it.

- Twenty times a second it takes the newest 1024 samples (23 ms, what MilkDrop looks at for each frame): each channel's waveform averaged down to 128 points, which keeps the bass and middle, and one figure for how much treble there is, which Foreground adds back as noise.
- Every 100 ms the new frames are posted as one `levels` event, about 1 KB, on a thread of their own, so a slow answer never holds up listening. Nothing is sent while the turntable is silent (after a 2-second tail). If Foreground does not answer, it waits 5 seconds before trying again.
- Turn it off with `foreground.live_audio: false`. The visualizer then falls back to its own made-up beat.
- The sound reaches the screen about 0.1 to 0.2 seconds late: close enough to look in time.

### The quiet between songs

The same stream is watched for quiet, 50 ms at a time, because the listen loop judges a whole 12-second sample and cannot hear the few seconds of quiet groove between two songs. When the sound stays under `silence_dbfs` for a second, record-pi posts `quiet`; when it comes back (for at least 0.2 seconds, so a click in the groove does not count), it posts `sound` with how long it was quiet. Foreground uses these to move on to the next song on the side the moment it starts, before Shazam has named it, and to stop guessing while the needle is up. record-pi only reports what it hears; the guessing is Foreground's.

On one record tested, the groove between two songs read about -54 dBFS against music at -20, with a fade-out that kept the level under -33 for about 18 seconds in all.

While the service runs it holds the dongle, so stop it before `record-pi check`, `once` or `levels`, as before.

### Events sent to Foreground

All go to `POST <foreground.url>/api/events/now-playing` with `Authorization: Bearer <token>`.

| Body | When |
| --- | --- |
| `{"event":"track","data":{"title","artist","album","art_url"}}` | The recognized track changed |
| `{"event":"audio","data":{"matched":true,"title":"So What","artist":"Miles Davis","position":88.0}}` | A sample had sound and was recognized. `title` and `artist` are what it matched, whether or not that track has been announced yet: Foreground may be showing a song it guessed, and checks it against every match. `position` is how many seconds into that song playback is at the moment of posting; Foreground uses it to follow lyrics. It is left out when Shazam gives none. Needs a Foreground that reads `title` here (from December 2026); an older one would lay a new song's position on the song before for a sample or two. |
| `{"event":"audio","data":{"matched":false}}` | A sample had sound and was not recognized |
| `{"event":"audio","data":{}}` | A sample had sound and Shazam could not be asked |
| `{"event":"quiet","data":{"for":1.0}}` | The sound has stayed under the silence threshold for a second |
| `{"event":"sound","data":{"after":18.0}}` | The sound is back after that many seconds of quiet. No `after` the first time sound is heard. |

The live sound goes to `POST <foreground.url>/api/events/visualizer` instead: `{"event":"levels","data":{"rate":20,"frames":[{"l":"<base64>","r":"<base64>","hi":0.12}, ...]}}`. `l` and `r` are 128 signed bytes each (full scale is 127), `hi` is from 0 to 1. Foregrounds without the visualizer answer 404, which is logged once and retried every 5 seconds.

## Show Foreground on the TV

A Pi with enough power (a Pi 4 or 5; a Zero 2 W is too small for Chromium) can also be the screen: plugged into the TV by HDMI, it boots straight into Foreground, full screen, with nobody touching it. It is separate from record-pi itself, so it works with or without a turntable.

From the record-pi checkout (not the foreground one):

```bash
cd ~/record-pi
sudo bash deploy/kiosk.sh http://192.168.1.10:8080
```

Give the address of the Foreground display page as the Pi reaches it: the machine running Foreground and its port, or `http://localhost:8080` when Foreground runs on this Pi.

The script installs [cage](https://github.com/cage-kiosk/cage) (a compositor that shows one program full screen) and Chromium, adds a `kiosk` user, and enables `foreground-kiosk.service`, which runs Chromium in kiosk mode on the first console in place of its login prompt. That gives you:

- **Boots into Foreground.** The Pi starts the screen at every boot, with no desktop and no sign-in.
- **Recovers by itself.** If Chromium crashes or is closed, the service starts it again within 5 seconds. If Foreground is not answering yet (after a power cut both come up together), the screen stays black and tries every 5 seconds instead of showing an error page. Once the page is open, Foreground reconnects by itself after a server restart.
- **Never blanks.** There is no screen saver in cage, and `consoleblank=0` is added to `cmdline.txt` for the console.
- **No pointer.** The kiosk user's cursor theme is invisible (`deploy/blank-cursor.py` writes it to `/home/kiosk/.icons/default`), so no arrow shows even when something the Pi takes for a mouse is plugged in, before the page loads, or over a page that does not hide it. An existing screen picks this up when you run `sudo bash deploy/kiosk.sh` again.

To show a different address, run the script again with it. Run it with no address after `git pull` to upgrade and keep the one you set. `journalctl -u foreground-kiosk -f` shows what the screen is doing, and `sudo systemctl restart foreground-kiosk` reloads it.

### From a blank SD card (Pi 4, no keyboard)

1. **Write the card.** In [Raspberry Pi Imager](https://www.raspberrypi.com/software/) choose Raspberry Pi 4, then **Raspberry Pi OS (other) → Raspberry Pi OS Lite (64-bit)**. When it offers OS customisation, set a hostname (`record-pi`), a user name and password, your Wi-Fi (or skip it and plug in Ethernet), your time zone, and turn on **SSH**.
2. **Plug it in.** HDMI to the TV (the port next to the USB-C power socket, HDMI 0), the USB audio dongle into a USB port, then power. The first boot takes a couple of minutes.
3. **Connect from your computer.** `ssh <user>@record-pi.local` (or the Pi's IP address from your router).
4. **Update and fetch.**
   ```bash
   sudo apt-get update && sudo apt-get full-upgrade -y
   sudo apt-get install -y git
   git clone https://github.com/allaboutduncan/record-pi.git
   ```
   This puts record-pi in `~/record-pi`. Its scripts, `deploy/install.sh` and `deploy/kiosk.sh`, are run from there.
5. **Run Foreground on the Pi.** Skip this if Foreground runs on another machine. Docker adds little on top of Foreground itself (the container is an ordinary process; the daemon takes a few tens of MB), and Foreground's image builds on the Pi as it is.
   ```bash
   curl -fsSL https://get.docker.com | sudo sh
   sudo usermod -aG docker $USER && exit
   ```
   Connect again with `ssh` so the group takes effect, then:
   ```bash
   git clone https://github.com/allaboutduncan/foreground.git
   cd foreground
   nano docker-compose.yml        # set EVENT_TOKEN and TZ (for example America/Chicago)
   docker compose up -d --build   # a few minutes the first time
   cd ~/record-pi
   ```
   The container starts at every boot by itself (`restart: unless-stopped`). Set up widgets from your phone or computer at `http://record-pi.local:8080/settings`, and place `now-playing`.
6. **Install record-pi:** `cd ~/record-pi && sudo bash deploy/install.sh`, then set it up as in [Install](#install) and [Set up](#set-up). With Foreground on the Pi, `foreground.url` is `http://localhost:8080` and `foreground.token` is the `EVENT_TOKEN` you set. On a Pi 4 the HDMI and headphone outputs take the first sound card numbers, so the dongle is often card 2 or 3. `arecord -L` lists names that do not move when other cards come and go; use one such as `plughw:CARD=Device,DEV=0` for `audio.device`.
7. **Start the screen.** `cd ~/record-pi && sudo bash deploy/kiosk.sh http://localhost:8080`, or the other machine's address if Foreground runs there.
8. **Reboot to check.** `sudo reboot`. The TV should show Foreground within a minute or two (the screen waits for the container), and record-pi starts listening on its own.

Chromium uses far more memory than Foreground or record-pi. A 2 GB Pi 4 should manage all three (not yet measured); 4 GB leaves room to spare.

If the TV shows nothing after a reboot, the Pi may have started while the TV was off or on another input and found no screen. cage notices a screen that appears later, but if it does not, `sudo systemctl restart foreground-kiosk` over SSH brings it back. If the picture is cut off at the edges, turn off overscan in the TV's picture settings (often called "Just scan", "Screen fit" or "1:1").

## Things to know

- **Shazam is reached through [ShazamIO](https://github.com/shazamio/ShazamIO), which uses Shazam's unofficial API.** It can change or throttle without notice. When Shazam throttles (HTTP 429) the log says `RateLimited` and record-pi waits 30 seconds, doubling up to 5 minutes, before asking again; a `TimeoutError` means Shazam took more than 20 seconds to answer. Recognizers sit behind one small interface (`record_pi/recognizers/base.py`); a service with an official API would be one more file there and a new `recognizer.name`.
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
| `record_pi/capture.py` | Record from an ALSA device with `arecord` (the CLI's check, once and levels) |
| `record_pi/stream.py` | The one `arecord` the service keeps running: samples for the loop, every chunk to the quiet watch and the live sound |
| `record_pi/live.py` | Frames of the live sound, posted to Foreground's visualizer |
| `record_pi/quiet.py` | The quiet between songs: `quiet` and `sound`, posted to now-playing |
| `record_pi/receiver.py` | Ask a Yamaha MusicCast receiver for power and input |
| `record_pi/recognizers/` | The `Recognizer` interface and the Shazam adapter |
| `record_pi/reporter.py` | Post events to Foreground |
| `record_pi/loop.py` | The listen loop |
| `record_pi/cli.py` | `record-pi run`, `check`, `once`, `levels` |
| `deploy/` | The systemd unit and the installer; `kiosk.sh`, `kiosk-launch.sh` and `foreground-kiosk.service` for the TV screen |

## Not yet verified on real hardware

Written and tested against fakes and against a local Foreground. Still to be confirmed on a Pi: the TV screen (`deploy/kiosk.sh`), which has not run on a Pi yet, recording through `arecord` from a real dongle, the Yamaha status answer and its input names, Shazam's live answers and how it treats a request every 30 seconds, the CPU the live sound takes on the Pi (pure Python, about 20,000 samples a second), and how long a pass takes on a Zero 2 W.

## License

MIT

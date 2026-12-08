#!/usr/bin/env bash
set -euo pipefail

# Turns a Raspberry Pi running Raspberry Pi OS Lite into a screen that shows Foreground on the
# TV connected by HDMI, from power on, with nobody touching it. Run from this checkout:
#   sudo bash deploy/kiosk.sh http://192.168.1.10:8080
# Run again with a new address to change it, or with no address to upgrade and keep it.
# It is separate from install.sh: record-pi works without a screen, and the screen without record-pi.

if [ "$(id -u)" -ne 0 ]; then
  echo "Run this with sudo: sudo bash deploy/kiosk.sh http://<foreground address>:8080" >&2
  exit 1
fi

SOURCE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE=/etc/record-pi/kiosk.env
LAUNCHER=/usr/local/lib/record-pi/kiosk-launch

URL="${1:-}"
if [ -z "$URL" ] && [ -f "$ENV_FILE" ]; then
  URL="$(sed -n 's/^KIOSK_URL=//p' "$ENV_FILE")"
fi
case "$URL" in
  http://*|https://*) ;;
  *)
    echo "Give the address the TV should show, such as: sudo bash deploy/kiosk.sh http://192.168.1.10:8080" >&2
    exit 1
    ;;
esac
if ! printf '%s' "$URL" | grep -Eq '^https?://[A-Za-z0-9._:/?&=%~+-]+$'; then
  echo "That address has characters it should not: $URL" >&2
  exit 1
fi

echo "==> System packages (Chromium is large: allow ten minutes)"
apt-get update -qq
apt-get install -y -qq cage curl fonts-dejavu-core
if ! apt-get install -y -qq chromium; then
  apt-get install -y -qq chromium-browser
fi

echo "==> Kiosk user"
if ! id kiosk >/dev/null 2>&1; then
  useradd --create-home --shell /usr/sbin/nologin kiosk
fi
for group in video render input audio; do
  if getent group "$group" >/dev/null; then
    usermod -a -G "$group" kiosk
  fi
done

echo "==> No pointer on the screen"
# The kiosk user's default cursor theme is made invisible, so neither cage nor Chromium can draw an
# arrow in the middle of the TV, whatever is plugged in and whatever the page does.
python3 "$SOURCE/deploy/blank-cursor.py" /home/kiosk/.icons/default
chown -R kiosk:kiosk /home/kiosk/.icons

echo "==> Launcher and address"
install -D -m 755 "$SOURCE/deploy/kiosk-launch.sh" "$LAUNCHER"
mkdir -p /etc/record-pi
printf 'KIOSK_URL=%s\n' "$URL" > "$ENV_FILE"
chmod 644 "$ENV_FILE"
echo "    the TV will show $URL"

echo "==> Screen blanking off"
CMDLINE=/boot/firmware/cmdline.txt
[ -f "$CMDLINE" ] || CMDLINE=/boot/cmdline.txt
if [ -f "$CMDLINE" ] && ! grep -q 'consoleblank=0' "$CMDLINE"; then
  sed -i '1 s/$/ consoleblank=0/' "$CMDLINE"
  echo "    added consoleblank=0 to $CMDLINE (takes effect after a reboot)"
fi

echo "==> Service"
cp "$SOURCE/deploy/foreground-kiosk.service" /etc/systemd/system/foreground-kiosk.service
systemctl daemon-reload
systemctl set-default graphical.target >/dev/null
systemctl enable foreground-kiosk.service >/dev/null
systemctl restart foreground-kiosk.service

cat <<NEXT

The TV should show Foreground within a minute. It will again after every reboot.
  journalctl -u foreground-kiosk -f        watch the screen start
  sudo systemctl restart foreground-kiosk  reload the screen
  sudo bash deploy/kiosk.sh <address>      show a different address
  sudo reboot                              check it comes back by itself
NEXT

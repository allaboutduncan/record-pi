#!/usr/bin/env bash
set -euo pipefail

# Installs record-pi on a Raspberry Pi from this checkout. Run again to upgrade.
#   sudo bash deploy/install.sh
# It never overwrites /etc/record-pi/config.yaml and never starts the service unasked.

if [ "$(id -u)" -ne 0 ]; then
  echo "Run this with sudo: sudo bash deploy/install.sh" >&2
  exit 1
fi

SOURCE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOME_DIR=/opt/record-pi
CONFIG=/etc/record-pi/config.yaml

echo "==> System packages"
apt-get update -qq
apt-get install -y -qq alsa-utils python3-venv python3-pip

echo "==> Service user"
if ! id record-pi >/dev/null 2>&1; then
  useradd --system --no-create-home --shell /usr/sbin/nologin --groups audio record-pi
fi
usermod -a -G audio record-pi

echo "==> Python packages (several minutes on a Pi Zero 2 W)"
mkdir -p "$HOME_DIR"
if [ ! -x "$HOME_DIR/venv/bin/python" ]; then
  python3 -m venv "$HOME_DIR/venv"
fi
"$HOME_DIR/venv/bin/pip" install --quiet --upgrade pip
"$HOME_DIR/venv/bin/pip" install --quiet --upgrade "$SOURCE"
ln -sf "$HOME_DIR/venv/bin/record-pi" /usr/local/bin/record-pi

echo "==> Configuration"
mkdir -p /etc/record-pi
if [ ! -e "$CONFIG" ]; then
  cp "$SOURCE/config.example.yaml" "$CONFIG"
  echo "    wrote $CONFIG from the example"
else
  echo "    kept the existing $CONFIG"
fi
chown root:record-pi "$CONFIG"
chmod 640 "$CONFIG"

echo "==> Service"
cp "$SOURCE/deploy/record-pi.service" /etc/systemd/system/record-pi.service
systemctl daemon-reload
systemctl enable record-pi.service >/dev/null

if systemctl is-active --quiet record-pi.service; then
  systemctl restart record-pi.service
  echo "    restarted the running service"
fi

cat <<'NEXT'

Installed. Next:
  1. arecord -l                         find the USB dongle's card number
  2. sudo nano /etc/record-pi/config.yaml   set the Foreground address and token, the receiver, the device
  3. sudo record-pi levels              pick silence_dbfs (needle up, then needle down)
  4. sudo record-pi check               every line should say ok
  5. sudo systemctl start record-pi
     journalctl -u record-pi -f         watch it work
NEXT

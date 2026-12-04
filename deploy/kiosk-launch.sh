#!/usr/bin/env bash
set -euo pipefail

# Runs inside cage as the kiosk user. Installed as /usr/local/lib/record-pi/kiosk-launch.
# Waits until Foreground answers, so the TV never shows Chromium's error page after a power cut,
# then opens it full screen. When Chromium exits, cage exits and systemd starts both again.

: "${KIOSK_URL:?KIOSK_URL is not set: run sudo bash deploy/kiosk.sh <foreground address>}"

until curl -fsS -o /dev/null --max-time 5 "$KIOSK_URL"; do
  echo "waiting for Foreground at $KIOSK_URL"
  sleep 5
done

BROWSER="$(command -v chromium || command -v chromium-browser)"
PROFILE="$HOME/.config/foreground-kiosk"
mkdir -p "$PROFILE/Default"

# A crash or power cut marks the profile as not closed cleanly, and Chromium then offers to
# restore pages. Mark it clean so nothing covers the screen.
if [ -f "$PROFILE/Default/Preferences" ]; then
  sed -i 's/"exit_type":"[^"]*"/"exit_type":"Normal"/; s/"exited_cleanly":false/"exited_cleanly":true/' \
    "$PROFILE/Default/Preferences"
fi

exec "$BROWSER" \
  --kiosk "$KIOSK_URL" \
  --user-data-dir="$PROFILE" \
  --ozone-platform=wayland \
  --noerrdialogs \
  --disable-infobars \
  --no-first-run \
  --disable-session-crashed-bubble \
  --disable-features=Translate,MediaRouter \
  --check-for-update-interval=31536000 \
  --password-store=basic \
  --overscroll-history-navigation=0 \
  --disable-pinch \
  --autoplay-policy=no-user-gesture-required

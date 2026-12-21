#!/bin/sh
set -eu
cd "$(dirname "$0")"
test "$(id -u)" = 0 || { echo 'Run with sudo over SSH'; exit 1; }
files="VERSION server.py signals_launch.py launches.py weather.py draw.py display.py framebuffer.py sky.png settings.py settings.html locations.json webpanel.py dashboard.html"
case "${1:-install}" in
  uninstall)
    systemctl disable --now launch-lite.service || :
    rm -f /etc/systemd/system/launch-lite.service
    systemctl daemon-reload
    for file in $files; do rm -f "/opt/launch-lite/$file"; done
    rmdir /opt/launch-lite || :
    exit 0 ;;
  install) ;;
  *) exit 2 ;;
esac
if systemctl is-enabled --quiet launch-kiosk.service 2>/dev/null || systemctl is-active --quiet launch-kiosk.service; then
  echo "Disable the browser kiosk first. Both displays need tty7."
  exit 1
fi
test -c /dev/fb0 && test -r /sys/class/graphics/fb0/stride || { echo "Connect HDMI and enable fbdev"; exit 1; }
df -h /
apt-get update
apt-get install --no-install-recommends python3 python3-pil python3-qrcode fonts-liberation ca-certificates tzdata kbd
if ! id launchlite >/dev/null 2>&1; then
  useradd --system --user-group --home-dir /var/lib/launch-lite --shell /usr/sbin/nologin launchlite
fi
install -d /opt/launch-lite
install -m 644 $files /opt/launch-lite/
install -m 644 launch-lite.service /etc/systemd/system/
if ! test -e /etc/default/launch-lite; then
  printf '%s\n' 'MODE=--live' 'LAUNCH_TTL=1800' 'WEATHER_TTL=7200' 'CLEAR=35' 'OBSCURED=75' >/etc/default/launch-lite
fi
systemctl daemon-reload
systemctl enable launch-lite.service
systemctl restart launch-lite.service
df -h /

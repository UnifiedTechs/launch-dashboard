# Space Coast Launch Display 1.2

This ZIP installs the Python dashboard on Raspberry Pi OS Lite. You supply the Pi, microSD card, HDMI display and cable, power supply, trusted local network and internet access. The installer downloads system packages. Live data requires no API keys. The package contains factory defaults and no previous owner's login or saved preferences.

## 1. Prepare a new card

Use [Raspberry Pi Imager](https://www.raspberrypi.com/documentation/computers/imager.html) to write Raspberry Pi OS Lite (64-bit on a Pi 3B) with Python 3.11 or newer. Writing the image erases the selected card. Choose a unique hostname, set an administrator username and password, configure Wi-Fi or use Ethernet, and enable SSH. Connect the display before powering on the Pi.

The examples use `launchadmin` and `launchpi2.local`. Replace both to match your new Pi. Keep the hostname unique if another display is already running. If the name fails to resolve, use the Pi's LAN IP from your router.

## 2. Copy the application

Extract the ZIP on your computer. From PowerShell or Terminal in the folder **containing** the extracted `launch-lite` directory, run the following commands. Verify the SSH host on the first connection.

```sh
scp -r launch-lite launchadmin@launchpi2.local:~/
ssh launchadmin@launchpi2.local
```

## 3. Install and check

Run these commands in the Pi's SSH session. The installer uses the HDMI framebuffer and tty7. Use a dedicated Lite installation without another kiosk. Stop if any step fails.

```sh
cd ~/launch-lite
cat VERSION
python3 --version
cat /sys/class/graphics/fb0/virtual_size /sys/class/graphics/fb0/bits_per_pixel
sudo timedatectl set-ntp true
sudo sh install.sh
python3 -B -m unittest discover -b -q
systemctl is-enabled launch-lite
systemctl is-active launch-lite
systemctl show launch-lite -p WatchdogUSec -p WatchdogTimestamp -p NRestarts
timedatectl status
```

Expect version 1.2, 114 passing tests, an enabled and active service, and a 45-second watchdog. The clock must synchronize before live polling starts. If the framebuffer is missing, check the HDMI connection and boot with the screen on. For startup errors or a port conflict, run `sudo journalctl -u launch-lite -b -n 40 --no-pager`. The default web port is 80. Fallback ports are 8765 and 8080.

## 4. Personalize the display

Open [Settings](http://launchpi2.local/settings/) using your Pi's hostname. Press **Show code on display** and enter the PIN from the HDMI screen. Select launch sites, enter your own location, check the time zone and units, then save. The defaults are for Florida. Check the countdown on both HDMI and the [web dashboard](http://launchpi2.local/). Use a trusted LAN because the web interface uses HTTP.

## 5. Optional host maintenance

The app watchdog restarts the service. The installer leaves the Pi's OS update policy alone. To reproduce the original dedicated Pi's Debian security-only policy with automatic reboots disabled, see [the optional security setup](SECURITY-UPDATES.md). The [full guide](README.md) covers configuration, recovery and removal.

# Space Coast Launch Display 1.2 · Python edition

Installing on a fresh Pi? Start with [the first-install guide](START-HERE.md).

A single Python service draws directly to the HDMI framebuffer and serves a web dashboard and settings page on your private network. No browser or desktop runs on the Pi. The renderer fills the available landscape screen, caches static artwork and updates the changing digits between larger redraws.

![Example with sample data](sample.png)

Both screens show up to four additional launches when the viewing outlook is disabled, the pad is too far away or the launch is outside the forecast window. Outside forecast coverage the compact strip shows only the outlook message. The full outlook panel leaves room for two additional launches.

## Launch cues and diagnostics

**Night mode** defaults to 10 PM through 7 AM in the display time zone. Set different start and end times for a daily interval, including across midnight. Start is inclusive and end is exclusive. Choose 10–100% of the amber palette’s brightness (default 80%). The TV backlight is unchanged. Both dashboards keep night colors during launch approaching mode unless you turn on the daytime override. The override ends when the enlarged countdown stops. While the Pi waits for clock synchronization it uses night brightness if enabled.

In Settings, **Launch approaching mode** defaults to the final 30 minutes. Choose 1–60 minutes or disable the enlarged countdown. Clear **Use full-screen launch details** to keep the upcoming list. The full screen includes available launch history, mission type, orbit and weather. A provider's yearly attempt number counts attempts, including the scheduled flight. It is not a success count.

When Launch Library supplies a recognized HTTPS webcast link for the featured flight, the browser displays **Watch webcast** and the TV shows a locally generated QR code. Detailed webcast links may first appear during the final ten minutes. No extra API call or third-party QR service is used. A link does not imply that the video is live. During a hold, follow the live webcast for updates because polling can miss a restart.

The timer measures time to the scheduled liftoff. A planned pause in the launch team's own countdown can occur while the target stays unchanged. HOLD appears only when reported by Launch Library.

The regular and approaching displays show the reported launch probability only when supplied, including 0%. This is distinct from the visibility outlook. In full-screen mode the weather and viewing panel replaces the rocket illustration. Fixed cards show the mission, available booster flight numbers, the most recent previous mission per booster and planned recovery. The payload excerpt uses the provider's mission description. Long descriptions and names are shortened on screen. A missing recovery record does not imply an expendable flight. Booster data typically becomes available only with the detailed launch-ID request in the last ten minutes. These checks replace existing polls.

The countdown changes color in the last minute and enlarges again in the last ten seconds. HOLD is shown alongside a separate clock counting down to the scheduled target in full-screen mode. This is not the official paused clock. At scheduled zero the display waits for confirmation. Only an explicit flight status confirms liftoff. At five minutes past the target the full screen ends and an unresolved countdown reads **Launch unconfirmed**. A pre-target hold gives way to awaiting confirmation at zero. A new hold report after zero is shown until T+5 at the latest for that target. A revised target resets the timing. The launch feed can lag real events.

Amber labels show changes since the previous successful schedule for the same launch ID. The latest change stays for 24 hours while the launch remains in the feed. Twilight uses an approximate solar altitude between −18° and 0° at the pad at the scheduled time, calculated locally using [NOAA solar equations](https://gml.noaa.gov/grad/solcalc/solareqns.PDF). It cannot predict plume illumination or visibility from your location.

The paired settings page shows uptime, storage space on the data partition and rolling Launch Library request usage. Logged attempts count even on failure. Calls made before this version have no labels. Browser refreshes read the Pi cache.

## Configure from your phone or PC

The settings page groups common settings in expandable sections. Each summary follows your edits. Save changes applies the display settings together. Discard changes restores the last saved values. Security & login saves separately. The status bar reports the connection to the Pi, CPU temperature, RAM use and hourly launch request count. Expand System health & diagnostics under Advanced for details.

1. Connect to the same trusted network as the Pi. Open [launchpi.local](http://launchpi.local/) or use the Pi’s hostname or IPv4 address. Click the top-left logo in the browser to open [settings](http://launchpi.local/settings/). The HDMI display has no interactive controls.
2. Press **Show code on display**. Type the six digits shown in the HDMI header within two minutes. Use the screen code only. The site never needs your Pi password. Pair again after the service restarts.
3. Choose one or more launch sites. Use **Selected only** to review the choices. The catalog comes from [Launch Library 2](https://ll.thespacedevs.com/2.3.0/locations/?format=json&limit=100&ordering=name). It includes historical, mobile and lunar entries. An entry may have no upcoming launches.
4. Search for the nearest town or enter latitude and longitude manually. West and south are negative. Verify the location name, time zone, 12/24-hour format, temperature units and title. Fahrenheit shows miles and Celsius shows kilometers.
5. Set **Show launch pad weather** and **Show launch viewing outlook** independently. Turn both off to stop automatic weather calls and show up to four additional launches. Choose **Viewing outlook range** in miles or kilometers, or press **Restore default** for 300 km (about 186 miles). Changing units converts the range.
6. Set **Forecast length (days)** from 4 to 16. The default is 7, counting today in UTC. Outlooks from day 5 onward are preliminary. Some readings may be unavailable at longer ranges. Extending the forecast increases the amount of weather data fetched without increasing the refresh rate.
7. Choose whether to share the web dashboard and set the HTTP port. Click **Save changes**. When disabled, the root address opens settings and the dashboard data endpoint is disabled. HDMI continues to run.

The web dashboard is enabled by default. Anyone on the trusted LAN can see the title, schedule, pad conditions and viewing outlook. Keep personal information out of the title. Only paired browsers see the saved place name and pad bearing and distance. The browser updates its countdown locally and fetches the Pi’s cached data every 30 seconds.

The compass shows the initial bearing clockwise from true north toward the next fixed pad and the approximate great-circle distance from your saved coordinates. The arrow uses north at the top of the screen. It does not predict flight direction. The pad readout stays visible beyond your weather range and with weather disabled.

**Pi health** updates CPU usage, used and total RAM, CPU temperature and firmware status every 15 seconds while the paired page is visible. Active alerts are separate from events recorded since boot. Missing readings are labeled unavailable. CPU temperature always uses Celsius. Green is below 70°C, yellow starts at 70°C, orange at 75°C, and red at 80°C. A warning appears at 75°C and clears below that threshold. Actual throttling is reported separately from firmware flags. These readings stay on the local network.

Settings live in /var/lib/launch-lite/options.json on that Pi. A site change hides the previous schedule until the next permitted fetch. A browser refresh never triggers a launch API call. The launch status line counts calls made by this installation, not other devices on the network.

**Privacy.** This is a local HTTP service for a trusted home network. Traffic is not encrypted. Do not forward this port to the public internet. Only paired browsers can read or change settings. Search text goes to Open-Meteo when you use Find town. The Pi saves up to eight decimal places locally. Viewing forecasts send your viewing coordinates rounded to two decimals. Use an approximate town center. [City search data from GeoNames](https://www.geonames.org/) via [Open-Meteo](https://open-meteo.com/).

## Install on another Pi

Use Raspberry Pi OS Lite, Python 3.11+, SSH, network access, one HDMI display and /dev/fb0 with 16-bit RGB565 or 24/32-bit RGB. A 5 V / 2.5 A supply is recommended for the Pi 3B. Copy this folder to the Pi, connect HDMI before boot, and run over SSH from the extracted directory. Uninstall the old Chromium kiosk first if installed.

```sh
df -h /
cat /sys/class/graphics/fb0/{virtual_size,bits_per_pixel,stride}
sudo sh install.sh
sudo timedatectl set-ntp true
sudo systemctl status launch-lite --no-pager
hostname -I
```

The installer enables the service on tty7 and defaults to live mode for new installations. Reinstalling preserves settings. Set MODE=--live in /etc/default/launch-lite if upgrading from demo. Set MODE= for offline demo without a web listener. Restart the service after editing that file. The HTTP port defaults to 80. On startup the service tries 8765 and then 8080 if the selected port is unavailable. Check journalctl -u launch-lite for the active port. SETUP_PORT overrides the web port setting. SETUP_BIND defaults to all IPv4 interfaces with local client filtering.

## Settings login

Settings starts with a six-digit display PIN. After pairing, expand **Advanced → Security & login**. Choose **Password**, enter and confirm a unique passphrase of 15–256 characters, read and acknowledge the HTTP warning, then click **Enable password login**. This action is separate from **Save changes**. No username or default password is used. Password mode disables PIN sign-in. The shared dashboard switch still controls whether other devices on the LAN can view the public dashboard.

Use only on a trusted network. HTTP sends the password and session token without transport encryption. Never reuse an SSH or personal password. The Pi stores a salted scrypt verifier separately in /var/lib/launch-lite/login.json. There is a one-minute pause after five consecutive incorrect passwords. Do not forward this port to the internet.

To change your password or return to **Display PIN**, enter your current password under **Settings login** and submit the login form. Other sessions end immediately. Use **Sign out** on a shared browser. Restarting the service clears browser sessions and retains the chosen login method.

If the password is forgotten, the Pi administrator can reset only the login method over SSH. The following commands move the verifier into a root-only backup directory and restart the dashboard. Pair again using the physical display. Keep the backup private.

```sh
backup=$(sudo mktemp -d /var/lib/launch-login-backup.XXXXXXXX) &&
sudo mv /var/lib/launch-lite/login.json "$backup/" &&
sudo systemctl restart launch-lite
```

## Weather at the pad

Both screens show the launch pad forecast for the target time. Temperature is interpolated between adjacent hourly readings and the condition uses the closer hour. At 15 minutes remaining the display switches to current conditions at the same pad. A delay can switch it back to forecast mode. Outside coverage, the dashboard omits the temperature. The separate viewing outlook uses your saved location, the midpoint and the pad. The viewer's weather is never substituted for missing pad data.

## Data and recovery

The settings form checks for conflicting changes from other tabs. If a save conflicts, your edits remain visible. Note them down and reload the latest settings before reapplying them. Unknown saved site IDs stay selected as unlisted locations. If the options file is unreadable or invalid, the Pi disables the shared dashboard, pad weather and visibility until you review and save your preferences.

The launch request budget uses elapsed time while running and saved timestamps across restarts. The location catalog retries no sooner than 15 minutes after its previous attempt, including after a restart. A malformed launch response keeps the last good schedule. Damaged change labels are ignored.

If only the previous UTC day is missing from a viewing window already in progress, the outlook is labeled **Partial window** and covers the available portion. Missing required observations still produce an unavailable forecast. A disconnected browser dims after 65 seconds and restores the current theme when data resumes.

The defaults follow Kennedy Space Center and Cape Canaveral SFS from South Vero Beach, Eastern time. The clock must synchronize before polling. Launch Library requests combine selected sites in the location__ids filter and request up to 100 results per page. A second page is fetched only when the first contains fewer than five distinct eligible launches and the API offers another page. TBD launches count toward five. Timed launches retain display priority. The interval is 30 minutes normally, 15 minutes within a day of launch, during a hold or while awaiting a result. Timed retries back off on failures. The rolling hourly cap is 12 requests, temporarily 14 during tracking from T−10 through T+5, including holds. This interval is independent of the display preference. The Pi requests the specific launch by ID in place of a schedule refresh near T−10, T−5, T−3, T−1, T+1 and just before T+5. The same checkpoints apply on hold. A confirmed outcome ends accelerated polling. The catalog waits during tracking. The schedule, detail checks, pagination and catalog share the same budget, including attempts that fail. Provider backoff and recent usage can delay any check. Backoff and current snapshots survive restarts. A partial fetch cannot replace the last complete schedule. In /etc/default/launch-lite, LAUNCH_TTL=1800 and FAR_TTL=2700 specify stale ages in seconds for imminent and later schedules. WEATHER_TTL defaults to 7200.

[Weather by Open-Meteo.com](https://open-meteo.com/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The app converts temperatures and calculates its own viewing heuristic for personal use. Enabled pad weather and eligible viewing forecasts refresh every 30 minutes normally, every 15 minutes within six hours of the next timed launch, and every five minutes within the final hour. A hold, stale schedule, unknown time or elapsed target pauses weather lookups until a usable launch time is available. Network backoff and provider limits take priority. These requests do not count against Launch Library. The outlook requires a timed launch within forecast coverage, a known Earth pad and a viewer within the configured range. This cutoff controls weather scoring only. Three samples leave wider gaps at longer ranges. The viewer, midpoint and pad are sampled over the window or ±30 minutes. The rainfall amount ending at the next timestamp covers the preceding hour. Sparse low and middle clouds below CLEAR=35 favor Likely. Persistent cloud at or above OBSCURED=75 across multiple locations or persistent dense fog or rain nearby favor Unlikely. Changing conditions or a single bad hour favor Maybe. Weather cannot guarantee a sighting or predict launch readiness.

Systemd monitors a 45-second frame heartbeat with an 8-second restart delay. A stopped worker or 90 seconds without polling progress triggers service recovery. An ordinary connection failure uses cached data. The Pi itself does not reboot on a display failure.

```sh
sudo systemctl stop launch-lite
sudo systemctl start launch-lite
sudo systemctl restart launch-lite
systemctl show launch-lite -p WatchdogUSec -p WatchdogTimestamp -p NRestarts
journalctl -u launch-lite -b -n 40
timedatectl status
df -h /
free -h
vcgencmd get_throttled
```

The original Pi 3B reported a 1280 × 720 RGB565 framebuffer and 3.7 GB available on its card. Long-term power stability and cold boot still need testing. Debian security-only updates with automatic reboot disabled are configured separately on that Pi. Installing this dashboard does not change the host update policy.

## Offline tests

```sh
python3 -B -m unittest -b -v
python3 -B display.py --save example.png --sample maybe
```

## Removal

Run this only when you want to uninstall the dashboard.

```sh
sudo sh install.sh uninstall
```

The uninstall command removes the service and application code. It leaves packages, the launchlite account, /etc/default/launch-lite and /var/lib/launch-lite for reuse. The last folder contains the owner’s location and preferences. Remove those before giving the card to another owner.

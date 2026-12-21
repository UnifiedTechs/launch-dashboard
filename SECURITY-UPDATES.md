# Optional Debian security updates

Use this only on a dedicated Pi whose APT sources include Debian Security. Check with the following command. If no matching repository appears, skip these instructions and use the maintenance policy for your OS. This policy does not cover packages published only in Raspberry Pi's own repository.

```sh
sudo apt-get update
apt-cache policy | grep 'l=Debian-Security'
```

The commands below replace the allowed origins for unattended upgrades across the Pi. They enable daily checks, restrict automatic upgrades to Debian security packages and disable automatic reboot by unattended-upgrades. Plan manual maintenance for other packages and required reboots. Skip this step on a managed Pi.

```sh
(
set -eu
. /etc/os-release
test -n "$VERSION_CODENAME"
conf=/etc/apt/apt.conf.d/99zz-launch-security
if sudo test -e "$conf"; then echo "Existing policy found. Review it first."; exit 1; fi
sudo apt-get install --no-install-recommends unattended-upgrades
sudo tee "$conf" >/dev/null <<EOF
APT::Periodic::Enable "1";
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
#clear Unattended-Upgrade::Allowed-Origins;
#clear Unattended-Upgrade::Origins-Pattern;
Unattended-Upgrade::Origins-Pattern {
    "origin=Debian,codename=$VERSION_CODENAME-security,label=Debian-Security";
    "origin=Debian,codename=$VERSION_CODENAME,label=Debian-Security";
};
Unattended-Upgrade::Automatic-Reboot "false";
EOF
sudo systemctl enable --now apt-daily.timer apt-daily-upgrade.timer
apt-config dump | grep -E 'Unattended-Upgrade::(Automatic-Reboot |Origins-Pattern|Allowed-Origins)'
sudo unattended-upgrade --dry-run -v
)
```

Check the dry run for the expected Debian security origins and confirm that Automatic-Reboot is false. To remove this override, move only the file created above out of the configuration directory with `sudo mv /etc/apt/apt.conf.d/99zz-launch-security /root/99zz-launch-security.saved`. This restores the underlying APT policy and leaves the package and timers installed.

#!/usr/bin/env bash
set -euo pipefail
if [[ $EUID -ne 0 ]]; then echo "Run with sudo"; exit 1; fi
cd "$(dirname "$(realpath "$0")")"
apt-get update
apt-get install -y python3-venv ffmpeg openssl
id airtgdrive >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin airtgdrive
install -d -m 755 /opt/airtgdrive/server
install -d -m 700 -o airtgdrive -g airtgdrive /var/lib/airtgdrive
install -m 644 main.py owner_setup.py requirements.txt /opt/airtgdrive/server/
python3 -m venv /opt/airtgdrive/server/.venv
/opt/airtgdrive/server/.venv/bin/pip install -r /opt/airtgdrive/server/requirements.txt
if [[ ! -f /etc/airtgdrive.env ]]; then
  read -rp 'Telegram API ID (my.telegram.org/apps): ' api_id
  read -rsp 'Telegram API hash: ' api_hash; echo
  [[ $api_id =~ ^[0-9]+$ && $api_hash =~ ^[0-9a-fA-F]{32}$ ]] || { echo 'Invalid API credentials'; exit 1; }
  (umask 077; printf 'TG_API_ID=%s\nTG_API_HASH=%s\nAIR_ACCESS_KEY=%s\nDATA_DIR=/var/lib/airtgdrive\nMAX_BYTES=1992294400\n' "$api_id" "$api_hash" "$(openssl rand -hex 32)" > /etc/airtgdrive.env)
fi
chmod 600 /etc/airtgdrive.env
install -m 644 airtgdrive.service /etc/systemd/system/airtgdrive.service
install -m 755 owner-command.sh /usr/local/sbin/aircloudies
systemctl daemon-reload
systemctl stop airtgdrive
# Setup preserves existing session, index and selected channel.
if ! /usr/local/sbin/aircloudies setup; then
  echo 'Owner setup failed; correct the error and rerun. Service remains stopped.' >&2; exit 1
fi
systemctl enable --now airtgdrive
systemctl status airtgdrive --no-pager
echo 'Configure HTTPS using your existing reverse proxy, then run:'
echo 'sudo aircloudies pair https://YOUR-HOST'

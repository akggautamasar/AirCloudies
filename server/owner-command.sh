#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run with sudo'; exit 1; }
case "${1:-}" in
  setup) if systemctl is-active --quiet airtgdrive; then echo 'Stop airtgdrive before Telegram session setup'; exit 1; fi ;;
  pair) [[ $# -eq 2 ]] || { echo 'Usage: sudo aircloudies pair https://your-host'; exit 1; } ;;
  *) echo 'Usage: sudo aircloudies setup | pair https://your-host'; exit 1 ;;
esac
set -a
source /etc/airtgdrive.env
set +a
exec runuser -u airtgdrive --preserve-environment -- /opt/airtgdrive/server/.venv/bin/python /opt/airtgdrive/server/owner_setup.py "$@"

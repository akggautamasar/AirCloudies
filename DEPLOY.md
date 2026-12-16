# Oracle deployment (Ubuntu 24.04)

Use a dedicated private Telegram account if possible. Get API ID and hash at https://my.telegram.org/apps. Keep the Telegram session, API credentials, and server access key private. Do not publish them or paste them in chat. A bot token is not required.

    sudo apt update
    sudo apt install -y git python3-venv ffmpeg openssl
    git clone https://github.com/akggautamasar/AirCloudies.git ~/AirCloudies
    cd ~/AirCloudies
    sudo useradd --system --no-create-home --shell /usr/sbin/nologin airtgdrive || true
    sudo install -d -m 755 /opt/airtgdrive/server
    sudo cp server/main.py server/requirements.txt /opt/airtgdrive/server/
    sudo python3 -m venv /opt/airtgdrive/server/.venv
    sudo /opt/airtgdrive/server/.venv/bin/pip install -r /opt/airtgdrive/server/requirements.txt
    sudo test -f /etc/airtgdrive.env || sudo install -m 600 server/.env.example /etc/airtgdrive.env
    openssl rand -hex 32
    sudoedit /etc/airtgdrive.env

Replace TG_API_ID, TG_API_HASH and AIR_ACCESS_KEY with actual values. Leave DATA_DIR and MAX_BYTES unchanged initially.

    sudo install -m 644 server/airtgdrive.service /etc/systemd/system/airtgdrive.service
    sudo systemctl daemon-reload
    sudo systemctl enable --now airtgdrive
    sudo systemctl status airtgdrive --no-pager
    curl -i http://127.0.0.1:18180/status

An HTTP 401 without credentials indicates the service is responding. Keep 18180 loopback-only.

Configure a DNS hostname pointing to Oracle, and HTTPS using your existing reverse proxy. Do NOT overwrite an existing Caddy or Nginx configuration. For Caddy, add a dedicated block with your actual hostname:

    drive.example.com {
        reverse_proxy 127.0.0.1:18180
    }

Validate and reload Caddy only if you already use it:

    sudo caddy validate --config /etc/caddy/Caddyfile
    sudo systemctl reload caddy

If using Nginx instead, use a dedicated HTTPS virtual host with proxy_pass http://127.0.0.1:18180; proxy_request_buffering off; client_max_body_size 2000m; proxy_read_timeout 2700s; proxy_send_timeout 2700s; and HTTP/1.1 upstream. Configure TLS using your established method. If there is no existing proxy, install Caddy only after verifying ports 80/443 are free. Open public 443 (and 80 for certificate issuance if necessary) in Oracle network and OS firewall. Do not expose plaintext service or the access key.

In APK: enter HTTPS hostname and private access key, sign in to Telegram, select a private channel you control. Test one photo and a short video, verify they arrive in Telegram. Open the Android system file picker and choose AirCloudies.

Logs:

    sudo journalctl -u airtgdrive -n 80 --no-pager

Server staging can require about 8 GiB free for two maximum-size video remuxes. Store only completed documents in Telegram; SQLite index and Telegram session remain on Oracle. Back up the index securely and protect the session. Interrupted recordings can be lost; no offline or resume fallback. This prototype is single-owner; do not distribute server access keys. Telegram cloud channels are not end-to-end encrypted.

Updates: pull the repository in ~/AirCloudies, copy updated server/main.py and requirements.txt into /opt/airtgdrive/server, install dependencies and restart airtgdrive. Never overwrite /etc/airtgdrive.env or /var/lib/airtgdrive.

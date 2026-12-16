# AirCloudies — one-time personal setup

Do not put a Telegram session, API hash, permanent access key or pairing link into public source or APK artifacts.

On Oracle Ubuntu:

    git clone https://github.com/akggautamasar/AirCloudies.git ~/AirCloudies
    cd ~/AirCloudies
    sudo bash server/owner-install.sh

If already cloned, run git pull instead. The script installs dependencies, creates a random private key, asks for your Telegram API ID/hash only if /etc/airtgdrive.env does not exist, signs in interactively if needed, creates a private broadcast channel only if no channel is configured, and starts the persistent service. Existing configuration/session/index are preserved. It never overwrites your proxy config. Use my.telegram.org/apps for API credentials.

Set up your HTTPS hostname once (see DEPLOY.md). Then:

    sudo aircloudies pair https://your-actual-hostname

Paste the entire private link in AirCloudies v0.2 once. It expires after 15 minutes and can be redeemed once. The APK stores the resulting server key using Android Keystore. The Telegram session and selected channel are on Oracle, so normal app restarts require no login, code or channel selection. Keep the link private until redeemed; clear clipboard afterward. Re-pair after uninstall, data clear or key rotation. Telegram may revoke sessions, requiring owner setup again.

If Telegram session recovery is needed:

    sudo systemctl stop airtgdrive
    sudo aircloudies setup
    sudo systemctl start airtgdrive

For upgrades use the installer again; it preserves your state. Debug APKs from different CI runners may have different signatures; for seamless updates configure a persistent private signing key rather than uninstalling. Never publish a credential-bearing APK. No live Oracle/device validation has been performed for v0.2.
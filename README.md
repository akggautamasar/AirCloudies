# AirCloudies

Personal Telegram-backed cloud camera and Android document provider. Experimental Android 8+ prototype. No persistent app-owned capture media on the phone; Oracle temporarily stages data before uploading to Telegram. Not physical OTG. Single-owner use only.

## APK
Open Actions > Build Android APK > Run workflow. Download AirCloudies-debug from the completed run's artifacts, extract and install app-debug.apk. Debug builds are for testing. Android and live Telegram testing remain pending.

## Oracle Ubuntu
Clone this repository, then run the commands in DEPLOY.md. Use a dedicated HTTPS hostname, Telegram API credentials from my.telegram.org/apps, and a private random server access key. Never commit credentials.

## First use
Connect HTTPS server and access key in the app, sign into Telegram, select a private channel, then test Cloud Camera and Android system file picker. Use the built-in camera to avoid writing persistent local media. A failed connection can lose a recording. Telegram channels are not end-to-end encrypted. Do not rely on this prototype as your only backup.

## Limitations
MPEG-TS streaming support varies by device. Oracle uploads after recording ends; no resume/offline fallback. Sequential document reads/writes only; apps requiring seekable files may fail. The index only includes files uploaded via this app. Protect Oracle's Telegram session and SQLite index. No multi-user public hosting.

# AirCloudies v0.3 camera update

- Portrait and landscape preview with correct sensor/display transforms and preserved preview aspect.
- Continuous photo/video autofocus, tap-to-focus and metering on compatible cameras, focus confirmation before still capture.
- High-resolution JPEG selection, quality 98, video stabilization when supported.
- Timestamp filenames in device local time with milliseconds; capture timestamp and offset sent to Oracle.
- Telegram captions contain readable capture/upload time, original filename, file size/type, available resolution and video duration, plus reference. Existing files untouched. No GPS collection.
- MPEG-TS video remains cloud streamed. The server writes a display rotation matrix to the MP4 without re-encoding (FFmpeg 6+ required); screen orientation is locked during a recording. Players must honor rotation metadata.
- Backward compatible database migration and legacy APK uploads.

Upgrade Oracle while no upload is active:
```bash
cd ~/AirCloudies
git pull origin main
sudo cp server/main.py /opt/airtgdrive/server/main.py
sudo systemctl restart airtgdrive
sudo systemctl status airtgdrive --no-pager
```
Install new APK from Actions. If Android rejects update because debug signing keys differ, uninstall/reinstall and create one new pairing link with sudo aircloudies pair https://161.118.182.6.sslip.io. Telegram channel and data on Oracle remain intact. Device camera testing required.

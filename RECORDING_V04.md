# v0.4 cloud recording and camera
One continuous MPEG-TS encoder stream is split into 512 KiB byte chunks (not standalone videos). Each chunk is checked by SHA-256 and atomically staged on Oracle. Repeated chunk requests are idempotent. A bounded 16 MiB RAM queue absorbs short network stalls. If it fills, the camera stops to protect the completed stream; if connectivity never returns, unacknowledged RAM data may be lost. No persistent camera media is written on Android. Finalization queues a durable Oracle job: concatenate bytes in order, remux to MP4, upload one file to Telegram, delete chunks only after confirmation. Jobs are resumed after service restart. Failed finalized jobs retain chunks and can be retried with authenticated POST /recordings/{id}/retry. Incomplete recordings require manual recovery; they are not automatically published. 8 GiB spool limit, 1,900 MiB final file limit; this is not an unlimited-duration recorder. No automatic bitrate changes mid-recording. Existing API remains supported.
Presets: Data saver 480p/350 kbps video + 48 kbps audio; Balanced 720p/900 kbps + 96 kbps; HD 720p/4 Mbps; Full HD 1080p/8 Mbps. Actual device profiles may fall back; use Wi-Fi for high bitrates. Camera features: front/rear, flash modes, zoom/exposure sliders, grid, 3/10-second photo timer, autofocus, rotation. Device support varies. Settings controls are disabled during recording.
Deploy when no capture is active:
    cd ~/AirCloudies
    git pull origin main
    sudo cp server/main.py /opt/airtgdrive/server/main.py
    sudo systemctl restart airtgdrive
    sudo systemctl status airtgdrive --no-pager
New APK requires v0.4 server for chunk mode; falls back to legacy streaming when old server advertises no chunk support. Debug signing may require re-pairing once. Existing sessions/index preserved. No live device test performed.

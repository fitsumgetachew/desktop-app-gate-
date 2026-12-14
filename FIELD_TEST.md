# Field test: live plate reading with the Hikvision camera

Checklist for taking the laptop to the camera and proving the ALPR reads real
plates. Every command runs from the repo root on Linux; the Windows equivalent
is `.\.venv\Scripts\python.exe` in place of `.venv/bin/python`.

## 0. What you are testing

The app reads plates from the camera assigned the **plate** role in
`.env` (`CAMERAS=[...]`, mirrored into `CAMERA_MODE` / `CAMERA_RTSP_URL`).
Today that is:

```
rtsp://admin:<password>@192.168.1.64:554/Streaming/Channels/102
```

`102` is the camera's **sub-stream**. The evidence frames the app saved last
time are **640x360**, which is the sub-stream's factory default. At that size a
plate half a metre wide is only ~100 px across when the car is **1.7 m** from
the lens, so nothing further away could ever be read. Step 2 fixes that
before any driving happens.

How many pixels a plate gets (DS-2CD2T83G2-2LI, 4 mm lens, 88° wide), for a
plate about 0.5 m wide:

| Stream width | 100 px plate at | 150 px plate at |
|---|---|---|
| 640 (what ran before) | 1.7 m | 1.1 m |
| 1280 | 3.3 m | 2.2 m |
| 1920 (**target**) | 5 m | 3.3 m |
| 2688 | 7 m | 4.6 m |
| 3840 (4K main stream) | 10 m | 6.6 m |

The OCR needs roughly 100 px, 150 px is comfortable. Everything else in the
pipeline (CLAHE, the 640 letterbox, the per-character vote) is secondary to
this one number.

## 1. Network

The TP-Link `TL-FC314PB-20` is a fibre media converter with PoE ports. It
powers the camera; the 12 V barrel on the camera pigtail stays unused.

1. Camera RJ45 into a PoE port of the converter. Wait ~60 s for boot.
2. Laptop Ethernet into another RJ45 port of the same converter (or into the
   same switch the converter uplinks to).
3. Give the laptop a static address on the camera's subnet, e.g.
   `192.168.1.10/24`, no gateway needed. Ubuntu: Settings → Network → Wired →
   IPv4 → Manual.
4. Confirm:

```bash
ping -c 3 192.168.1.64
```

If there is no answer, the camera is on another address. Find it:

```bash
# nmap is not installed on this laptop; this plain ping sweep needs nothing extra
for i in $(seq 1 254); do ping -c1 -W0.3 192.168.1.$i >/dev/null 2>&1 && echo 192.168.1.$i; done
# (or: Hikvision SADP tool on Windows, or `sudo apt install nmap` then `nmap -sn 192.168.1.0/24`)
```

If someone pressed the **RESET** button under the cover, the camera is back
at `192.168.1.64` but **inactive**: open `http://192.168.1.64` in a browser,
set a new admin password, then store it in `.env` without hand-encoding
special characters:

```bash
.venv/bin/python scripts/set_camera_password.py
```

## 2. Camera web UI settings (one-time, 5 minutes)

Log in at `http://192.168.1.64` (admin). These are the settings the pipeline
depends on; the app itself needs **no code change** for any of them.

**Configuration → Video/Audio → Video**

Use the **main stream** for the app and set it to a size the laptop can
decode comfortably:

| Setting | Value |
|---|---|
| Stream type | Main Stream |
| Resolution | **1920x1080** (try 2688x1520 later if plates arrive under 100 px and CPU allows) |
| Frame rate | 25 (50 Hz region) |
| Video encoding | **H.264** (not H.265, not H.264+ / H.265+) |
| Bitrate type | CBR, 4096–6144 kbps |
| I-frame interval | 25 |

Then point `.env` at channel **101**:

```
CAMERA_RTSP_URL=rtsp://admin:<password>@192.168.1.64:554/Streaming/Channels/101
```

and the same URL inside the `CAMERAS=` JSON (or change it in Settings →
Cameras in the app, which rewrites both).

Alternative if the main stream must stay 4K for an NVR: set the **sub-stream**
to 1920x1080 H.264 and keep channel 102. On this model the sub-stream at 50 Hz
is capped at **10 fps** at 1080p, which is still enough for the ALPR (it
analyses 5 frames/s) but the preview will look choppy.

**Configuration → Image → Display Settings → Exposure**

| Setting | Value |
|---|---|
| Exposure mode | Manual |
| Exposure time | **1/250 – 1/1000** (a moving plate blurs at the auto default) |
| Gain | Auto, cap ~50 |
| WDR | On, level ~50 (headlights at dusk) |
| Day/Night | Auto; supplement light IR |

**Configuration → System → Time**: set NTP or the PC's time. Evidence stamps
currently say 1970.

Sanity check from the laptop:

```bash
.venv/bin/python scripts/test_camera.py
```

Expect `OK: 1920x1080 @ ~25 fps`, and open `/tmp/camera_test.jpg`. If it says
`640x360` the stream change did not take.

## 3. Aim and the read zone

Mount or prop the camera **3–5 m from where the car stops**, as close to the
plate height as practical, angled no more than ~25° off the car's axis.

If the camera has to see more than the lane, give the AI only the lane with
`ALPR_ROI=x,y,w,h` (fractions of the frame). The preview draws the zone in
orange. Example, right half of the frame starting a quarter of the way down:

```
ALPR_ROI=0.5,0.25,0.5,0.6
```

The read zone does not add pixels, it stops the 640 letterbox from throwing
them away. A plate that is 40 px wide in the full frame is still 40 px.

## 4. Measure before using the app

`plate_lab live` opens the camera exactly as the app does (RTSP over TCP,
read zone applied), prints the stream size, and logs every committed plate
with its crop:

```bash
.venv/bin/python scripts/plate_lab.py live --seconds 120
```

Hold a plate at the stop line, then drive a car through slowly, then at
normal speed. For each commit the line shows `conf` (per-character agreement
across frames) and `ocr`. Crops land in `/tmp/plate_lab/`.

Judge the crops: a readable crop is **≥100 px wide** and the characters have
clean edges. Blurred edges = shutter too slow; small = move closer, raise
resolution, or tighten the read zone.

Then score a batch: rename each crop to its true plate (`AA12345.jpg`) and run

```bash
.venv/bin/python scripts/plate_lab.py images /tmp/plate_lab/
```

This prints exact-match %, per-character %, and the most confused character
pairs.

## 5. Run the app

```bash
.venv/bin/python -m smart_gate
```

Sign in via the portal (needs internet; tether the phone if the gate LAN has
none, the camera and the portal can be on different interfaces). Then:

1. Camera panel shows the live stream with the orange read zone.
2. A known allowed plate → **GREEN** border, 5 s countdown, auto ALLOW,
   "BARRIER OPEN SIGNAL" flashes.
3. An unknown plate → **ORANGE**, "Register vehicle" offered.
4. A blacklisted plate → **RED** + siren until acknowledged.
5. Recent events list shows the event; the sync worker pushes it.

Evidence crops are saved under
`~/.local/share/SmartGate/env-<key>/evidence/` (`%LOCALAPPDATA%\University\SmartGate` on Windows). Their width is the
plate pixel count the OCR actually got.

## 6. If plates still do not read

In order of likelihood:

1. Stream still 640x360 → step 2.
2. Plate under 100 px in the crop → move the camera closer, raise resolution
   to 2688x1520, or tighten `ALPR_ROI`.
3. Crops smeared → shutter 1/500 or faster.
4. Detector finds the plate (crop saved) but OCR text is wrong → look at the
   confusion pairs from `plate_lab images`; that is a tuning problem, not a
   camera problem.
5. Nothing is ever committed although the crop looks fine → check the app log
   at `~/.local/share/SmartGate/logs/app.log` for `ALPR warmup failed`.

## 7. Camera choice

Of the hardware on hand:

- **DS-2CD2T83G2-2LI (the opened one, 4 mm)** and the **DS-2CD2083G2-LI2U**
  are the same sensor and lens in two housings. Best image quality of the set
  (8 MP, 120 dB WDR, shutter to 1/100000, IR + white light). Works for ALPR
  **only within ~5 m of the stop line at 1080p** (10 m at 4K). A fixed 88°
  lens cannot be zoomed, so a camera that has to be mounted far from the lane
  is the wrong tool.
- **DS-2DE4425IW-DE(T5) PTZ**: 4 MP, but 25x zoom (55° down to 2.4°). Parked
  on a preset zoomed so the lane fills the frame, a plate is 300+ px wide at
  any gate distance. Sub-stream does 1920x1080 at 25 fps H.264 at 50 Hz. For
  ALPR set preset 1 on the stop line, Park Action = preset 1 after 30 s, and
  disable patrol and scheduled tasks so nobody leaves it pointed elsewhere.
  Best optical fit if the only mounting spot is more than 5 m away.

Decide with the crops from step 4: if the bullet at 3–5 m gives ≥100 px
plates, keep it. If the geometry of the gate forces a longer distance, test
the PTZ before buying anything.

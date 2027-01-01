# Smart Gate Desktop (Vehicle Lane — plate detection)

Python desktop application for University Smart Gate vehicle access. Built with
PySide6 + OpenCV, offline-first, and bundle-ready for Linux/Windows/macOS.

> **Branches.** This branch is the **plate-only** build: one lane camera, ALPR,
> traffic-light decisions, portal sync. It contains no face recognition, staff
> roster or attendance code. The `master` branch keeps the earlier combined
> build (plate lane + staff face-attendance station) for reference.

## Features
- Automatic plate reading (ALPR): YOLOv8 ONNX plate detector + PaddleOCR, with
  a multi-frame vote before a plate is committed (`services/alpr_pipeline.py`)
- Guard login via the SIT portal (one-time code) or email + password (mock)
- Device identity (UUID-based) stored locally
- Offline-first event queue + allowlist cache (SQLite)
- Background sync: pull allowlist, push queued events
- Camera integration: USB webcam or RTSP/IP camera
- Manual plate entry with ALLOW/DENY decisions
- Plate status check (local cache + optional online lookup)
- Evidence capture to local disk
- Logout + in-app settings page

## Project Structure
- `smart_gate/ui` UI widgets and screens
- `smart_gate/services` API, sync, camera, device, auth services
- `smart_gate/repositories` SQLite repositories
- `smart_gate/models` dataclasses
- `smart_gate/utils` config, paths, logging

## Setup (Ubuntu)

1. Create a virtual environment and install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

2. Create a config file:

```bash
cp .env.example .env
```

3. Choose how operators sign in (see **Sign-in modes** below), then run the app:

```bash
python -m smart_gate
```

## Setup (Windows 10/11, x64) — clone and run

Everything is prebuilt on Windows: **no Visual Studio, no CMake, no compiling.**
The setup script creates the virtual environment, installs the pinned
requirements and runs an import smoke test.

1. Install once:
   - [Python 3.12 (64-bit)](https://www.python.org/downloads/) — tick
     **"Add python.exe to PATH"** in the installer.
   - [Git for Windows](https://git-scm.com/download/win).

2. Clone and set up (PowerShell):

```powershell
git clone git@github.com:fitsumgetachew/desktop-app-gate-.git
cd desktop-app-gate-
powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
```

   The script creates `.venv`, installs everything (~5 minutes on a normal
   connection), copies `.env.example` to `.env`, and ends with an import smoke
   test that prints `ALL IMPORTS OK`.

3. Edit `.env` (Notepad is fine): sign-in mode, camera settings — same keys as
   on Linux, documented in **Configuration** below.

4. Run:

```powershell
.\.venv\Scripts\python.exe -m smart_gate
```

Windows notes:

- **Webcam permission** (USB camera only): Settings → Privacy & security →
  Camera → allow desktop apps to access the camera.
- **First run needs internet once**: PaddleOCR downloads its OCR models
  (~15 MB) to `%USERPROFILE%\.paddleocr` on first plate read. After that the
  station runs fully offline.
- **The Hikvision RTSP camera** must be reachable from the PC (same LAN /
  correct static IP). Windows Defender Firewall does not block *outgoing* RTSP,
  so no rule is normally needed.
- App data (database, logs, evidence) lives under
  `%LOCALAPPDATA%\University\SmartGate`.
- If PowerShell refuses to run scripts, the `-ExecutionPolicy Bypass` flag in
  the command above is the supported way around it for a single run.

## Sign-in modes

The login screen you get is decided by one setting, `AUTH_MODE`. If the app is
showing an **email and password** form when you expected the SIT portal, this is
why — `AUTH_MODE` is still `mock`.

| `AUTH_MODE` | Login screen | Use it for |
|---|---|---|
| `mock` (default) | Email + password | The local reference server during development |
| `portal` | "Sign in via SIT Portal" + a code box | The real SIT portal, and every deployed gate |

### Signing in with the SIT portal

In `.env`:

```bash
AUTH_MODE=portal
API_BASE_URL=https://sit-portal-e6750.web.app/api/gate
PORTAL_SSO_URL=https://sit-portal-e6750.web.app/sso
```

Then `python -m smart_gate` and sign in like this:

1. Press **Sign in via SIT Portal**. The system browser opens the portal page
   for *this* machine (the app appends its own `device_id`). No browser on the
   gate PC? The full link is printed on the login screen — open it on a phone.
2. Sign in on the portal. It shows a **one-time code**, displayed in groups of
   four. The code is valid for **120 seconds**.
3. Type or paste the code into the app and press **Continue**. Spaces don't
   matter — they're stripped.

The desktop never sees a password in this mode: the portal authenticates the
operator and only the one-time code reaches the app.

**The device must be provisioned first.** The portal identifies this machine by
its `device_id`, shown with a **Copy** button on the login screen and again in
Settings. Copy it — don't retype it. A single transposed character produces a
device that signs in perfectly and then never matches its provisioning record,
which surfaces much later as permanent offline mode with nothing on screen
naming the cause.

Common messages and what they mean:

| Message | Cause |
|---|---|
| "Invalid or expired code" | Older than 120 s, already used, or minted for a different `device_id`. Generate a new one. |
| "These credentials were issued for a different device" | The session belongs to another machine. Sign in again from this one. |
| "This device has been de-provisioned by an administrator" | The portal deleted this device's record. Contact IT to re-provision. |
| "device check not available — continuing in offline mode" | Normal against a server without `/devices/check`. The gate keeps working. |

### Going back to the mock server

```bash
AUTH_MODE=mock
API_BASE_URL=http://localhost:8000
```

Seeded accounts are `guard@university.edu / Guard123!` and
`admin@university.edu / Admin123!` (see **Mock API** below).

`AUTH_MODE` can also be changed in **Settings → Authentication** without editing
the file; it takes effect on the next sign-in.

## Configuration
The app loads configuration from:
1. `APP_CONFIG_PATH` if set
2. `.env` in the current working directory
3. OS-specific app data config at `.../SmartGate/config/app.env`

Key settings in `.env` (see `.env.example` for the full, current list):
- `API_BASE_URL`
- `AUTH_MODE` (`mock` or `portal`) and `PORTAL_SSO_URL` — see **Sign-in modes** above
- Auth: `AUTH_ENDPOINT` (legacy direct login), `AUTH_DESKTOP_START_ENDPOINT`, `AUTH_DESKTOP_EXCHANGE_ENDPOINT`, `AUTH_REFRESH_ENDPOINT`, `AUTH_LOGOUT_ENDPOINT`
- Devices: `DEVICES_REGISTER_ENDPOINT`, `DEVICES_CHECK_ENDPOINT`, `DEVICES_HEARTBEAT_ENDPOINT`
- Sync: `SYNC_ALLOWLIST_ENDPOINT`, `SYNC_MANUAL_REASONS_ENDPOINT`
- Events: `EVENTS_ENDPOINT`, `EVENTS_BATCH_ENDPOINT`
- Vehicles/permits: `VEHICLES_LOOKUP_ENDPOINT`, `PERMITS_TEMPORARY_ENDPOINT`
- `GATE_ID`, `LANE_ID`, `DIRECTION` (`ENTRY` or `EXIT`) — the gate/lane the server returns from `/devices/check` overrides the local values at sign-in
- `CAMERAS` — JSON list of cameras with roles (`plate` or `unused`); edited from
  **Settings → Cameras**. The flat `CAMERA_MODE` / `CAMERA_INDEX` /
  `CAMERA_RTSP_URL` keys are derived from the `plate` entry and are what the
  camera service actually opens.
- `ALPR_ROI` — optional read zone `x,y,w,h` (fractions 0–1) so the OCR only
  looks where plates appear
- `AUTO_ALLOW_SECONDS` — GREEN countdown before auto-confirm (0 disables)
- `DEVICE_NAME` — shown in the portal's device list
- `EVIDENCE_DIR` (optional, defaults to app data dir)
- `SYNC_INTERVAL_SECONDS`
- `ENV_MODE` (`DEV` or `PROD`)

Switching from mock to real API is a config-only change (base URL/endpoints). No code changes required.

## Offline Mode
- Every event is stored in `event_queue` first with `synced=0`.
- Sync worker pushes unsynced events when online.
- Allowlist is cached locally and refreshed on sync. A delta sync applies both
  the `items` upserts and the `deleted` revocations; a full sync (no
  `since_version`) replaces the cache outright.
- Cached permits whose `valid_to` has passed read as `EXPIRED`, offline included.
- If API calls fail, the app marks offline and retries with backoff.
- “Sync Now” triggers immediate pull/push without blocking the UI.
- If `/devices/check` is unreachable at sign-in the app enters an explicitly
  flagged offline mode (yellow banner). If the server answers
  `registered: false`, login is blocked.

## Plate Handling
All plates are normalized to one canonical form — uppercase, alphanumeric only
(`abc-1234` → `ABC1234`) — by `smart_gate/utils/plates.py`. The ALPR pipeline,
the cache, lookups and event payloads all use it, and the server stores the
same form.

## Traffic-Light Decision States
When the ALPR commits a plate it is classified against the local cache (with an
online `/vehicles/lookup` fallback) and the camera section is driven into one of
three states — a thick coloured border around the video plus a banner carrying
the plate, owner and relationship. The classifier lives in
`services/decision_state.py` and is pure logic (no Qt), so it is unit-tested
directly.

| State | When | Behaviour |
|---|---|---|
| **GREEN** | recognized, `ALLOWED`, inside its validity window | Counts down `AUTO_ALLOW_SECONDS` (default 5) then auto-confirms ALLOW with `decision_source="AUTO"`. A **STOP** button aborts the countdown and returns to the manual flow. Set `AUTO_ALLOW_SECONDS=0` to disable auto-continue. |
| **RED** | `BLACKLISTED` or `DENIED` | Never auto-anything. `BLACKLISTED` loops `assets/sounds/alarm.wav` until **Acknowledge alarm** is pressed; `DENIED` is red but silent. The reason-and-note override flow is unchanged. |
| **ORANGE** | plate unknown (not cached / 404), permit expired, or permit not yet valid | Offers **Register vehicle**. The reason is shown ("Permit expired …"). |

The state resets — border cleared, countdown cancelled, sound stopped — when a
decision is submitted, the guard cancels, or the ALPR commits a *different*
plate. Re-detecting the *same* plate never restarts a countdown the guard
stopped, nor re-sounds an alarm they acknowledged.

Auto-confirm is the only path that produces `decision_source="AUTO"`; a guard
pressing ALLOW/DENY always records `MANUAL`, even when the ALPR read the plate.
The auto-confirm branch in `AppWindow._on_countdown_tick` is where the
barrier-open serial command will go.

### Alarm sound
Played with `QtMultimedia.QSoundEffect` on an infinite loop. A machine with no
audio device (headless kiosk, no PulseAudio session) logs a warning and still
shows the red state — audio is an enhancement, never a prerequisite.

## On-the-Spot Registration
The ORANGE state and the toolbar's **Register Vehicle** button open a modal
dialog (plate, owner name/phone, vehicle make/model/colour, note, validity of
1/3/7/30 days) that calls `POST /vehicles/register-visitor` on a worker thread.

**Online-only by design:** if the app is offline, or the call fails with a
network error, nothing is written locally — the guard is told registration needs
a connection and pointed at the temporary-permit flow, which is explicitly the
offline path. On success the returned vehicle is cached immediately so the next
detection of that plate goes GREEN without waiting for a sync. A 409 (the plate
is blacklisted) switches straight into the RED alarm state.

## Barrier Controller (USB or Bluetooth)
An ALLOW always flashes the on-screen **BARRIER OPEN SIGNAL**. With a controller
board configured it also sends `OPEN` down a two-way link and shows what came
back in the status strip (`Barrier: OPEN acknowledged`, or a red
`NO ACK for OPEN — open manually`). The board can talk first too: `EVENT`
lines (limit switches, manual button, faults) show up as they arrive.

- Protocol, transports and the reconnect/ack rules: `services/barrier_link.py`
- Deployed firmware (Arduino UNO + HC-05/06 + stepper driver, v3.1):
  `firmware/arduino_uno_stepper/arduino_uno_stepper.ino`
- Reference ESP32 firmware (USB serial + Bluetooth Classic SPP, one handler):
  `firmware/esp32_barrier/esp32_barrier.ino`
- Settings → **Barrier Controller**, or in `.env`: `BARRIER_TRANSPORT`
  (`none` / `serial` / `bluetooth`), `BARRIER_SERIAL_PORT`, `BARRIER_BAUD`,
  `BARRIER_BT_MAC`, `BARRIER_BT_CHANNEL`
- **Auto-close** (until the gate has a closing sensor): `BARRIER_AUTO_CLOSE_SECONDS`
  / Settings → *Auto-close after*. The app sends `CLOSE` that many seconds
  after the barrier was confirmed open (`ACK OPEN` or the board's `EVENT
  OPENED`); another OPEN restarts the countdown, `EVENT CLOSED` cancels it.
  0 = never (default). The **Close barrier** button in the status strip sends
  `CLOSE` at once (the car is through, no need to wait), which also cancels
  the countdown.
- **Board parameters**: `BARRIER_TUNING` / Settings → *Board parameters*, e.g.
  `STEPDELAY=80`. Sent to the board as `SET STEPDELAY 80` on every connect, so
  the firmware keeps its compiled defaults and the app owns the overrides.
  The board answers `ACK SET STEPDELAY 80` or `ERR RANGE`. Try a value from the
  check tool first: `scripts/barrier_check.py serial --port COM5 --send "SET STEPDELAY 80"`.
- Acceptance check with the app's own link code:

```bash
.venv/bin/python scripts/barrier_check.py list
.venv/bin/python scripts/barrier_check.py serial --port /dev/ttyUSB0
.venv/bin/python scripts/barrier_check.py bluetooth --mac AA:BB:CC:DD:EE:FF
.venv/bin/python scripts/barrier_check.py selftest     # no hardware needed
```

The signal is a convenience, never an authority: an unacknowledged `OPEN` is
reported, the decision stands, and the guard keeps manual control.

## Security Notes
- The access token is kept in memory only (`services/token_store.py`) and is
  refreshed proactively at ~80% of its 900 s TTL.
- The refresh token is still persisted in SQLite — see the `TODO(security)`
  in `repositories/device_repo.py`; it must move to the OS keyring before
  production.

## Bundling (PyInstaller)

The station bundle is one folder: Qt, OpenCV, ONNX Runtime + the plate
detector, PaddlePaddle + PaddleOCR with the OCR models, sounds and logo. No
Python install, no internet for the first plate read.

**Windows (recommended path): GitHub Actions.** Actions → *Windows build* →
*Run workflow*, then download the `smart-gate-windows` artifact. The workflow
installs `requirements-windows.txt`, runs PyInstaller, executes
`smart-gate.exe --selfcheck` (must read the sample plate) and zips the folder
with a `.env` from `.env.example`, `README.txt` and `Smart-Gate-selfcheck.cmd`.

**Windows, on a Windows PC:**

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
```

**Linux / macOS:**

```bash
pip install pyinstaller==6.11.1
pyinstaller --noconfirm --clean smart_gate.spec
dist/smart-gate/smart-gate --selfcheck      # SELFCHECK OK
```

Notes:
- `--selfcheck` loads detector + OCR and reads `assets/selfcheck/plate_65326A.jpg`;
  it writes `selfcheck.log` next to the executable (a windowed build has no console).
- A packaged app reads `.env` next to the executable first, then the usual
  locations. Everything in it can also be changed in Settings.
- `packaging/pyi_rth_paddle.py` is required: PaddlePaddle locates its native
  libraries through `site`, which a frozen app does not initialise.
- Build on the target OS. The bundle is large (~1.2 GB); PaddlePaddle is most of it.

## Camera Selection Notes
- USB cameras use `CAMERA_INDEX`. You may need to try `0`, `1`, etc.
- RTSP cameras use `CAMERA_RTSP_URL`. Example: `rtsp://user:pass@ip:554/stream`
- Hikvision: use the **main stream** (`/Streaming/Channels/101`) at 1920x1080,
  not the sub-stream — the 640x360 sub-stream default is too small for OCR.
- `FIELD_TEST.md` is the step-by-step checklist for a live camera test,
  including `scripts/plate_lab.py live` for watching detections without the UI.

## Tests
Run tests:

```bash
pytest -q
```

## App Data Locations
- Linux: `~/.local/share/SmartGate`
- macOS: `~/Library/Application Support/SmartGate`
- Windows: `%APPDATA%/University/SmartGate`

## Mock API
See `API_REFERENCE.md` for mock server contract details and seed credentials.

## UI Notes
- Top bar shows Online/Offline, user, gate/lane, Sync Now, Settings, Logout.
- Plate “Check Status” uses local cache first; optional online lookup.
- Not found actions: “Sync then re-check” or “Add Temporary Permit”.
- Local presence hint shows last known INSIDE/OUTSIDE per plate (local-only).

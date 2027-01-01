SIT Smart Gate - Windows station
================================

1. Unzip this folder anywhere, for example C:\SmartGate.
   Keep all files together. Do not move smart-gate.exe out of the folder.

2. Open the file named ".env" in Notepad and check the settings:
     API_BASE_URL / AUTH_MODE / PORTAL_SSO_URL   the SIT portal
     GATE_ID / LANE_ID / DIRECTION               this lane
     CAMERA_RTSP_URL                             this lane's camera
     BARRIER_TRANSPORT                           none, serial or bluetooth
   Every setting can also be changed later inside the app: Settings button.

3. Double-click "Smart-Gate-selfcheck.cmd" once. It loads the plate reader
   and reads a sample plate. It must end with "SELFCHECK OK".

4. Double-click smart-gate.exe to start. Right-click > Send to > Desktop
   to make a shortcut.

Where things are stored (per Windows user):
   %APPDATA%\University\SmartGate\logs\app.log     the log, first place to look
   %APPDATA%\University\SmartGate\                 database, evidence photos

First start needs internet to reach the portal for sign-in. The plate reader
works fully offline: all models are inside this folder.

Barrier: the app opens it on every ALLOW and closes it after the "Auto-close
after" seconds set in Settings. The "Close barrier" button in the status strip
closes it at once. "Board parameters" (for example STEPDELAY=80) are sent to
the board every time it connects.

Barrier over Bluetooth on Windows: pair the controller in Settings >
Bluetooth, then either use BARRIER_TRANSPORT=bluetooth with its MAC, or the
"Outgoing" COM port Windows created with BARRIER_TRANSPORT=serial and
BARRIER_SERIAL_PORT=COMx.

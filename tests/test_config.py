from pathlib import Path

from smart_gate.utils.cameras import (
    ROLE_PLATE,
    ROLE_UNUSED,
    CameraSource,
    camera_for_role,
)
from smart_gate.utils.config import (
    DEFAULT_ENDPOINTS,
    ENDPOINT_ENV_VARS,
    load_config,
    save_config,
)


def test_load_config_from_env_file(monkeypatch, tmp_path: Path):
    env_path = tmp_path / "app.env"
    env_path.write_text(
        "API_BASE_URL=http://example.com\n"
        "GATE_ID=G1\n"
        "LANE_ID=L1\n"
        "DIRECTION=EXIT\n"
        "CAMERA_MODE=RTSP\n"
        "CAMERA_INDEX=2\n"
        "CAMERA_RTSP_URL=rtsp://test\n"
        "SYNC_INTERVAL_SECONDS=15\n"
        "ENV_MODE=PROD\n"
    )
    monkeypatch.setenv("APP_CONFIG_PATH", str(env_path))

    config = load_config()
    assert config.api_base_url == "http://example.com"
    assert config.gate_id == "G1"
    assert config.lane_id == "L1"
    assert config.direction == "EXIT"
    assert config.camera_mode == "RTSP"
    assert config.camera_index == 2
    assert config.camera_rtsp_url == "rtsp://test"
    assert config.sync_interval_seconds == 15
    assert config.env_mode == "PROD"


def test_save_config_persists_every_endpoint_override(monkeypatch, tmp_path: Path):
    """save_config used to write back only 8 of the endpoint keys, silently
    resetting AUTH_DESKTOP_*/AUTH_REFRESH/DEVICES_CHECK/EVENTS_BATCH on the
    first Settings save."""
    env_path = tmp_path / "app.env"
    overrides = {
        env_var: f"/custom{DEFAULT_ENDPOINTS[key]}"
        for key, env_var in ENDPOINT_ENV_VARS.items()
    }
    env_path.write_text(
        "API_BASE_URL=http://example.com\n"
        + "".join(f"{k}={v}\n" for k, v in overrides.items())
    )
    monkeypatch.setenv("APP_CONFIG_PATH", str(env_path))

    config = load_config()
    assert config.endpoints["AUTH_DESKTOP_START"] == "/custom/auth/desktop/start"

    save_config(config)
    reloaded = load_config()

    assert reloaded.endpoints == config.endpoints
    for key in ENDPOINT_ENV_VARS:
        assert reloaded.endpoints[key] == f"/custom{DEFAULT_ENDPOINTS[key]}"


def test_endpoint_env_vars_cover_every_default():
    assert set(ENDPOINT_ENV_VARS) == set(DEFAULT_ENDPOINTS)


def test_the_portal_contract_is_exactly_the_gate_endpoints():
    """The plate-only build talks to the portal through these and nothing
    else. A new endpoint here is a contract change for the portal team."""
    assert set(DEFAULT_ENDPOINTS) == {
        "AUTH_LOGIN", "AUTH_DESKTOP_START", "AUTH_DESKTOP_EXCHANGE",
        "AUTH_REFRESH", "AUTH_LOGOUT",
        "DEVICES_REGISTER", "DEVICES_CHECK", "DEVICES_HEARTBEAT",
        "SYNC_ALLOWLIST", "SYNC_MANUAL_REASONS",
        "EVENTS", "EVENTS_BATCH",
        "VEHICLES_LOOKUP", "PERMITS_TEMPORARY", "VEHICLES_REGISTER_VISITOR",
    }


def test_bad_int_values_fall_back_to_defaults(monkeypatch, tmp_path: Path):
    """A typo in the config must not stop the gate from starting."""
    env_path = tmp_path / "app.env"
    env_path.write_text(
        "CAMERA_INDEX=not-a-number\nSYNC_INTERVAL_SECONDS=\nAUTO_ALLOW_SECONDS=soon\n"
    )
    monkeypatch.setenv("APP_CONFIG_PATH", str(env_path))

    config = load_config()

    assert config.camera_index == 0
    assert config.sync_interval_seconds == 10
    assert config.auto_allow_seconds == 5


def test_auto_allow_seconds_round_trips(monkeypatch, tmp_path: Path):
    env_path = tmp_path / "app.env"
    env_path.write_text("AUTO_ALLOW_SECONDS=8\n")
    monkeypatch.setenv("APP_CONFIG_PATH", str(env_path))

    config = load_config()
    assert config.auto_allow_seconds == 8

    config.auto_allow_seconds = 0        # 0 disables auto-continue
    save_config(config)
    assert load_config().auto_allow_seconds == 0


def test_negative_auto_allow_seconds_is_clamped_to_disabled(monkeypatch, tmp_path: Path):
    env_path = tmp_path / "app.env"
    env_path.write_text("AUTO_ALLOW_SECONDS=-3\n")
    monkeypatch.setenv("APP_CONFIG_PATH", str(env_path))

    assert load_config().auto_allow_seconds == 0


def test_leftover_attendance_keys_are_ignored(monkeypatch, tmp_path: Path):
    """A .env written by the face-attendance build still carries FACE_* and
    TTS_* keys. They must be ignored, and not written back on save."""
    env_path = tmp_path / "app.env"
    env_path.write_text(
        "FACE_ATTENDANCE_ENABLED=true\nFACE_CAMERA_INDEX=1\nTTS_VOICE=zira\n"
        "SYNC_STAFF_ROSTER_ENDPOINT=/sync/staff-roster\n"
        "CAMERA_INDEX=3\n"
    )
    monkeypatch.setenv("APP_CONFIG_PATH", str(env_path))

    config = load_config()
    assert config.camera_index == 3
    assert not hasattr(config, "face_attendance_enabled")

    save_config(config)
    text = env_path.read_text()
    assert "FACE_" not in text and "TTS_" not in text and "STAFF" not in text


# ── Camera sources ────────────────────────────────────────────────────


def test_a_config_without_the_cameras_key_derives_it_from_the_old_settings(
    monkeypatch, tmp_path: Path
):
    """Every station upgrading from the single-camera settings lands here. The
    upgrade must be a no-op: it has to keep running the camera it was running."""
    env_path = tmp_path / "app.env"
    env_path.write_text(
        "CAMERA_MODE=RTSP\nCAMERA_RTSP_URL=rtsp://cam/1\nCAMERA_INDEX=0\n"
    )
    monkeypatch.setenv("APP_CONFIG_PATH", str(env_path))

    config = load_config()

    assert len(config.cameras) == 1
    plate = camera_for_role(config.cameras, ROLE_PLATE)
    assert plate.kind == "RTSP" and plate.url == "rtsp://cam/1"
    # And the flat fields the camera service reads are untouched.
    assert config.camera_mode == "RTSP"
    assert config.camera_rtsp_url == "rtsp://cam/1"


def test_the_camera_list_round_trips_and_drives_the_flat_fields(
    monkeypatch, tmp_path: Path
):
    """camera_service reads the flat fields, so a list that disagreed with them
    would show one camera and open another."""
    monkeypatch.setenv("APP_CONFIG_PATH", str(tmp_path / "app.env"))
    config = load_config()
    config.cameras = [
        CameraSource("c1", "Spare", "USB", 4, "", ROLE_UNUSED),
        CameraSource("c2", "Lane", "RTSP", 0, "rtsp://lane/1", ROLE_PLATE),
    ]

    save_config(config)
    reloaded = load_config()

    assert [c.id for c in reloaded.cameras] == ["c1", "c2"]
    assert reloaded.camera_mode == "RTSP"
    assert reloaded.camera_rtsp_url == "rtsp://lane/1"


def test_a_corrupt_cameras_line_falls_back_instead_of_crashing(
    monkeypatch, tmp_path: Path
):
    """The file is hand-editable on a gate PC."""
    env_path = tmp_path / "app.env"
    env_path.write_text("CAMERA_INDEX=1\nCAMERAS=[{oops\n")
    monkeypatch.setenv("APP_CONFIG_PATH", str(env_path))

    config = load_config()

    assert len(config.cameras) == 1            # rebuilt from the legacy keys
    assert config.camera_index == 1


def test_the_cameras_line_never_wraps(monkeypatch, tmp_path: Path):
    """One key per line is the whole format; a wrapped value would be
    unparseable on the next load."""
    monkeypatch.setenv("APP_CONFIG_PATH", str(tmp_path / "app.env"))
    config = load_config()
    config.cameras = [
        CameraSource(f"c{i}", f"Camera {i}", "USB", i, "", ROLE_UNUSED)
        for i in range(6)
    ]

    save_config(config)

    camera_lines = [
        line
        for line in (tmp_path / "app.env").read_text().splitlines()
        if line.startswith("CAMERAS=")
    ]
    assert len(camera_lines) == 1
    assert load_config().cameras[3].name == "Camera 3"


# ── Barrier controller link ──────────────────────────────────────────


def test_the_barrier_defaults_to_the_indicator_only(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_CONFIG_PATH", str(tmp_path / "app.env"))
    config = load_config()
    assert config.barrier_transport == "none"
    assert config.barrier_baud == 115200
    assert config.barrier_bt_channel == 1
    assert config.barrier_auto_close_seconds == 0, "the sensor closes by default"


def test_barrier_settings_round_trip_through_the_env_file(monkeypatch, tmp_path):
    path = tmp_path / "app.env"
    path.write_text(
        "BARRIER_TRANSPORT=bluetooth\nBARRIER_BT_MAC=aa:bb:cc:dd:ee:ff\n"
        "BARRIER_BT_CHANNEL=2\nBARRIER_SERIAL_PORT=COM7\nBARRIER_BAUD=57600\n"
        "BARRIER_AUTO_CLOSE_SECONDS=12\nBARRIER_TUNING=STEPDELAY=80 MAXRUN=15000\n"
    )
    monkeypatch.setenv("APP_CONFIG_PATH", str(path))
    config = load_config()
    assert config.barrier_transport == "bluetooth"
    assert config.barrier_bt_mac == "AA:BB:CC:DD:EE:FF"
    assert config.barrier_bt_channel == 2
    assert config.barrier_serial_port == "COM7"
    assert config.barrier_baud == 57600
    assert config.barrier_auto_close_seconds == 12
    assert config.barrier_tuning == "STEPDELAY=80 MAXRUN=15000"

    save_config(config)
    text = path.read_text()
    assert "BARRIER_TRANSPORT=bluetooth" in text
    assert "BARRIER_BT_MAC=AA:BB:CC:DD:EE:FF" in text
    assert "BARRIER_AUTO_CLOSE_SECONDS=12" in text
    assert "BARRIER_TUNING=STEPDELAY=80 MAXRUN=15000" in text


def test_a_negative_auto_close_means_off(monkeypatch, tmp_path):
    path = tmp_path / "app.env"
    path.write_text("BARRIER_AUTO_CLOSE_SECONDS=-5\n")
    monkeypatch.setenv("APP_CONFIG_PATH", str(path))
    assert load_config().barrier_auto_close_seconds == 0


def test_an_unknown_barrier_transport_falls_back_to_none(monkeypatch, tmp_path):
    path = tmp_path / "app.env"
    path.write_text("BARRIER_TRANSPORT=zigbee\n")
    monkeypatch.setenv("APP_CONFIG_PATH", str(path))
    assert load_config().barrier_transport == "none"

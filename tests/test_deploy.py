"""The service unit and installer are only text here; these tests pin what must not drift."""
import pathlib
import subprocess

ROOT = pathlib.Path(__file__).parent.parent
UNIT = (ROOT / "deploy" / "record-pi.service").read_text()
INSTALL = (ROOT / "deploy" / "install.sh").read_text()


def test_the_unit_runs_the_installed_command_restarts_and_waits_for_the_network():
    assert "ExecStart=/opt/record-pi/venv/bin/record-pi run" in UNIT
    assert "Restart=always" in UNIT and "After=network-online.target" in UNIT and "Wants=network-online.target" in UNIT
    assert "User=record-pi" in UNIT and "SupplementaryGroups=audio" in UNIT
    assert "WantedBy=multi-user.target" in UNIT


def test_the_installer_is_valid_shell_with_unix_line_endings():
    for name in ("install.sh", "record-pi.service"):
        assert b"\r" not in (ROOT / "deploy" / name).read_bytes()
    assert INSTALL.startswith("#!/usr/bin/env bash\nset -euo pipefail\n")
    assert subprocess.run(["bash", "-n", str(ROOT / "deploy" / "install.sh")]).returncode == 0


def test_the_installer_never_overwrites_a_config_and_keeps_it_private():
    assert 'if [ ! -e "$CONFIG" ]' in INSTALL
    assert 'chmod 640 "$CONFIG"' in INSTALL and 'chown root:record-pi "$CONFIG"' in INSTALL


def test_git_keeps_shell_and_unit_files_with_unix_line_endings():
    attributes = (ROOT / ".gitattributes").read_text()
    assert "*.sh text eol=lf" in attributes and "*.service text eol=lf" in attributes


KIOSK = (ROOT / "deploy" / "kiosk.sh").read_text()
KIOSK_UNIT = (ROOT / "deploy" / "foreground-kiosk.service").read_text()
LAUNCH = (ROOT / "deploy" / "kiosk-launch.sh").read_text()


def test_the_kiosk_scripts_are_valid_shell_with_unix_line_endings():
    for name in ("kiosk.sh", "kiosk-launch.sh", "foreground-kiosk.service"):
        assert b"\r" not in (ROOT / "deploy" / name).read_bytes()
    for name in ("kiosk.sh", "kiosk-launch.sh"):
        assert (ROOT / "deploy" / name).read_text().startswith("#!/usr/bin/env bash\nset -euo pipefail\n")
        assert subprocess.run(["bash", "-n", str(ROOT / "deploy" / name)]).returncode == 0


def test_the_kiosk_runs_chromium_in_cage_on_tty1_and_comes_back_after_a_crash():
    assert "ExecStart=/usr/bin/cage -- /usr/local/lib/record-pi/kiosk-launch" in KIOSK_UNIT
    assert "Restart=always" in KIOSK_UNIT and "User=kiosk" in KIOSK_UNIT
    assert "TTYPath=/dev/tty1" in KIOSK_UNIT and "Conflicts=getty@tty1.service" in KIOSK_UNIT
    assert "PAMName=login" in KIOSK_UNIT
    assert "EnvironmentFile=/etc/record-pi/kiosk.env" in KIOSK_UNIT
    assert "WantedBy=graphical.target" in KIOSK_UNIT


def test_the_launcher_waits_for_foreground_and_opens_it_in_kiosk_mode():
    assert 'until curl -fsS -o /dev/null --max-time 5 "$KIOSK_URL"' in LAUNCH
    assert "--kiosk" in LAUNCH and '"$KIOSK_URL"' in LAUNCH
    assert "exec " in LAUNCH


def test_the_kiosk_installer_checks_the_address_and_turns_off_blanking():
    assert "https\\?://" in KIOSK or "http://*|https://*" in KIOSK
    assert "consoleblank=0" in KIOSK
    assert "systemctl set-default graphical.target" in KIOSK


def _blank_cursor_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("blank_cursor", ROOT / "deploy" / "blank-cursor.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_kiosk_gets_an_invisible_cursor_theme_for_cage_and_chromium():
    assert 'python3 "$SOURCE/deploy/blank-cursor.py" /home/kiosk/.icons/default' in KIOSK
    assert KIOSK.index("useradd") < KIOSK.index("blank-cursor.py")
    assert "Environment=XCURSOR_THEME=default XCURSOR_SIZE=24" in KIOSK_UNIT


def test_every_cursor_in_the_blank_theme_is_one_transparent_pixel(tmp_path):
    import ctypes
    import ctypes.util

    blank = _blank_cursor_module()
    blank.write_theme(str(tmp_path / "default"))
    blank.write_theme(str(tmp_path / "default"))   # running kiosk.sh again replaces it without failing
    cursors = tmp_path / "default" / "cursors"
    assert {"default", "left_ptr", "pointer", "text", "wait", "grab"} <= {p.name for p in cursors.iterdir()}
    assert (tmp_path / "default" / "index.theme").read_text().startswith("[Icon Theme]")

    name = ctypes.util.find_library("Xcursor")
    if name is None:
        import pytest
        pytest.skip("libXcursor is not installed to read the file back")

    class Image(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint32), ("size", ctypes.c_uint32), ("width", ctypes.c_uint32),
                    ("height", ctypes.c_uint32), ("xhot", ctypes.c_uint32), ("yhot", ctypes.c_uint32),
                    ("delay", ctypes.c_uint32), ("pixels", ctypes.POINTER(ctypes.c_uint32))]

    xcursor = ctypes.CDLL(name)
    xcursor.XcursorFilenameLoadImage.restype = ctypes.POINTER(Image)
    xcursor.XcursorFilenameLoadImage.argtypes = [ctypes.c_char_p, ctypes.c_int]
    for cursor in ("default", "left_ptr", "pointer"):
        image = xcursor.XcursorFilenameLoadImage(str(cursors / cursor).encode(), 24)
        assert image, cursor
        assert (image.contents.width, image.contents.height, image.contents.pixels[0]) == (1, 1, 0)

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

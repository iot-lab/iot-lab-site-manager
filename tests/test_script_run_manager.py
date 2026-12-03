# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import os
from unittest.mock import MagicMock, patch

import pytest

from app.core.config import Settings
from app.managers.script_run_manager import ScriptRunManager


@pytest.fixture
def settings(tmp_path):
    return Settings(
        site="grenoble",
        dns_domain="iot-lab.info",
        oar_api_url="http://localhost:8008",
        host_ssh="frontend.grenoble.iot-lab.info",
        user_ssh="iotlab",
        host_nfs="localhost",
        experiments_home_path=str(tmp_path / "experiments"),
        users_home_path=str(tmp_path / "users") + "/",
        firmwares_path=str(tmp_path / "fw"),
        script_tools_path="/opt/tools/",
        script_run_path="/var/run/scripts/",
    )


@pytest.fixture
def manager(settings):
    with patch("app.managers.script_run_manager.SshClient"):
        m = ScriptRunManager(settings)
        m._ssh = MagicMock()
        return m


HOST = "frontend.grenoble.iot-lab.info"


def _mock_session(manager):
    """All commands of one operation run on a single SSH session."""
    manager._ssh = MagicMock()
    return manager._ssh.session.return_value.__enter__.return_value


# ---------------------------------------------------------------------------
# _write_conf_file
# ---------------------------------------------------------------------------


def test_write_conf_file_basic(manager):
    path = manager._write_conf_file(42, "alice", "run.sh", "")
    try:
        with open(path) as f:
            content = f.read()
        assert "EXP_ID=42" in content
        assert "USER=alice" in content
        assert "SCRIPT_NAME=run.sh" in content
        assert "SCRIPT_CONFIG_PATH=" in content
        assert "SCRIPT_CONFIG_NAME=" in content
    finally:
        os.unlink(path)


def test_write_conf_file_with_config(manager):
    path = manager._write_conf_file(7, "bob", "exp.sh", "exp.cfg")
    try:
        with open(path) as f:
            content = f.read()
        assert "SCRIPT_CONFIG_NAME=exp.cfg" in content
        assert "SCRIPT_CONFIG_PATH=" in content
        assert "exp.cfg" in content
    finally:
        os.unlink(path)


def test_write_conf_file_contains_logfile_path(manager):
    path = manager._write_conf_file(99, "carol", "s.sh", "")
    try:
        with open(path) as f:
            content = f.read()
        assert "carol" in content
        assert "99" in content
        # Under USERS_HOME_PATH (the Java users.home.path), not a fixed /home
        home = manager._users_home
        assert f"SCRIPT_LOGFILE={home}carol/.iot-lab/99/run_script.log" in content
    finally:
        os.unlink(path)


# ---------------------------------------------------------------------------
# _save_tmp
# ---------------------------------------------------------------------------


def test_save_tmp_writes_bytes(manager):
    data = b"\x7fELF binary content"
    path = ScriptRunManager._save_tmp(data)
    try:
        assert os.path.isfile(path)
        with open(path, "rb") as f:
            assert f.read() == data
    finally:
        os.unlink(path)


# ---------------------------------------------------------------------------
# setup — script only (no config)
# ---------------------------------------------------------------------------


def test_setup_script_only(manager):
    session = _mock_session(manager)
    script_files = {"script": ("run.sh", b"#!/bin/sh\necho hi")}
    manager.setup(42, "alice", script_files)

    # one SSH connection for the whole setup
    manager._ssh.session.assert_called_once()
    # sftp calls: script conf file + script itself = 2
    assert session.sftp.call_count == 2
    # commands: create_dirs (x2) + teardown (x3) + chown conf + chown script + run
    assert session.exec.call_count == 8

    # check the run_script start command is issued
    cmds = [c[0][0] for c in session.exec.call_args_list]
    assert any("start" in cmd and "42" in cmd for cmd in cmds)


def test_create_dirs_chowns_script_run_path(manager):
    """The recursive chown must target the script run root directory,
    not a string with trailing characters stripped."""
    session = MagicMock()
    manager._create_dirs(session)
    cmds = [c[0][0] for c in session.exec.call_args_list]
    assert "chown -R senslabeh /var/run/scripts/" in cmds


def test_setup_no_script_key_does_nothing(manager):
    manager.setup(42, "alice", {})
    manager._ssh.session.assert_not_called()


def test_setup_with_script_config(manager):
    session = _mock_session(manager)
    script_files = {
        "script": ("run.sh", b"#!/bin/sh"),
        "scriptconfig": ("run.cfg", b"KEY=val"),
    }
    manager.setup(42, "alice", script_files)

    # sftp calls: config + conf file + script = 3
    assert session.sftp.call_count == 3
    sftp_remote_names = [c[0][2] for c in session.sftp.call_args_list]
    assert "42-config" in sftp_remote_names


def test_setup_cleans_up_tmp_files_on_success(manager):
    """All local tmp files must be deleted after a successful setup."""
    created = []
    real_save = ScriptRunManager._save_tmp

    @staticmethod
    def _recording_save(data):
        p = real_save(data)
        created.append(p)
        return p

    manager._save_tmp = _recording_save
    _mock_session(manager)
    script_files = {
        "script": ("run.sh", b"#!/bin/sh"),
        "scriptconfig": ("run.cfg", b"cfg"),
    }
    manager.setup(42, "alice", script_files)
    for p in created:
        assert not os.path.exists(p), f"tmp file not cleaned: {p}"


def test_setup_cleans_up_script_on_exception(manager):
    """Script tmp file is deleted even when the script sftp upload fails."""
    created = []
    real_save = ScriptRunManager._save_tmp

    def _recording_save(data):
        p = real_save(data)
        created.append(p)
        return p

    manager._save_tmp = _recording_save
    session = _mock_session(manager)
    # conf sftp succeeds, script sftp raises
    session.sftp.side_effect = [None, RuntimeError("sftp fail")]
    script_files = {"script": ("run.sh", b"#!/bin/sh")}
    with pytest.raises(RuntimeError):
        manager.setup(42, "alice", script_files)
    for p in created:
        assert not os.path.exists(p)


# ---------------------------------------------------------------------------
# teardown
# ---------------------------------------------------------------------------


def test_teardown_issues_stop_and_rm(manager):
    session = _mock_session(manager)
    manager.teardown(42)
    cmds = [c[0][0] for c in session.exec.call_args_list]
    assert any("stop" in cmd and "42" in cmd for cmd in cmds)
    assert any("/bin/rm" in cmd for cmd in cmds)
    # both script and conf paths removed
    rm_cmds = [cmd for cmd in cmds if "/bin/rm" in cmd]
    assert len(rm_cmds) == 2


# ---------------------------------------------------------------------------
# get_status
# ---------------------------------------------------------------------------


def test_get_status_returns_ssh_output(manager):
    manager._ssh.exec_ssh.return_value = "running"
    result = manager.get_status(42)
    assert result == "running"
    cmd = manager._ssh.exec_ssh.call_args[0][1]
    assert "status" in cmd
    assert "42" in cmd


def test_no_frontend_refuses_scripts(settings):
    """Empty HOST_SSH (local testbed): no user scripts, no SSH"""
    from app.managers.script_run_manager import ScriptRunnerDisabledError

    settings.host_ssh = ""
    with patch("app.managers.script_run_manager.SshClient"):
        manager = ScriptRunManager(settings)
    manager._ssh = MagicMock()
    assert not manager.enabled
    with pytest.raises(ScriptRunnerDisabledError):
        manager.setup(42, "alice", {"script": ("run.sh", b"#!/bin/sh")})
    with pytest.raises(ScriptRunnerDisabledError):
        manager.get_status(42)
    manager.setup(42, "alice", {})
    manager.teardown(42)
    manager._ssh.session.assert_not_called()
    manager._ssh.exec_ssh.assert_not_called()

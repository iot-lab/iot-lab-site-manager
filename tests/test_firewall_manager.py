import os
from unittest.mock import MagicMock, patch

import pytest

from app.core.config import Settings
from app.managers.firewall_manager import FirewallManager


@pytest.fixture
def settings(tmp_path):
    return Settings(
        site="grenoble",
        dns_domain="iot-lab.info",
        oar_api_url="http://localhost:8008",
        host_ssh="frontend.grenoble.iot-lab.info",
        user_ssh="iotlab",
        host_nfs="localhost",
        network_interface="tap0",
        experiments_home_path=str(tmp_path / "experiments"),
        users_home_path=str(tmp_path / "users") + "/",
        firmwares_path=str(tmp_path / "fw"),
    )


@pytest.fixture
def manager(settings):
    with patch("app.managers.firewall_manager.SshClient"):
        return FirewallManager(settings)


def _resource(ip, ports):
    r = MagicMock()
    r.get_firewall_ports.return_value = [(ip, p) for p in ports]
    return r


def _mock_session(manager):
    """All commands of one operation run on a single SSH session."""
    manager._ssh = MagicMock()
    session = manager._ssh.session.return_value.__enter__.return_value
    # run() gives the exit status (logged) and the output
    session.run.return_value = (0, "")
    return session


# ---------------------------------------------------------------------------
# _create_iptables_script
# ---------------------------------------------------------------------------


def test_create_iptables_script_append(manager):
    ports = [[("10.0.0.1", 20000), ("10.0.0.1", 30000)]]
    path = manager._create_iptables_script(42, "alice", ports, append=True)
    try:
        with open(path) as f:
            content = f.read()
        assert "#!/bin/sh" in content
        assert "-A OUTPUT" in content
        assert "--dport 20000" in content
        assert "--dport 30000" in content
        assert "--uid-owner alice" in content
        assert "tap0" in content
    finally:
        os.unlink(path)


def test_create_iptables_script_delete(manager):
    ports = [[("10.0.0.1", 5000)]]
    path = manager._create_iptables_script(42, "bob", ports, append=False)
    try:
        with open(path) as f:
            content = f.read()
        assert "-D OUTPUT" in content
    finally:
        os.unlink(path)


def test_create_iptables_script_port_zero_omits_dport(manager):
    """Port 0 means all ports — no --dport clause."""
    ports = [[("10.0.0.2", 0)]]
    path = manager._create_iptables_script(42, "user1", ports, append=True)
    try:
        with open(path) as f:
            content = f.read()
        assert "--dport" not in content
        assert "-A OUTPUT -d 10.0.0.2 -p tcp" in content
    finally:
        os.unlink(path)


def test_create_iptables_script_multiple_resources(manager):
    ports = [
        [("10.0.0.1", 20000)],
        [("10.0.0.2", 30000), ("10.0.0.2", 0)],
    ]
    path = manager._create_iptables_script(7, "carol", ports, append=True)
    try:
        with open(path) as f:
            content = f.read()
        assert "10.0.0.1" in content
        assert "10.0.0.2" in content
        assert "--dport 20000" in content
        assert "--dport 30000" in content
    finally:
        os.unlink(path)


# ---------------------------------------------------------------------------
# setup / teardown — verify SSH calls
# ---------------------------------------------------------------------------


def test_setup_calls_ssh(manager):
    session = _mock_session(manager)
    resources = [_resource("10.0.0.1", [20000])]
    manager.setup(42, "alice", resources)
    # one SSH connection for the upload and both commands
    manager._ssh.session.assert_called_once()
    session.sftp.assert_called_once()
    # the rules script by run() (its exit status is logged), then its removal
    session.run.assert_called_once_with("/tmp/42")
    assert session.exec.call_count == 1
    cmds = [c[0][0] for c in session.run.call_args_list + session.exec.call_args_list]
    assert any("/tmp/42" in cmd for cmd in cmds)
    assert any("/bin/rm" in cmd for cmd in cmds)


def test_teardown_calls_ssh(manager):
    session = _mock_session(manager)
    captured = {}

    real_create = manager._create_iptables_script

    def _capture(*args, **kwargs):
        path = real_create(*args, **kwargs)
        with open(path) as f:
            captured["content"] = f.read()
        return path

    manager._create_iptables_script = _capture
    resources = [_resource("10.0.0.1", [20000])]
    manager.teardown(42, "alice", resources)
    session.sftp.assert_called_once()
    assert "-D OUTPUT" in captured["content"]


def test_setup_cleans_up_tmp_file(manager):
    """The local temp file must be deleted after the SSH transfer."""
    _mock_session(manager)
    tmp_paths = []

    real_create = manager._create_iptables_script

    def _recording_create(*args, **kwargs):
        p = real_create(*args, **kwargs)
        tmp_paths.append(p)
        return p

    manager._create_iptables_script = _recording_create
    resources = [_resource("10.0.0.1", [20000])]
    manager.setup(42, "alice", resources)
    assert tmp_paths
    assert not os.path.exists(tmp_paths[0])


def test_setup_cleans_up_even_on_ssh_failure(manager):
    """Temp file is deleted even when the sftp upload raises."""
    session = _mock_session(manager)
    session.sftp.side_effect = RuntimeError("sftp failed")
    tmp_paths = []
    real_create = manager._create_iptables_script

    def _recording_create(*args, **kwargs):
        p = real_create(*args, **kwargs)
        tmp_paths.append(p)
        return p

    manager._create_iptables_script = _recording_create
    resources = [_resource("10.0.0.1", [20000])]
    with pytest.raises(RuntimeError):
        manager.setup(42, "alice", resources)
    assert tmp_paths
    assert not os.path.exists(tmp_paths[0])


# ---------------------------------------------------------------------------
# shutdown
# ---------------------------------------------------------------------------


def test_shutdown_calls_iptables_restart(manager):
    manager._ssh = MagicMock()
    manager.shutdown()
    manager._ssh.exec_ssh.assert_called_once_with(
        manager._host_ssh, "/etc/init.d/iptables restart"
    )


def test_shutdown_swallows_ssh_exception(manager):
    manager._ssh = MagicMock()
    manager._ssh.exec_ssh.side_effect = RuntimeError("unreachable")
    manager.shutdown()  # must not raise

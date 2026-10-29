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
    """The rules run as one script on the connection kept open."""
    manager._ssh = MagicMock()
    session = manager._ssh.kept_session.return_value.__enter__.return_value
    # run_script() gives the exit status (logged) and the output
    session.run_script.return_value = (0, "")
    return session


# ---------------------------------------------------------------------------
# _create_iptables_script
# ---------------------------------------------------------------------------


def test_create_iptables_script_append(manager):
    ports = [[("10.0.0.1", 20000), ("10.0.0.1", 30000)]]
    content = manager._create_iptables_script(42, "alice", ports, append=True)
    assert "#!/bin/sh" in content
    assert "-A OUTPUT" in content
    assert "--dport 20000" in content
    assert "--dport 30000" in content
    assert "--uid-owner alice" in content
    assert "tap0" in content


def test_create_iptables_script_delete(manager):
    ports = [[("10.0.0.1", 5000)]]
    content = manager._create_iptables_script(42, "bob", ports, append=False)
    assert "-D OUTPUT" in content


def test_create_iptables_script_port_zero_omits_dport(manager):
    """Port 0 means all ports — no --dport clause."""
    ports = [[("10.0.0.2", 0)]]
    content = manager._create_iptables_script(42, "user1", ports, append=True)
    assert "--dport" not in content
    assert "-A OUTPUT -d 10.0.0.2 -p tcp" in content


def test_create_iptables_script_multiple_resources(manager):
    ports = [
        [("10.0.0.1", 20000)],
        [("10.0.0.2", 30000), ("10.0.0.2", 0)],
    ]
    content = manager._create_iptables_script(7, "carol", ports, append=True)
    assert "10.0.0.1" in content
    assert "10.0.0.2" in content
    assert "--dport 20000" in content
    assert "--dport 30000" in content


# ---------------------------------------------------------------------------
# setup / teardown — verify SSH calls
# ---------------------------------------------------------------------------


def test_setup_calls_ssh(manager):
    session = _mock_session(manager)
    resources = [_resource("10.0.0.1", [20000])]
    manager.setup(42, "alice", resources)
    # one script on the connection kept open: no upload, no file to remove
    manager._ssh.kept_session.assert_called_once_with(manager._host_ssh)
    (script,) = session.run_script.call_args.args
    assert "-A OUTPUT -d 10.0.0.1 -p tcp --dport 20000" in script
    session.sftp.assert_not_called()
    session.exec.assert_not_called()


def test_teardown_calls_ssh(manager):
    session = _mock_session(manager)
    resources = [_resource("10.0.0.1", [20000])]
    manager.teardown(42, "alice", resources)
    (script,) = session.run_script.call_args.args
    assert "-D OUTPUT" in script


def test_setup_ssh_failure_raised(manager):
    """A failure of the connection is the caller's (the experiment start)."""
    manager._ssh = MagicMock()
    manager._ssh.kept_session.side_effect = OSError("No route to host")
    with pytest.raises(OSError):
        manager.setup(42, "alice", [_resource("10.0.0.1", [20000])])


# ---------------------------------------------------------------------------
# shutdown
# ---------------------------------------------------------------------------


def test_shutdown_calls_iptables_restart(manager):
    manager._ssh = MagicMock()
    manager.shutdown()
    manager._ssh.close.assert_called_once()
    manager._ssh.exec_ssh.assert_called_once_with(
        manager._host_ssh, "/etc/init.d/iptables restart"
    )


def test_shutdown_swallows_ssh_exception(manager):
    manager._ssh = MagicMock()
    manager._ssh.exec_ssh.side_effect = RuntimeError("unreachable")
    manager.shutdown()  # must not raise

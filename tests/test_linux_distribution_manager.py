# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import MagicMock, patch

import pytest

from app.core.config import Settings
from app.drivers.a8 import A8Driver
from app.drivers.m3 import M3Driver
from app.managers.linux_distribution_manager import LinuxDistributionManager


@pytest.fixture
def settings(tmp_path):
    return Settings(
        site="grenoble",
        dns_domain="iot-lab.info",
        oar_api_url="http://localhost:8008",
        host_ssh="localhost",
        user_ssh="iotlab",
        host_nfs="nfs.grenoble.iot-lab.info",
        experiments_home_path=str(tmp_path / "experiments"),
        users_home_path=str(tmp_path / "users") + "/",
        firmwares_path=str(tmp_path / "fw"),
    )


@pytest.fixture
def manager(settings):
    with patch("app.managers.linux_distribution_manager.SshClient"):
        return LinuxDistributionManager(settings)


def _a8(monkeypatch, addr, ip):
    monkeypatch.setattr("app.drivers.a8.socket.gethostbyname", lambda h: ip)
    return A8Driver(addr)


def _m3(monkeypatch, addr):
    monkeypatch.setattr("app.drivers.m3.socket.gethostbyname", lambda h: "10.0.0.99")
    return M3Driver(addr)


def _mock_session(manager):
    """All commands of one operation run on a single SSH session."""
    manager._ssh = MagicMock()
    session = manager._ssh.session.return_value.__enter__.return_value
    # run() gives the exit status (logged) and the output
    session.run.return_value = (0, "")
    return session


# ---------------------------------------------------------------------------
# _collect — driver filtering
# ---------------------------------------------------------------------------


def test_collect_skips_non_a8_drivers(manager, monkeypatch):
    m3 = _m3(monkeypatch, "m3-1.grenoble.iot-lab.info")
    dist = manager._collect([m3], "start")
    assert dist == {}


def test_collect_groups_a8_by_script_path(manager, monkeypatch):
    a8a = _a8(monkeypatch, "a8-1.grenoble.iot-lab.info", "10.0.0.1")
    a8b = _a8(monkeypatch, "a8-2.grenoble.iot-lab.info", "10.0.0.2")
    dist = manager._collect([a8a, a8b], "start")
    assert len(dist) == 1
    key = next(iter(dist))
    assert "start.py" in key
    assert len(dist[key]) == 2


def test_collect_mixed_drivers(manager, monkeypatch):
    m3 = _m3(monkeypatch, "m3-1.grenoble.iot-lab.info")
    a8 = _a8(monkeypatch, "a8-1.grenoble.iot-lab.info", "10.0.0.1")
    dist = manager._collect([m3, a8], "stop")
    assert len(dist) == 1
    key = next(iter(dist))
    assert "stop.py" in key


def test_concerns_only_linux_nodes(manager, monkeypatch):
    m3 = _m3(monkeypatch, "m3-1.grenoble.iot-lab.info")
    a8 = _a8(monkeypatch, "a8-1.grenoble.iot-lab.info", "10.0.0.1")
    assert manager.concerns([m3]) is False
    assert manager.concerns([m3, a8]) is True
    assert manager.concerns([]) is False


# ---------------------------------------------------------------------------
# _exec_distributions — SSH command format
# ---------------------------------------------------------------------------


def test_exec_distributions_calls_ssh(manager):
    session = _mock_session(manager)
    distributions = {"/path/script.py /path/dist.tar.gz": ["10.0.0.1", "10.0.0.2"]}
    manager._exec_distributions(42, "alice", distributions)
    session.run.assert_called_once()
    cmd = session.run.call_args[0][0]
    assert "alice" in cmd
    assert "42_0" in cmd
    assert "10.0.0.1" in cmd
    assert "10.0.0.2" in cmd


def test_exec_distributions_empty_does_nothing(manager):
    manager._ssh = MagicMock()
    manager._exec_distributions(42, "alice", {})
    manager._ssh.session.assert_not_called()


def test_exec_distributions_multiple_script_paths(manager):
    session = _mock_session(manager)
    distributions = {
        "script_a dist_a": ["10.0.0.1"],
        "script_b dist_b": ["10.0.0.2"],
    }
    manager._exec_distributions(1, "bob", distributions)
    # one SSH connection for all distribution scripts
    manager._ssh.session.assert_called_once()
    assert session.run.call_count == 2
    cmds = [c[0][0] for c in session.run.call_args_list]
    assert any("1_0" in cmd for cmd in cmds)
    assert any("1_1" in cmd for cmd in cmds)


# ---------------------------------------------------------------------------
# setup / teardown end-to-end
# ---------------------------------------------------------------------------


def test_setup_calls_exec_distributions(manager, monkeypatch):
    session = _mock_session(manager)
    a8 = _a8(monkeypatch, "a8-1.grenoble.iot-lab.info", "10.0.0.1")
    manager.setup(42, "alice", [a8])
    session.run.assert_called_once()
    cmd = session.run.call_args[0][0]
    assert "start.py" in cmd


def test_teardown_calls_exec_distributions(manager, monkeypatch):
    session = _mock_session(manager)
    a8 = _a8(monkeypatch, "a8-1.grenoble.iot-lab.info", "10.0.0.1")
    manager.teardown(42, "alice", [a8])
    session.run.assert_called_once()
    cmd = session.run.call_args[0][0]
    assert "stop.py" in cmd


def test_setup_no_a8_no_ssh(manager, monkeypatch):
    manager._ssh = MagicMock()
    m3 = _m3(monkeypatch, "m3-1.grenoble.iot-lab.info")
    manager.setup(42, "alice", [m3])
    manager._ssh.session.assert_not_called()


def test_distribution_logs_nodes_status_and_duration(manager, caplog):
    import logging

    session = _mock_session(manager)
    session.run.return_value = (1, "err")
    with caplog.at_level(
        logging.INFO, logger="app.managers.linux_distribution_manager"
    ):
        manager._exec_distributions(
            42,
            "alice",
            {"/iotlab/images/start_stop_experiment/start.py /a.tgz": ["10.0.0.1"]},
        )
    (record,) = caplog.records
    assert record.levelno == logging.ERROR
    assert record.getMessage().startswith(
        "start.py 42_0 on nfs.grenoble.iot-lab.info for 1 node(s) ['10.0.0.1']: "
        "exit 1 in "
    )

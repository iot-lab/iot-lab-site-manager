# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Open Linux nodes without gateway (gw_type none, Jetson): driver,
registry, Linux distribution, power cycle at the stop of an experiment,
event log of the experiment, power client."""

import os
from unittest.mock import MagicMock, patch

import pytest

from app.clients import power_client
from app.clients.power_client import PowerClient, wait_node_up
from app.core.config import Settings
from app.drivers.poe_linux import PoeLinuxNodeDriver
from app.managers.experiment_manager import ExperimentManager
from app.managers.firewall_manager import FirewallManager
from app.managers.linux_distribution_manager import LinuxDistributionManager
from app.managers.script_run_manager import ScriptRunManager
from app.schemas.experiment import ExperimentSite
from app.schemas.result import CommandResult, CommandsResult
from app.services.driver_registry import DriverRegistry
from app.services.experiment_dao import ExperimentDao
from app.services.experiment_service import ExperimentService

NODE = "jetson-nano-1.devsaclay.iot-lab.info"
NODE_IP = "10.0.118.7"
EXP_SITE = ExperimentSite(owner="user1", nodes=[NODE], duration=10)


@pytest.fixture
def settings():
    return Settings(
        site="devsaclay",
        dns_domain="iot-lab.info",
        oar_api_url="http://localhost:8008",
        host_ssh="localhost",
        user_ssh="iotlab",
        host_nfs="localhost",
        host_power="192.168.14.223",
        experiments_home_path="/tmp",
        users_home_path="/tmp/users/",
        firmwares_path="/tmp/fw",
    )


@pytest.fixture
def resolve(monkeypatch):
    monkeypatch.setattr("app.drivers.poe_linux.socket.gethostbyname", lambda h: NODE_IP)


def _driver(power, boot_timeout=240, users_home=""):
    return PoeLinuxNodeDriver(
        NODE, power, "maxwell", boot_timeout, 150, users_home, os.getgid()
    )


def _power(status=0):
    power = MagicMock(spec=PowerClient)
    power.run.return_value = (status, "output")
    return power


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def test_driver_addresses(resolve):
    driver = _driver(_power())
    assert driver.network_address == NODE
    assert driver.gateway_ip == NODE_IP
    assert driver.get_firewall_ports() == [(NODE_IP, 0)]
    script, _, ip = driver.get_linux_distribution("start")
    assert script.endswith("/start_stop_experiment/start.py")
    assert ip == NODE_IP


def test_start_power_cycles_and_waits(resolve):
    power = _power()
    driver = _driver(power, 120)
    with patch("app.drivers.poe_linux.wait_node_up", return_value=True) as wait:
        result = driver.start_experiment(1, EXP_SITE, {})
    assert result == CommandResult(NODE, 0)
    power.run.assert_called_once_with("cycle", NODE)
    wait.assert_called_once_with(NODE_IP, 120, 150)


def test_start_node_not_up(resolve):
    with patch("app.drivers.poe_linux.wait_node_up", return_value=False):
        result = _driver(_power()).start_experiment(1, EXP_SITE, {})
    assert result.ret == 1


def test_stop_does_nothing_on_the_node(resolve):
    power = _power()
    assert _driver(power).stop_experiment(1, MagicMock()) == CommandResult(NODE, 0)
    power.run.assert_not_called()


def test_power_cycle_wait(resolve):
    with patch("app.drivers.poe_linux.wait_node_up", return_value=True) as wait:
        assert _driver(_power(), 120).power_cycle(wait=True).ret == 0
    wait.assert_called_once_with(NODE_IP, 120, 150)


def test_power_cycle_node_not_up(resolve):
    with patch("app.drivers.poe_linux.wait_node_up", return_value=False):
        assert _driver(_power()).power_cycle(wait=True).ret == 1


@pytest.mark.parametrize("status", [1, 2])
def test_power_cycle_command_failure(resolve, status):
    assert _driver(_power(status)).power_cycle().ret == 1


def test_power_cycle_ssh_error(resolve):
    power = _power()
    power.run.side_effect = OSError("no route to host")
    assert _driver(power).power_cycle().ret == 1


def test_power_cycle_without_power_command(resolve):
    assert _driver(None).power_cycle().ret == 1


# ---------------------------------------------------------------------------
# Registry and Linux distribution
# ---------------------------------------------------------------------------


def _oar_resources(items):
    resp = MagicMock()
    resp.json.return_value = {"items": items}
    resp.raise_for_status = MagicMock()
    return resp


def _load(registry, item):
    item = {"network_address": NODE, "site": "devsaclay", "production": "YES"} | item
    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources([item])
    ):
        registry.load()
    (driver,) = registry.get_drivers_for([NODE])
    return driver


def test_registry_creates_poe_linux_driver(settings, resolve):
    driver = _load(
        DriverRegistry(settings), {"archi": "jetson-nano:maxwell", "gw_type": "none"}
    )
    assert isinstance(driver, PoeLinuxNodeDriver)
    assert driver._power is not None
    assert (driver.boot_timeout, driver.boot_delay) == (240, 150)


def test_registry_boot_timings_per_archi(settings, resolve):
    settings.power_boot_delays = "jetson-nano:150, rpi4:10"
    settings.power_boot_timeouts = "rpi4:120"
    driver = _load(DriverRegistry(settings), {"archi": "rpi4:none", "gw_type": "none"})
    assert isinstance(driver, PoeLinuxNodeDriver)
    assert (driver.boot_timeout, driver.boot_delay) == (120, 10)


@pytest.mark.parametrize("gw_type", ["", "rpi3", None])
def test_registry_gateway_nodes_not_powered(settings, resolve, gw_type):
    """Only gw_type none selects the driver, not the archi"""
    driver = _load(
        DriverRegistry(settings), {"archi": "jetson-nano:maxwell", "gw_type": gw_type}
    )
    assert not isinstance(driver, PoeLinuxNodeDriver)


def test_registry_without_power_command(settings):
    settings.host_power = ""
    assert DriverRegistry(settings)._power is None


def test_linux_distribution_collects_jetson(settings, resolve):
    with patch("app.managers.linux_distribution_manager.SshClient"):
        manager = LinuxDistributionManager(settings)
    dist = manager._collect([_driver(_power())], "stop")
    assert list(dist.values()) == [[NODE_IP]]
    assert "stop.py" in next(iter(dist))


# ---------------------------------------------------------------------------
# Experiment service: power cycle after the Linux distribution teardown
# ---------------------------------------------------------------------------


def _service(settings, resources, linux):
    exp_site = ExperimentSite(owner="user1", nodes=[NODE], duration=10)
    dao = MagicMock(spec=ExperimentDao)
    dao.get_experiment_site.return_value = exp_site
    registry = MagicMock(spec=DriverRegistry)
    registry.get_drivers_for.return_value = resources
    exp_manager = MagicMock(spec=ExperimentManager)
    exp_manager.stop_experiment.return_value = CommandsResult([CommandResult(NODE, 0)])
    return ExperimentService(
        settings=settings,
        experiment_manager=exp_manager,
        firewall_manager=MagicMock(spec=FirewallManager),
        linux_distribution_manager=linux,
        script_run_manager=MagicMock(spec=ScriptRunManager),
        driver_registry=registry,
        experiment_dao=dao,
    )


def test_stop_boots_idle_after_teardown(settings, resolve):
    calls = []
    power = _power()
    power.run.side_effect = lambda action, addr: calls.append(action) or (0, "")
    linux = MagicMock(spec=LinuxDistributionManager)
    linux.teardown.side_effect = lambda *args: calls.append("teardown")
    service = _service(settings, [_driver(power)], linux)
    with (
        patch("app.services.experiment_service.time.sleep"),
        patch("app.drivers.poe_linux.wait_node_up", return_value=True),
    ):
        result = service.stop_experiment(1)
    assert calls == ["teardown", "cycle"]
    assert result.to_dict() == {0: {NODE: ""}}


def test_stop_reports_node_not_up(settings, resolve):
    service = _service(
        settings, [_driver(_power())], MagicMock(spec=LinuxDistributionManager)
    )
    with (
        patch("app.services.experiment_service.time.sleep"),
        patch("app.drivers.poe_linux.wait_node_up", return_value=False),
    ):
        result = service.stop_experiment(1)
    assert result.to_dict() == {1: {NODE: ""}}


# ---------------------------------------------------------------------------
# Power client
# ---------------------------------------------------------------------------


def test_power_client_command():
    with patch("app.clients.power_client.SshClient") as ssh:
        ssh.return_value.exec_ssh_status.return_value = (0, "")
        client = PowerClient("192.168.14.223", "root", "/key", 2222)
        assert client.cycle(NODE) == (0, "")
    ssh.assert_called_once_with("root", "/key", 2222)
    ssh.return_value.exec_ssh_status.assert_called_once_with(
        "192.168.14.223", "cycle jetson-nano-1"
    )


def test_wait_node_up(monkeypatch):
    attempts = []

    def connect(address, timeout):
        attempts.append(address)
        if len(attempts) < 3:
            raise ConnectionRefusedError
        return MagicMock()

    monkeypatch.setattr(power_client.socket, "create_connection", connect)
    monkeypatch.setattr(power_client.time, "sleep", lambda s: None)
    assert wait_node_up(NODE_IP, 60)
    assert attempts == [(NODE_IP, 22)] * 3


def test_wait_node_up_timeout(monkeypatch):
    def refused(address, timeout):
        raise ConnectionRefusedError

    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(power_client.socket, "create_connection", refused)
    monkeypatch.setattr(power_client.time, "sleep", lambda s: None)
    monkeypatch.setattr(power_client.time, "monotonic", lambda: next(clock))
    assert not wait_node_up(NODE_IP, 30)


# ---------------------------------------------------------------------------
# Start, stop and reset commands of the users: power on, off and cycle
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "method,action",
    [("power_on", "on"), ("power_off", "off"), ("power_cycle", "cycle")],
)
def test_power_commands(resolve, method, action):
    power = _power()
    assert getattr(_driver(power), method)() == CommandResult(NODE, 0)
    power.run.assert_called_once_with(action, NODE)


def test_nodes_service_powers_poe_nodes(settings, resolve):
    from app.managers.nodes_manager import NodesManager
    from app.services.nodes_service import NodesService

    power = _power()
    registry = MagicMock(spec=DriverRegistry)
    registry.get_wsn_drivers_for.return_value = []
    registry.get_powered_drivers_for.return_value = [_driver(power)]
    manager = NodesManager()
    try:
        service = NodesService(manager, registry)
        assert service.stop_open_nodes([NODE]).to_dict() == {0: {NODE: ""}}
        assert service.start_open_nodes([NODE]).to_dict() == {0: {NODE: ""}}
        assert service.reset_open_nodes([NODE]).to_dict() == {0: {NODE: ""}}
    finally:
        manager.shutdown()
    assert [c.args[0] for c in power.run.call_args_list] == ["off", "on", "cycle"]


def test_power_client_run():
    with patch("app.clients.power_client.SshClient") as ssh:
        ssh.return_value.exec_ssh_status.return_value = (0, "")
        client = PowerClient("192.168.14.223", "root", "/key", 2222)
        client.run("off", NODE)
        with pytest.raises(ValueError):
            client.run("reboot; rm", NODE)
    ssh.return_value.exec_ssh_status.assert_called_once_with(
        "192.168.14.223", "off jetson-nano-1"
    )


def test_wait_node_up_quiet_delay(monkeypatch):
    """Nothing is sent to the node during the delay"""
    events = []
    monkeypatch.setattr(
        power_client.time, "sleep", lambda s: events.append(("sleep", s))
    )
    monkeypatch.setattr(
        power_client.socket,
        "create_connection",
        lambda address, timeout: events.append(("connect", address)) or MagicMock(),
    )
    assert wait_node_up(NODE_IP, 400, 150)
    assert events == [("sleep", 150), ("connect", (NODE_IP, 22))]


# ---------------------------------------------------------------------------
# Event log of the experiment
# ---------------------------------------------------------------------------


def _exp_log_dir(tmp_path, exp_id=1):
    """Home as home_users_sync makes it: ~/.iot-lab, link to ~/.senslab. The
    log is written through the link, read in the real directory."""
    log_dir = tmp_path / "user1" / ".senslab" / str(exp_id) / "log"
    log_dir.mkdir(parents=True)
    (tmp_path / "user1" / ".iot-lab").symlink_to(".senslab")
    return log_dir / "jetson-nano-1.log"


def _events(log):
    return [line.split(" ", 1)[1] for line in log.read_text().splitlines()]


def test_event_log_of_an_experiment(resolve, tmp_path):
    log = _exp_log_dir(tmp_path)
    power = _power()
    driver = _driver(power, users_home=str(tmp_path))
    exp_site = ExperimentSite(owner="user1", nodes=[NODE], duration=10)
    # the umask of the container: the log stays writable by the group
    old_umask = os.umask(0o022)
    try:
        with patch("app.drivers.poe_linux.wait_node_up", side_effect=[True, False]):
            assert driver.start_experiment(1, exp_site, {}).ret == 0
            assert driver.power_off().ret == 0
            assert driver.stop_experiment(1, exp_site).ret == 0
            assert driver.boot_idle(1, "user1").ret == 1
    finally:
        os.umask(old_umask)
    # Out of the experiment: not logged
    driver.power_on()
    assert _events(log) == [
        "start of experiment 1: boot of its root filesystem",
        "power cycle",
        "up (ssh)",
        "power off",
        "stop of experiment 1",
        "boot of the idle root filesystem",
        "power cycle",
        "not up (ssh) 240s after the power cycle",
    ]
    assert oct(log.stat().st_mode & 0o777) == oct(0o660)


def test_event_log_boot_idle_after_restart(resolve, tmp_path):
    """The site manager restarted during the experiment: the log of the
    stop still goes to the experiment"""
    log = _exp_log_dir(tmp_path, 2)
    driver = _driver(_power(), users_home=str(tmp_path))
    with patch("app.drivers.poe_linux.wait_node_up", return_value=True):
        driver.boot_idle(2, "user1")
    assert _events(log)[0] == "boot of the idle root filesystem"


def test_event_log_does_not_follow_links(resolve, tmp_path):
    log = _exp_log_dir(tmp_path)
    target = tmp_path / "target"
    target.write_text("")
    log.symlink_to(target)
    driver = _driver(_power(), users_home=str(tmp_path))
    with patch("app.drivers.poe_linux.wait_node_up", return_value=True):
        assert driver.boot_idle(1, "user1").ret == 0
    assert target.read_text() == ""


def test_event_log_without_directory(resolve, tmp_path):
    """No log directory: the node is still booted"""
    driver = _driver(_power(), users_home=str(tmp_path))
    with patch("app.drivers.poe_linux.wait_node_up", return_value=True):
        assert driver.boot_idle(1, "user1").ret == 0


def test_power_cycle_logs_the_boot_time(resolve, caplog):
    import logging

    clock = iter([0.0, 2.0, 10.0, 159.0])
    with (
        patch("app.drivers.poe_linux.wait_node_up", return_value=True),
        patch("app.drivers.poe_linux.time.monotonic", lambda: next(clock)),
        caplog.at_level(logging.INFO, logger="app.drivers.poe_linux"),
    ):
        assert _driver(_power(), 120).power_cycle(wait=True).ret == 0
    messages = [r.getMessage() for r in caplog.records]
    assert messages == [
        f"Power cycle of {NODE} done in 2.0s",
        f"Waiting for {NODE} ({NODE_IP}:22): 150s without packets, up to 120s",
        f"{NODE} up (ssh) 149s after its power cycle",
    ]

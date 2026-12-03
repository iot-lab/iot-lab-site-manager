# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import MagicMock

import pytest

from app.drivers.a8 import A8Driver
from app.drivers.custom import CustomDriver
from app.drivers.m3 import M3Driver
from app.schemas.experiment import (
    ExperimentSite,
    FirmwareAssociation,
    ProfileAssociation,
)
from app.schemas.profile import M3Profile

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def m3(monkeypatch):
    monkeypatch.setattr("app.drivers.m3.socket.gethostbyname", lambda h: "192.168.1.1")
    return M3Driver("m3-1.grenoble.iot-lab.info")


@pytest.fixture
def a8(monkeypatch):
    monkeypatch.setattr("app.drivers.a8.socket.gethostbyname", lambda h: "192.168.1.2")
    return A8Driver("a8-1.grenoble.iot-lab.info")


@pytest.fixture
def custom(monkeypatch):
    monkeypatch.setattr(
        "app.drivers.custom.socket.gethostbyname", lambda h: "192.168.1.3"
    )
    return CustomDriver("custom-1.grenoble.iot-lab.info")


def _exp_site(nodes, duration=10, owner="user1"):
    return ExperimentSite(owner=owner, nodes=nodes, duration=duration)


# ---------------------------------------------------------------------------
# M3Driver — properties and firewall ports
# ---------------------------------------------------------------------------


def test_m3_network_address(m3):
    assert m3.network_address == "m3-1.grenoble.iot-lab.info"
    assert m3.gateway_ip == "192.168.1.1"
    assert not m3.is_mobile


def test_m3_firewall_ports(m3):
    ports = m3.get_firewall_ports()
    port_numbers = [p for _, p in ports]
    assert 20000 in port_numbers
    assert 30000 in port_numbers
    assert 3333 in port_numbers


def test_m3_camera_port(monkeypatch):
    monkeypatch.setattr("app.drivers.m3.socket.gethostbyname", lambda h: "192.168.1.1")
    driver = M3Driver("m3-1.grenoble.iot-lab.info", camera=True)
    ports = [p for _, p in driver.get_firewall_ports()]
    assert 40000 in ports


def test_m3_mobile_ports(monkeypatch):
    monkeypatch.setattr("app.drivers.m3.socket.gethostbyname", lambda h: "10.0.0.1")
    driver = M3Driver("m3-1.grenoble.iot-lab.info", mobile=True)
    assert driver.is_mobile
    ports = [p for _, p in driver.get_firewall_ports()]
    assert 2223 in ports
    assert 8081 in ports


def test_m3_dns_error_falls_back_to_hostname(monkeypatch):
    import socket

    monkeypatch.setattr(
        "app.drivers.m3.socket.gethostbyname",
        lambda h: (_ for _ in ()).throw(socket.gaierror("fail")),
    )
    driver = M3Driver("m3-1.grenoble.iot-lab.info")
    assert driver.gateway_ip == "m3-1.grenoble.iot-lab.info"


# ---------------------------------------------------------------------------
# M3Driver — experiment lifecycle
# ---------------------------------------------------------------------------


def test_m3_start_open_node_calls_rest(m3):
    m3._rest = MagicMock()
    m3._rest.put.return_value = {"ret": 0}
    result = m3.start_open_node()
    m3._rest.put.assert_called_once_with("open/start")
    assert result.ret == 0


def test_m3_stop_open_node(m3):
    m3._rest = MagicMock()
    m3._rest.put.return_value = {"ret": 0}
    result = m3.stop_open_node()
    m3._rest.put.assert_called_once_with("open/stop")
    assert result.ret == 0


def test_m3_reset_open_node(m3):
    m3._rest = MagicMock()
    m3._rest.put.return_value = {"ret": 0}
    result = m3.reset_open_node()
    m3._rest.put.assert_called_once_with("open/reset")
    assert result.ret == 0


def test_m3_debug_start_open_node(m3):
    m3._rest = MagicMock()
    m3._rest.put.return_value = {"ret": 0}
    result = m3.debug_start_open_node()
    m3._rest.put.assert_called_once_with("open/debug/start")
    assert result.ret == 0


def test_m3_debug_stop_open_node(m3):
    m3._rest = MagicMock()
    m3._rest.put.return_value = {"ret": 0}
    result = m3.debug_stop_open_node()
    m3._rest.put.assert_called_once_with("open/debug/stop")
    assert result.ret == 0


def test_m3_flash_idle_open_node(m3):
    m3._rest = MagicMock()
    m3._rest.put.return_value = {"ret": 0}
    result = m3.flash_idle_open_node()
    m3._rest.put.assert_called_once_with("open/flash/idle")
    assert result.ret == 0


def test_m3_rest_put_failure_returns_error(m3):
    m3._rest = MagicMock()
    m3._rest.put.side_effect = RuntimeError("connection refused")
    result = m3.start_open_node()
    assert result.ret == 1


def test_m3_start_experiment(m3):
    m3._rest = MagicMock()
    m3._rest.post_multipart.return_value = {"ret": 0}
    exp_site = _exp_site(["m3-1.grenoble.iot-lab.info"])
    result = m3.start_experiment(42, exp_site, {})
    assert result.ret == 0
    m3._rest.post_multipart.assert_called_once()
    path, files, params = m3._rest.post_multipart.call_args[0][:3]
    assert path == "exp/start/42/user1"


def test_m3_start_experiment_streaming_token(m3):
    m3._rest = MagicMock()
    m3._rest.post_multipart.return_value = {"ret": 0}
    node = "m3-1.grenoble.iot-lab.info"
    exp_site = ExperimentSite(
        owner="user1",
        nodes=[node],
        duration=10,
        profileassociations=[ProfileAssociation(profilename="p", nodes=[node])],
        profiles={"p": M3Profile(profilename="p", power="dc", outputs=["streaming"])},
        token="tok-42",
    )
    result = m3.start_experiment(42, exp_site, {("profile", "p"): b"{}"})
    assert result.ret == 0
    path, files, params, data = m3._rest.post_multipart.call_args[0]
    assert data == {"token": "tok-42"}
    # never in the query string
    assert "tok-42" not in str(params)

    # no token without the streaming output
    exp_site.profiles["p"] = M3Profile(profilename="p", power="dc")
    m3.start_experiment(42, exp_site, {("profile", "p"): b"{}"})
    assert m3._rest.post_multipart.call_args[0][3] is None


def test_m3_start_experiment_with_firmware(m3):
    m3._rest = MagicMock()
    m3._rest.post_multipart.return_value = {"ret": 0}
    fw_data = b"\x7fELF"
    exp_site = ExperimentSite(
        owner="user1",
        nodes=["m3-1.grenoble.iot-lab.info"],
        duration=10,
        firmwareassociations=[
            FirmwareAssociation(
                firmwarename="fw.elf", nodes=["m3-1.grenoble.iot-lab.info"]
            )
        ],
    )
    result = m3.start_experiment(42, exp_site, {("firmware", "fw.elf"): fw_data})
    assert result.ret == 0
    _, files, _ = m3._rest.post_multipart.call_args[0][:3]
    assert "firmware" in files


def test_m3_start_experiment_with_profile_missing_data(m3):
    """Profile association present but exp_files has no matching data — no crash."""
    m3._rest = MagicMock()
    m3._rest.post_multipart.return_value = {"ret": 0}
    from app.schemas.experiment import ProfileAssociation
    from app.schemas.profile import M3Profile as _Profile

    exp_site = ExperimentSite(
        owner="user1",
        nodes=["m3-1.grenoble.iot-lab.info"],
        duration=10,
        profileassociations=[
            ProfileAssociation(profilename="p1", nodes=["m3-1.grenoble.iot-lab.info"])
        ],
        profiles={"p1": _Profile(profilename="p1", power="dc")},
    )
    result = m3.start_experiment(42, exp_site, {})
    assert result.ret == 0
    _, files, _ = m3._rest.post_multipart.call_args[0][:3]
    assert "profile" not in files


def test_m3_start_experiment_with_profile_data(m3):
    """Profile association present and exp_files has matching data."""
    m3._rest = MagicMock()
    m3._rest.post_multipart.return_value = {"ret": 0}
    from app.schemas.experiment import ProfileAssociation
    from app.schemas.profile import M3Profile as _Profile

    profile = _Profile(profilename="p1", power="dc")
    exp_site = ExperimentSite(
        owner="user1",
        nodes=["m3-1.grenoble.iot-lab.info"],
        duration=10,
        profileassociations=[
            ProfileAssociation(profilename="p1", nodes=["m3-1.grenoble.iot-lab.info"])
        ],
        profiles={"p1": profile},
    )
    result = m3.start_experiment(
        42, exp_site, {("profile", "p1"): b'{"profilename":"p1"}'}
    )
    assert result.ret == 0
    _, files, _ = m3._rest.post_multipart.call_args[0][:3]
    assert "profile" in files


def test_m3_start_experiment_rest_failure_returns_error(m3):
    m3._rest = MagicMock()
    m3._rest.post_multipart.side_effect = RuntimeError("timeout")
    exp_site = _exp_site(["m3-1.grenoble.iot-lab.info"])
    result = m3.start_experiment(42, exp_site, {})
    assert result.ret == 1


def test_m3_stop_experiment_calls_rest(m3):
    m3._rest = MagicMock()
    m3._rest.delete.return_value = {"ret": 0}
    exp_site = _exp_site(["m3-1.grenoble.iot-lab.info"])
    result = m3.stop_experiment(123, exp_site)
    m3._rest.delete.assert_called_once_with("exp/stop")
    assert result.ret == 0


def test_m3_stop_experiment_rest_failure(m3):
    m3._rest = MagicMock()
    m3._rest.delete.side_effect = RuntimeError("down")
    exp_site = _exp_site(["m3-1.grenoble.iot-lab.info"])
    result = m3.stop_experiment(123, exp_site)
    assert result.ret == 1


def test_m3_update_open_node(m3):
    m3._rest = MagicMock()
    m3._rest.post_multipart.return_value = {"ret": 0}
    result = m3.update_open_node(b"\xff", "fw.elf")
    assert result.ret == 0
    _, files, params = m3._rest.post_multipart.call_args[0][:3]
    assert "firmware" in files
    assert params == {}


def test_m3_update_open_node_binary(m3):
    m3._rest = MagicMock()
    m3._rest.post_multipart.return_value = {"ret": 0}
    result = m3.update_open_node(b"\xff", "fw.bin", binary=True, offset=256)
    assert result.ret == 0
    _, _, params = m3._rest.post_multipart.call_args[0][:3]
    assert params["binary"] == "true"
    assert params["offset"] == "256"


def test_m3_update_open_node_failure(m3):
    m3._rest = MagicMock()
    m3._rest.post_multipart.side_effect = RuntimeError("flash error")
    result = m3.update_open_node(b"\xff", "fw.elf")
    assert result.ret == 1


def test_m3_reset_profile_control_node(m3):
    m3._rest = MagicMock()
    m3._rest.post_json.return_value = {"ret": 0}
    result = m3.reset_profile_control_node()
    m3._rest.post_json.assert_called_once_with("exp/update", "")
    assert result.ret == 0


def test_m3_reset_profile_control_node_failure(m3):
    m3._rest = MagicMock()
    m3._rest.post_json.side_effect = RuntimeError("err")
    result = m3.reset_profile_control_node()
    assert result.ret == 1


def test_m3_update_profile_control_node(m3):
    m3._rest = MagicMock()
    m3._rest.post_json.return_value = {"ret": 0}
    profile = M3Profile(profilename="p1", power="dc")
    result = m3.update_profile_control_node(profile)
    assert result.ret == 0
    m3._rest.post_json.assert_called_once_with("exp/update", profile.model_dump_json())


def test_m3_update_profile_control_node_failure(m3):
    m3._rest = MagicMock()
    m3._rest.post_json.side_effect = RuntimeError("err")
    result = m3.update_profile_control_node(M3Profile(profilename="p1", power="dc"))
    assert result.ret == 1


def test_m3_reset_control_node(m3):
    m3._rest = MagicMock()
    m3._rest.put.return_value = {"ret": 0}
    result = m3.reset_control_node()
    m3._rest.put.assert_called_once_with("control/reset")
    assert result.ret == 0


def test_m3_update_control_node_noop(m3):
    result = m3.update_control_node(b"\xff", "cn.elf")
    assert result.ret == 0


def test_m3_get_status_gateway_node(m3):
    m3._rest = MagicMock()
    m3._rest.get.return_value = {"ret": 0}
    result = m3.get_status_gateway_node()
    m3._rest.get.assert_called_once_with("status")
    assert result.ret == 0


def test_m3_get_status_gateway_node_failure(m3):
    m3._rest = MagicMock()
    m3._rest.get.side_effect = RuntimeError("err")
    result = m3.get_status_gateway_node()
    assert result.ret == 1


def test_m3_get_status_gateway_node_unreachable_fixed_node(m3):
    """Java contract: unreachable fixed node is not reported as failed,
    the OAR ping checker detects this case."""
    m3._rest = MagicMock()
    m3._rest.get.side_effect = OSError(113, "No route to host")
    result = m3.get_status_gateway_node()
    assert result.ret == 0


def test_m3_get_status_gateway_node_unreachable_mobile_node(monkeypatch):
    monkeypatch.setattr("app.drivers.m3.socket.gethostbyname", lambda h: "192.168.1.1")
    m3 = M3Driver("m3-1.grenoble.iot-lab.info", mobile=True)
    m3._rest = MagicMock()
    m3._rest.get.side_effect = OSError(113, "No route to host")
    result = m3.get_status_gateway_node()
    assert result.ret == 1


# ---------------------------------------------------------------------------
# A8Driver — properties and firewall ports
# ---------------------------------------------------------------------------


def test_a8_properties(a8):
    assert a8.network_address == "a8-1.grenoble.iot-lab.info"
    assert a8.gateway_ip == "192.168.1.2"
    assert a8.open_node_ip == "192.168.1.2"
    assert not a8.is_mobile


def test_a8_firewall_ports(a8):
    ports = a8.get_firewall_ports()
    assert any(p == 30000 for _, p in ports)
    assert any(p == 0 for _, p in ports)


def test_a8_get_linux_distribution(a8):
    script, dist, ip = a8.get_linux_distribution("start")
    assert "start.py" in script
    assert ip == a8.open_node_ip
    assert "a8" in dist.lower()


def test_a8_dns_error_falls_back_to_hostname(monkeypatch):
    import socket

    monkeypatch.setattr(
        "app.drivers.a8.socket.gethostbyname",
        lambda h: (_ for _ in ()).throw(socket.gaierror("fail")),
    )
    driver = A8Driver("a8-1.grenoble.iot-lab.info")
    assert driver.gateway_ip == "a8-1.grenoble.iot-lab.info"


# ---------------------------------------------------------------------------
# A8Driver — experiment lifecycle
# ---------------------------------------------------------------------------


def test_a8_start_experiment(a8):
    a8._rest = MagicMock()
    a8._rest.post_multipart.return_value = {"ret": 0}
    exp_site = _exp_site(["a8-1.grenoble.iot-lab.info"])
    result = a8.start_experiment(42, exp_site, {})
    assert result.ret == 0
    path, _, _ = a8._rest.post_multipart.call_args[0][:3]
    assert path == "exp/start/42/user1"


def test_a8_start_experiment_with_profile_missing_data(a8):
    """Profile association present but exp_files has no data — no crash."""
    a8._rest = MagicMock()
    a8._rest.post_multipart.return_value = {"ret": 0}
    from app.schemas.experiment import ProfileAssociation
    from app.schemas.profile import M3Profile as _Profile

    exp_site = ExperimentSite(
        owner="user1",
        nodes=["a8-1.grenoble.iot-lab.info"],
        duration=10,
        profileassociations=[
            ProfileAssociation(profilename="p1", nodes=["a8-1.grenoble.iot-lab.info"])
        ],
        profiles={"p1": _Profile(profilename="p1", power="dc")},
    )
    result = a8.start_experiment(42, exp_site, {})
    assert result.ret == 0
    _, files, _ = a8._rest.post_multipart.call_args[0][:3]
    assert "profile" not in files


def test_a8_start_experiment_failure(a8):
    a8._rest = MagicMock()
    a8._rest.post_multipart.side_effect = RuntimeError("timeout")
    exp_site = _exp_site(["a8-1.grenoble.iot-lab.info"])
    result = a8.start_experiment(42, exp_site, {})
    assert result.ret == 1


def test_a8_stop_experiment(a8):
    a8._rest = MagicMock()
    a8._rest.delete.return_value = {"ret": 0}
    exp_site = _exp_site(["a8-1.grenoble.iot-lab.info"])
    result = a8.stop_experiment(42, exp_site)
    a8._rest.delete.assert_called_once_with("exp/stop")
    assert result.ret == 0


def test_a8_stop_experiment_failure(a8):
    a8._rest = MagicMock()
    a8._rest.delete.side_effect = RuntimeError("down")
    exp_site = _exp_site(["a8-1.grenoble.iot-lab.info"])
    result = a8.stop_experiment(42, exp_site)
    assert result.ret == 1


def test_a8_start_open_node(a8):
    a8._rest = MagicMock()
    a8._rest.put.return_value = {"ret": 0}
    result = a8.start_open_node()
    a8._rest.put.assert_called_once_with("open/start")
    assert result.ret == 0


def test_a8_stop_open_node(a8):
    a8._rest = MagicMock()
    a8._rest.put.return_value = {"ret": 0}
    result = a8.stop_open_node()
    a8._rest.put.assert_called_once_with("open/stop")
    assert result.ret == 0


def test_a8_put_failure_returns_error(a8):
    a8._rest = MagicMock()
    a8._rest.put.side_effect = RuntimeError("connection refused")
    result = a8.start_open_node()
    assert result.ret == 1


def test_a8_start_experiment_with_profile_data(a8):
    """Profile association present and exp_files has matching data."""
    a8._rest = MagicMock()
    a8._rest.post_multipart.return_value = {"ret": 0}
    from app.schemas.experiment import ProfileAssociation
    from app.schemas.profile import M3Profile as _Profile

    profile = _Profile(profilename="p1", power="dc")
    exp_site = ExperimentSite(
        owner="user1",
        nodes=["a8-1.grenoble.iot-lab.info"],
        duration=10,
        profileassociations=[
            ProfileAssociation(profilename="p1", nodes=["a8-1.grenoble.iot-lab.info"])
        ],
        profiles={"p1": profile},
    )
    result = a8.start_experiment(
        42, exp_site, {("profile", "p1"): b'{"profilename":"p1"}'}
    )
    assert result.ret == 0
    _, files, _ = a8._rest.post_multipart.call_args[0][:3]
    assert "profile" in files


def test_a8_reset_open_node_noop(a8):
    result = a8.reset_open_node()
    assert result.ret == 0


def test_a8_debug_start_open_node_noop(a8):
    result = a8.debug_start_open_node()
    assert result.ret == 0


def test_a8_debug_stop_open_node_noop(a8):
    result = a8.debug_stop_open_node()
    assert result.ret == 0


def test_a8_update_open_node_noop(a8):
    result = a8.update_open_node(b"\xff", "fw.elf")
    assert result.ret == 0


def test_a8_flash_idle_open_node_noop(a8):
    result = a8.flash_idle_open_node()
    assert result.ret == 0


def test_a8_reset_profile_control_node(a8):
    a8._rest = MagicMock()
    a8._rest.post_json.return_value = {"ret": 0}
    result = a8.reset_profile_control_node()
    assert result.ret == 0


def test_a8_reset_profile_control_node_failure(a8):
    a8._rest = MagicMock()
    a8._rest.post_json.side_effect = RuntimeError("err")
    result = a8.reset_profile_control_node()
    assert result.ret == 1


def test_a8_update_profile_control_node(a8):
    a8._rest = MagicMock()
    a8._rest.post_json.return_value = {"ret": 0}
    profile = M3Profile(profilename="p1", power="dc")
    result = a8.update_profile_control_node(profile)
    assert result.ret == 0


def test_a8_update_profile_control_node_failure(a8):
    a8._rest = MagicMock()
    a8._rest.post_json.side_effect = RuntimeError("err")
    result = a8.update_profile_control_node(M3Profile(profilename="p1", power="dc"))
    assert result.ret == 1


def test_a8_reset_control_node_noop(a8):
    result = a8.reset_control_node()
    assert result.ret == 0


def test_a8_update_control_node_noop(a8):
    result = a8.update_control_node(b"\xff", "cn.elf")
    assert result.ret == 0


def test_a8_get_status_gateway_node(a8):
    a8._rest = MagicMock()
    a8._rest.get.return_value = {"ret": 0}
    result = a8.get_status_gateway_node()
    a8._rest.get.assert_called_once_with("status")
    assert result.ret == 0


def test_a8_get_status_gateway_node_failure(a8):
    a8._rest = MagicMock()
    a8._rest.get.side_effect = RuntimeError("err")
    result = a8.get_status_gateway_node()
    assert result.ret == 1


def test_a8_get_status_gateway_node_unreachable(a8):
    a8._rest = MagicMock()
    a8._rest.get.side_effect = OSError(113, "No route to host")
    result = a8.get_status_gateway_node()
    assert result.ret == 0


# ---------------------------------------------------------------------------
# CustomDriver — properties and firewall ports
# ---------------------------------------------------------------------------


def test_custom_properties(custom):
    assert custom.network_address == "custom-1.grenoble.iot-lab.info"
    assert custom.gateway_ip == "192.168.1.3"
    assert not custom.is_mobile


def test_custom_lora_gw_port(monkeypatch):
    monkeypatch.setattr(
        "app.drivers.custom.socket.gethostbyname", lambda h: "192.168.1.5"
    )
    driver = CustomDriver("lora-gw-1.grenoble.iot-lab.info")
    ports = [p for _, p in driver.get_firewall_ports()]
    assert 1883 in ports


def test_custom_rtl_sdr_port(monkeypatch):
    monkeypatch.setattr(
        "app.drivers.custom.socket.gethostbyname", lambda h: "192.168.1.6"
    )
    driver = CustomDriver("rtl-sdr-1.grenoble.iot-lab.info")
    ports = [p for _, p in driver.get_firewall_ports()]
    assert 50000 in ports


def test_custom_camera_port(monkeypatch):
    monkeypatch.setattr(
        "app.drivers.custom.socket.gethostbyname", lambda h: "192.168.1.7"
    )
    driver = CustomDriver("custom-1.grenoble.iot-lab.info", camera=True)
    ports = [p for _, p in driver.get_firewall_ports()]
    assert 40000 in ports


def test_custom_dns_error_falls_back_to_hostname(monkeypatch):
    import socket

    monkeypatch.setattr(
        "app.drivers.custom.socket.gethostbyname",
        lambda h: (_ for _ in ()).throw(socket.gaierror("fail")),
    )
    driver = CustomDriver("custom-1.grenoble.iot-lab.info")
    assert driver.gateway_ip == "custom-1.grenoble.iot-lab.info"


# ---------------------------------------------------------------------------
# CustomDriver — experiment lifecycle
# ---------------------------------------------------------------------------


def test_custom_start_experiment(custom):
    custom._rest = MagicMock()
    custom._rest.post_multipart.return_value = {"ret": 0}
    exp_site = _exp_site(["custom-1.grenoble.iot-lab.info"])
    result = custom.start_experiment(42, exp_site, {})
    assert result.ret == 0
    path, _, _ = custom._rest.post_multipart.call_args[0][:3]
    assert path == "exp/start/42/user1"


def test_custom_start_experiment_with_firmware_and_profile(custom):
    """Both firmware and profile data present in exp_files."""
    custom._rest = MagicMock()
    custom._rest.post_multipart.return_value = {"ret": 0}
    from app.schemas.experiment import ProfileAssociation
    from app.schemas.profile import M3Profile as _Profile

    profile = _Profile(profilename="p1", power="dc")
    exp_site = ExperimentSite(
        owner="user1",
        nodes=["custom-1.grenoble.iot-lab.info"],
        duration=10,
        firmwareassociations=[
            FirmwareAssociation(
                firmwarename="fw.elf", nodes=["custom-1.grenoble.iot-lab.info"]
            )
        ],
        profileassociations=[
            ProfileAssociation(
                profilename="p1", nodes=["custom-1.grenoble.iot-lab.info"]
            )
        ],
        profiles={"p1": profile},
    )
    exp_files = {
        ("firmware", "fw.elf"): b"\x7fELF",
        ("profile", "p1"): b'{"profilename":"p1"}',
    }
    result = custom.start_experiment(42, exp_site, exp_files)
    assert result.ret == 0
    _, files, _ = custom._rest.post_multipart.call_args[0][:3]
    assert "firmware" in files
    assert "profile" in files


def test_custom_start_experiment_firmware_missing_data(custom):
    """Firmware association present but exp_files has no data — no crash."""
    custom._rest = MagicMock()
    custom._rest.post_multipart.return_value = {"ret": 0}
    exp_site = ExperimentSite(
        owner="user1",
        nodes=["custom-1.grenoble.iot-lab.info"],
        duration=10,
        firmwareassociations=[
            FirmwareAssociation(
                firmwarename="fw.elf", nodes=["custom-1.grenoble.iot-lab.info"]
            )
        ],
    )
    result = custom.start_experiment(42, exp_site, {})
    assert result.ret == 0
    _, files, _ = custom._rest.post_multipart.call_args[0][:3]
    assert "firmware" not in files


def test_custom_start_experiment_profile_missing_data(custom):
    """Profile association present but exp_files has no data — no crash."""
    custom._rest = MagicMock()
    custom._rest.post_multipart.return_value = {"ret": 0}
    from app.schemas.experiment import ProfileAssociation
    from app.schemas.profile import M3Profile as _Profile

    exp_site = ExperimentSite(
        owner="user1",
        nodes=["custom-1.grenoble.iot-lab.info"],
        duration=10,
        profileassociations=[
            ProfileAssociation(
                profilename="p1", nodes=["custom-1.grenoble.iot-lab.info"]
            )
        ],
        profiles={"p1": _Profile(profilename="p1", power="dc")},
    )
    result = custom.start_experiment(42, exp_site, {})
    assert result.ret == 0
    _, files, _ = custom._rest.post_multipart.call_args[0][:3]
    assert "profile" not in files


def test_custom_start_experiment_failure(custom):
    custom._rest = MagicMock()
    custom._rest.post_multipart.side_effect = RuntimeError("timeout")
    exp_site = _exp_site(["custom-1.grenoble.iot-lab.info"])
    result = custom.start_experiment(42, exp_site, {})
    assert result.ret == 1


def test_custom_stop_experiment(custom):
    custom._rest = MagicMock()
    custom._rest.delete.return_value = {"ret": 0}
    exp_site = _exp_site(["custom-1.grenoble.iot-lab.info"])
    result = custom.stop_experiment(42, exp_site)
    custom._rest.delete.assert_called_once_with("exp/stop")
    assert result.ret == 0


def test_custom_stop_experiment_failure(custom):
    custom._rest = MagicMock()
    custom._rest.delete.side_effect = RuntimeError("down")
    exp_site = _exp_site(["custom-1.grenoble.iot-lab.info"])
    result = custom.stop_experiment(42, exp_site)
    assert result.ret == 1


def test_custom_start_open_node(custom):
    custom._rest = MagicMock()
    custom._rest.put.return_value = {"ret": 0}
    result = custom.start_open_node()
    custom._rest.put.assert_called_once_with("open/start")
    assert result.ret == 0


def test_custom_stop_open_node(custom):
    custom._rest = MagicMock()
    custom._rest.put.return_value = {"ret": 0}
    result = custom.stop_open_node()
    custom._rest.put.assert_called_once_with("open/stop")
    assert result.ret == 0


def test_custom_reset_open_node(custom):
    custom._rest = MagicMock()
    custom._rest.put.return_value = {"ret": 0}
    result = custom.reset_open_node()
    custom._rest.put.assert_called_once_with("open/reset")
    assert result.ret == 0


def test_custom_debug_start_open_node(custom):
    custom._rest = MagicMock()
    custom._rest.put.return_value = {"ret": 0}
    result = custom.debug_start_open_node()
    custom._rest.put.assert_called_once_with("open/debug/start")
    assert result.ret == 0


def test_custom_debug_stop_open_node(custom):
    custom._rest = MagicMock()
    custom._rest.put.return_value = {"ret": 0}
    result = custom.debug_stop_open_node()
    custom._rest.put.assert_called_once_with("open/debug/stop")
    assert result.ret == 0


def test_custom_flash_idle_open_node(custom):
    custom._rest = MagicMock()
    custom._rest.put.return_value = {"ret": 0}
    result = custom.flash_idle_open_node()
    custom._rest.put.assert_called_once_with("open/flash/idle")
    assert result.ret == 0


def test_custom_rest_put_failure(custom):
    custom._rest = MagicMock()
    custom._rest.put.side_effect = RuntimeError("err")
    result = custom.start_open_node()
    assert result.ret == 1


def test_custom_update_open_node(custom):
    custom._rest = MagicMock()
    custom._rest.post_multipart.return_value = {"ret": 0}
    result = custom.update_open_node(b"\xff", "fw.elf")
    assert result.ret == 0
    _, files, params = custom._rest.post_multipart.call_args[0][:3]
    assert "firmware" in files
    assert params == {}


def test_custom_update_open_node_binary(custom):
    custom._rest = MagicMock()
    custom._rest.post_multipart.return_value = {"ret": 0}
    result = custom.update_open_node(b"\xff", "fw.bin", binary=True, offset=128)
    assert result.ret == 0
    _, _, params = custom._rest.post_multipart.call_args[0][:3]
    assert params["binary"] == "true"
    assert params["offset"] == "128"


def test_custom_update_open_node_failure(custom):
    custom._rest = MagicMock()
    custom._rest.post_multipart.side_effect = RuntimeError("flash err")
    result = custom.update_open_node(b"\xff", "fw.elf")
    assert result.ret == 1


def test_custom_reset_profile_control_node(custom):
    custom._rest = MagicMock()
    custom._rest.post_json.return_value = {"ret": 0}
    result = custom.reset_profile_control_node()
    custom._rest.post_json.assert_called_once_with("exp/update", "")
    assert result.ret == 0


def test_custom_reset_profile_control_node_failure(custom):
    custom._rest = MagicMock()
    custom._rest.post_json.side_effect = RuntimeError("err")
    result = custom.reset_profile_control_node()
    assert result.ret == 1


def test_custom_update_profile_control_node(custom):
    custom._rest = MagicMock()
    custom._rest.post_json.return_value = {"ret": 0}
    profile = M3Profile(profilename="p1", power="dc")
    result = custom.update_profile_control_node(profile)
    assert result.ret == 0


def test_custom_update_profile_control_node_failure(custom):
    custom._rest = MagicMock()
    custom._rest.post_json.side_effect = RuntimeError("err")
    result = custom.update_profile_control_node(M3Profile(profilename="p1", power="dc"))
    assert result.ret == 1


def test_custom_reset_control_node(custom):
    custom._rest = MagicMock()
    custom._rest.put.return_value = {"ret": 0}
    result = custom.reset_control_node()
    custom._rest.put.assert_called_once_with("control/reset")
    assert result.ret == 0


def test_custom_update_control_node_noop(custom):
    result = custom.update_control_node(b"\xff", "cn.elf")
    assert result.ret == 0


def test_custom_get_status_gateway_node(custom):
    custom._rest = MagicMock()
    custom._rest.get.return_value = {"ret": 0}
    result = custom.get_status_gateway_node()
    custom._rest.get.assert_called_once_with("status")
    assert result.ret == 0


def test_custom_get_status_gateway_node_failure(custom):
    custom._rest = MagicMock()
    custom._rest.get.side_effect = RuntimeError("err")
    result = custom.get_status_gateway_node()
    assert result.ret == 1


def test_custom_get_status_gateway_node_unreachable(custom):
    custom._rest = MagicMock()
    custom._rest.get.side_effect = OSError(113, "No route to host")
    result = custom.get_status_gateway_node()
    assert result.ret == 0


def test_custom_stop_open_node_unsupported_command_is_a_failed_node(custom, caplog):
    """A gateway answering 404 (node without power control) yields a failed
    node and a single warning, no traceback."""
    import logging

    import httpx

    request = httpx.Request("PUT", "http://192.168.1.3:8080/open/stop")
    custom._rest = MagicMock()
    custom._rest.put.side_effect = httpx.HTTPStatusError(
        "404", request=request, response=httpx.Response(404, request=request)
    )
    with caplog.at_level(logging.WARNING, logger="app.drivers.custom"):
        result = custom.stop_open_node()
    assert result.ret == 1
    assert len(caplog.records) == 1
    assert "gateway answered 404" in caplog.records[0].getMessage()
    assert caplog.records[0].exc_info is None

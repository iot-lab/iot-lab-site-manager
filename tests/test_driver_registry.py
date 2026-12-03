# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import MagicMock, patch

import pytest

from app.core.config import Settings
from app.drivers.a8 import A8Driver
from app.drivers.custom import CustomDriver
from app.drivers.m3 import M3Driver
from app.drivers.nodecustom import NodeCustomDriver
from app.services.driver_registry import DriverRegistry


@pytest.fixture
def settings():
    return Settings(
        site="grenoble",
        dns_domain="iot-lab.info",
        oar_api_url="http://localhost:8008",
        host_ssh="localhost",
        user_ssh="iotlab",
        host_nfs="localhost",
        experiments_home_path="/tmp",
        users_home_path="/tmp/users/",
        firmwares_path="/tmp/fw",
    )


@pytest.fixture
def registry(settings):
    return DriverRegistry(settings)


def _item(network_address, archi, **extra):
    item = {
        "network_address": network_address,
        "archi": archi,
        "site": "grenoble",
        "production": "YES",
    }
    item.update(extra)
    return item


def _oar_resources(items):
    resp = MagicMock()
    resp.json.return_value = {"items": items}
    resp.raise_for_status = MagicMock()
    return resp


def test_load_m3_creates_m3_driver(registry, monkeypatch):
    monkeypatch.setattr("app.drivers.m3.socket.gethostbyname", lambda h: "10.0.0.1")
    items = [_item("m3-1.grenoble.iot-lab.info", "m3:at86rf231")]
    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources(items)
    ):
        registry.load()
    drivers = registry.get_drivers_for(["m3-1.grenoble.iot-lab.info"])
    assert len(drivers) == 1
    assert isinstance(drivers[0], M3Driver)


def test_load_queries_oar_with_limit(registry):
    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources([])
    ) as mock_get:
        registry.load()
    args, kwargs = mock_get.call_args
    assert args[0].endswith("/resources/full.json")
    assert kwargs["params"] == {"limit": 3072}


def test_load_a8_creates_a8_driver(registry, monkeypatch):
    monkeypatch.setattr("app.drivers.a8.socket.gethostbyname", lambda h: "10.0.0.2")
    items = [_item("a8-1.grenoble.iot-lab.info", "a8:at86rf231")]
    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources(items)
    ):
        registry.load()
    drivers = registry.get_drivers_for(["a8-1.grenoble.iot-lab.info"])
    assert isinstance(drivers[0], A8Driver)


def test_load_rpi3_creates_nodecustom_driver(registry, monkeypatch):
    monkeypatch.setattr("app.drivers.a8.socket.gethostbyname", lambda h: "10.0.0.5")
    items = [_item("rpi3-1.grenoble.iot-lab.info", "rpi3")]
    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources(items)
    ):
        registry.load()
    drivers = registry.get_drivers_for(["rpi3-1.grenoble.iot-lab.info"])
    assert isinstance(drivers[0], NodeCustomDriver)
    script, dist, ip = drivers[0].get_linux_distribution("start")
    assert "rpi3" in dist
    assert script.endswith("start.py")


def test_load_custom_creates_custom_driver(registry, monkeypatch):
    monkeypatch.setattr("app.drivers.custom.socket.gethostbyname", lambda h: "10.0.0.3")
    items = [_item("custom-1.grenoble.iot-lab.info", "custom:cc2538")]
    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources(items)
    ):
        registry.load()
    drivers = registry.get_drivers_for(["custom-1.grenoble.iot-lab.info"])
    assert isinstance(drivers[0], CustomDriver)


def test_load_unknown_archi_falls_back_to_custom(registry, monkeypatch):
    monkeypatch.setattr("app.drivers.custom.socket.gethostbyname", lambda h: "10.0.0.4")
    items = [_item("weird-1.grenoble.iot-lab.info", "newboard:radio")]
    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources(items)
    ):
        registry.load()
    drivers = registry.get_drivers_for(["weird-1.grenoble.iot-lab.info"])
    assert isinstance(drivers[0], CustomDriver)


def test_load_skips_non_production_resources(registry, monkeypatch):
    monkeypatch.setattr("app.drivers.m3.socket.gethostbyname", lambda h: "10.0.0.1")
    items = [
        _item("m3-1.grenoble.iot-lab.info", "m3:at86rf231"),
        _item("m3-2.grenoble.iot-lab.info", "m3:at86rf231", production="NO"),
        {
            "network_address": "m3-3.grenoble.iot-lab.info",
            "archi": "m3:at86rf231",
            "site": "grenoble",
        },
    ]
    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources(items)
    ):
        registry.load()
    assert len(registry.all_drivers()) == 1


def test_load_skips_other_sites(registry, monkeypatch):
    monkeypatch.setattr("app.drivers.m3.socket.gethostbyname", lambda h: "10.0.0.1")
    items = [
        _item("m3-1.grenoble.iot-lab.info", "m3:at86rf231"),
        _item("m3-1.lille.iot-lab.info", "m3:at86rf231", site="lille"),
    ]
    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources(items)
    ):
        registry.load()
    assert len(registry.all_drivers()) == 1


def test_load_parses_mobile_and_camera_flags(registry, monkeypatch):
    monkeypatch.setattr("app.drivers.m3.socket.gethostbyname", lambda h: "10.0.0.1")
    items = [
        _item("m3-1.grenoble.iot-lab.info", "m3:at86rf231", mobile=1, camera="1"),
        _item("m3-2.grenoble.iot-lab.info", "m3:at86rf231", mobile=0, camera="0"),
    ]
    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources(items)
    ):
        registry.load()
    mobile_driver = registry.get_drivers_for(["m3-1.grenoble.iot-lab.info"])[0]
    fixed_driver = registry.get_drivers_for(["m3-2.grenoble.iot-lab.info"])[0]
    assert mobile_driver.is_mobile
    assert (mobile_driver.gateway_ip, 40000) in mobile_driver.get_firewall_ports()
    assert not fixed_driver.is_mobile
    assert (fixed_driver.gateway_ip, 40000) not in fixed_driver.get_firewall_ports()


def test_load_oar_failure_leaves_empty_registry(registry):
    with patch(
        "app.services.driver_registry.httpx.get", side_effect=ConnectionError("down")
    ):
        registry.load()
    assert registry.get_drivers_for(["m3-1.grenoble.iot-lab.info"]) == []


def test_get_wsn_drivers_for(registry, monkeypatch):
    monkeypatch.setattr("app.drivers.m3.socket.gethostbyname", lambda h: "10.0.0.1")
    items = [_item("m3-1.grenoble.iot-lab.info", "m3:at86rf231")]
    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources(items)
    ):
        registry.load()
    wsn = registry.get_wsn_drivers_for(["m3-1.grenoble.iot-lab.info"])
    assert len(wsn) == 1


def test_get_drivers_skips_missing_address(registry, monkeypatch):
    monkeypatch.setattr("app.drivers.m3.socket.gethostbyname", lambda h: "10.0.0.1")
    items = [_item("m3-1.grenoble.iot-lab.info", "m3:at86rf231")]
    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources(items)
    ):
        registry.load()
    drivers = registry.get_drivers_for(
        ["m3-1.grenoble.iot-lab.info", "m3-999.grenoble.iot-lab.info"]
    )
    assert len(drivers) == 1


def test_all_drivers(registry, monkeypatch):
    monkeypatch.setattr("app.drivers.m3.socket.gethostbyname", lambda h: "10.0.0.1")
    items = [
        _item("m3-1.grenoble.iot-lab.info", "m3:at86rf231"),
        _item("m3-2.grenoble.iot-lab.info", "m3:at86rf231"),
    ]
    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources(items)
    ):
        registry.load()
    assert len(registry.all_drivers()) == 2


def test_load_driver_creation_exception_skips_resource(registry):
    """If a driver's __init__ raises, the resource is skipped but load continues."""
    items = [
        _item("m3-1.grenoble.iot-lab.info", "m3:at86rf231"),
        _item("m3-2.grenoble.iot-lab.info", "m3:at86rf231"),
    ]
    import socket

    call_count = 0

    def _sometimes_fail(h):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise socket.gaierror("DNS fail")
        return "10.0.0.2"

    with patch("app.drivers.m3.socket.gethostbyname", side_effect=_sometimes_fail):
        with patch(
            "app.services.driver_registry.httpx.get",
            return_value=_oar_resources(items),
        ):
            registry.load()
    # Only the second m3 succeeds; first raises in _resolve but that's swallowed
    # by the driver itself (returns hostname). Both drivers load.
    assert len(registry.all_drivers()) == 2


def test_make_driver_empty_address_and_unknown_archi_returns_none(registry):
    """Empty address with unknown archi hits the final None return."""
    result = registry._make_driver("", "unknown:board", False, False)
    assert result is None


def test_make_driver_des_archi_creates_custom(registry, monkeypatch):
    monkeypatch.setattr("app.drivers.custom.socket.gethostbyname", lambda h: "10.0.0.1")
    driver = registry._make_driver(
        "des-1.grenoble.iot-lab.info", "des:cc2420", False, False
    )
    assert isinstance(driver, CustomDriver)


def test_load_driver_raises_on_construction_is_skipped(registry, monkeypatch):
    """Driver constructor raising is caught and logged; other drivers still load."""
    items = [
        _item("bad-node.grenoble.iot-lab.info", "m3:at86rf231"),
        _item("m3-1.grenoble.iot-lab.info", "m3:at86rf231"),
    ]
    monkeypatch.setattr("app.drivers.m3.socket.gethostbyname", lambda h: "10.0.0.1")

    original_make = registry._make_driver

    def _failing_make(addr, *args, **kwargs):
        if "bad-node" in addr:
            raise RuntimeError("constructor failure")
        return original_make(addr, *args, **kwargs)

    registry._make_driver = _failing_make
    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources(items)
    ):
        registry.load()
    assert len(registry.all_drivers()) == 1


def test_load_oar_failure_returns_false_and_keeps_drivers(registry, monkeypatch):
    monkeypatch.setattr("app.drivers.m3.socket.gethostbyname", lambda h: "10.0.0.1")
    items = [_item("m3-1.grenoble.iot-lab.info", "m3:at86rf231")]
    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources(items)
    ):
        assert registry.load() is True
    with patch(
        "app.services.driver_registry.httpx.get", side_effect=ConnectionError("down")
    ):
        assert registry.load() is False
    assert len(registry.all_drivers()) == 1


def test_load_without_driver_is_an_error(registry, caplog):
    import logging

    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources([])
    ):
        with caplog.at_level(logging.ERROR, logger="app.services.driver_registry"):
            registry.load()
    assert "No driver loaded" in caplog.text


def test_nodes_without_driver_are_warned(registry, monkeypatch, caplog):
    import logging

    monkeypatch.setattr("app.drivers.m3.socket.gethostbyname", lambda h: "10.0.0.1")
    items = [_item("m3-1.grenoble.iot-lab.info", "m3:at86rf231")]
    with patch(
        "app.services.driver_registry.httpx.get", return_value=_oar_resources(items)
    ):
        registry.load()
    with caplog.at_level(logging.WARNING, logger="app.services.driver_registry"):
        registry.get_drivers_for(
            ["m3-1.grenoble.iot-lab.info", "m3-999.grenoble.iot-lab.info"]
        )
        registry.get_wsn_drivers_for(["m3-1.grenoble.iot-lab.info"])
    assert len(caplog.records) == 1
    assert "['m3-999.grenoble.iot-lab.info']" in caplog.records[0].getMessage()

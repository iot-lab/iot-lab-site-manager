# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import MagicMock, patch

import pytest

from app.core.config import Settings
from app.drivers.base import WsnDriver
from app.managers.nodes_status_manager import NodesStatusManager
from app.schemas.result import CommandResult


@pytest.fixture
def settings():
    return Settings(
        site="grenoble",
        dns_domain="iot-lab.info",
        oar_api_url="http://localhost:8008",
    )


def _wsn_driver(address, status_ret):
    driver = MagicMock(spec=WsnDriver)
    driver.network_address = address
    driver.get_status_gateway_node.return_value = CommandResult(address, status_ret)
    return driver


def _oar_resources(items):
    resp = MagicMock()
    resp.json.return_value = {"items": items}
    resp.raise_for_status = MagicMock()
    return resp


def _registry_with(drivers):
    registry = MagicMock()
    registry.all_drivers.return_value = drivers
    return registry


def test_seconds_until_next_run_is_within_a_day(settings):
    manager = NodesStatusManager(settings, _registry_with([]))
    seconds = manager._seconds_until_next_run()
    assert 0 < seconds <= 24 * 3600


def test_get_nodes_state_filters_site(settings):
    manager = NodesStatusManager(settings, _registry_with([]))
    items = [
        {
            "network_address": "m3-1.grenoble.iot-lab.info",
            "state": "Alive",
            "site": "grenoble",
        },
        {
            "network_address": "m3-1.lille.iot-lab.info",
            "state": "Dead",
            "site": "lille",
        },
    ]
    with patch(
        "app.managers.nodes_status_manager.httpx.get",
        return_value=_oar_resources(items),
    ):
        state = manager._get_nodes_state()
    assert state == {"m3-1.grenoble.iot-lab.info": "Alive"}


def test_get_nodes_state_oar_failure_returns_empty(settings):
    manager = NodesStatusManager(settings, _registry_with([]))
    with patch(
        "app.managers.nodes_status_manager.httpx.get",
        side_effect=ConnectionError("down"),
    ):
        assert manager._get_nodes_state() == {}


def test_check_nodes_status_reports_mismatches(settings, caplog):
    drivers = [
        _wsn_driver("m3-1.grenoble.iot-lab.info", 0),  # OK but Dead in OAR
        _wsn_driver("m3-2.grenoble.iot-lab.info", 1),  # KO but Alive in OAR
        _wsn_driver("m3-3.grenoble.iot-lab.info", 0),  # consistent
    ]
    manager = NodesStatusManager(settings, _registry_with(drivers))
    items = [
        {
            "network_address": "m3-1.grenoble.iot-lab.info",
            "state": "Dead",
            "site": "grenoble",
        },
        {
            "network_address": "m3-2.grenoble.iot-lab.info",
            "state": "Alive",
            "site": "grenoble",
        },
        {
            "network_address": "m3-3.grenoble.iot-lab.info",
            "state": "Alive",
            "site": "grenoble",
        },
    ]
    with patch(
        "app.managers.nodes_status_manager.httpx.get",
        return_value=_oar_resources(items),
    ):
        with caplog.at_level("INFO"):
            manager.check_nodes_status()
    assert "Gateway alive but OAR state Dead: m3-1.grenoble.iot-lab.info" in caplog.text
    assert "Gateway failed but OAR state Alive: m3-2.grenoble.iot-lab.info" in (
        caplog.text
    )
    assert "3 node(s) checked, 2 mismatch(es)" in caplog.text
    assert "m3-3" not in caplog.text


def test_check_nodes_status_skips_when_oar_empty(settings):
    driver = _wsn_driver("m3-1.grenoble.iot-lab.info", 0)
    manager = NodesStatusManager(settings, _registry_with([driver]))
    with patch(
        "app.managers.nodes_status_manager.httpx.get",
        return_value=_oar_resources([]),
    ):
        manager.check_nodes_status()
    driver.get_status_gateway_node.assert_not_called()


def test_start_and_shutdown(settings):
    manager = NodesStatusManager(settings, _registry_with([]))
    manager.start()
    assert manager._thread.is_alive()
    manager.shutdown()
    manager._thread.join(timeout=5)
    assert not manager._thread.is_alive()

# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import MagicMock

import pytest

from app.managers.nodes_manager import NodesManager
from app.schemas.profile import M3Profile
from app.schemas.result import CommandResult, CommandsResult
from app.services.driver_registry import DriverRegistry
from app.services.nodes_service import NodesService


def _result(addr="m3-1", ret=0):
    return CommandsResult([CommandResult(addr, ret)])


@pytest.fixture
def mock_registry():
    r = MagicMock(spec=DriverRegistry)
    r.get_wsn_drivers_for.return_value = []
    r.get_powered_drivers_for.return_value = []
    return r


@pytest.fixture
def mock_manager():
    m = MagicMock(spec=NodesManager)
    m.start_open_nodes.return_value = _result()
    m.stop_open_nodes.return_value = _result()
    m.reset_open_nodes.return_value = _result()
    m.debug_start_open_nodes.return_value = _result()
    m.debug_stop_open_nodes.return_value = _result()
    m.flash_idle_open_nodes.return_value = _result()
    m.update_open_nodes.return_value = _result()
    m.reset_profile_control_nodes.return_value = _result()
    m.update_profile_control_nodes.return_value = _result()
    m.reset_control_nodes.return_value = _result()
    m.update_control_nodes.return_value = _result()
    m.power_on_nodes.return_value = CommandsResult([])
    m.power_off_nodes.return_value = CommandsResult([])
    m.power_cycle_nodes.return_value = CommandsResult([])
    return m


@pytest.fixture
def service(mock_manager, mock_registry):
    return NodesService(mock_manager, mock_registry)


NODES = ["m3-1.site"]


def test_start_open_nodes(service, mock_manager, mock_registry):
    mock_manager.start_open_nodes.return_value = _result("m3-1.site", 0)
    result = service.start_open_nodes(NODES)
    mock_registry.get_wsn_drivers_for.assert_called_once_with(NODES)
    mock_manager.start_open_nodes.assert_called_once()
    assert result.to_dict() == {0: {"m3-1.site": ""}}


def test_nodes_without_driver_are_reported_as_failed(service, mock_manager):
    """A node the registry does not know must not vanish from the answer."""
    mock_manager.start_open_nodes.return_value = _result("m3-1.site", 0)
    result = service.start_open_nodes(["m3-1.site", "m3-2.site"])
    assert result.to_dict() == {0: {"m3-1.site": ""}, 1: {"m3-2.site": ""}}


def test_update_open_nodes_reports_missing_nodes(service, mock_manager):
    mock_manager.update_open_nodes.return_value = CommandsResult([])
    result = service.update_open_nodes(["m3-9.site"], b"fw", "fw.elf")
    assert result.to_dict() == {1: {"m3-9.site": ""}}


def test_stop_open_nodes(service, mock_manager):
    service.stop_open_nodes(NODES)
    mock_manager.stop_open_nodes.assert_called_once()


def test_reset_open_nodes(service, mock_manager):
    service.reset_open_nodes(NODES)
    mock_manager.reset_open_nodes.assert_called_once()


def test_debug_start_open_nodes(service, mock_manager):
    service.debug_start_open_nodes(NODES)
    mock_manager.debug_start_open_nodes.assert_called_once()


def test_debug_stop_open_nodes(service, mock_manager):
    service.debug_stop_open_nodes(NODES)
    mock_manager.debug_stop_open_nodes.assert_called_once()


def test_flash_idle_open_nodes(service, mock_manager):
    service.flash_idle_open_nodes(NODES)
    mock_manager.flash_idle_open_nodes.assert_called_once()


def test_update_open_nodes(service, mock_manager):
    service.update_open_nodes(NODES, b"\xff", "fw.elf", binary=True, offset=512)
    mock_manager.update_open_nodes.assert_called_once_with(
        [], b"\xff", "fw.elf", True, 512
    )


def test_reset_profile_control_nodes(service, mock_manager):
    service.reset_profile_control_nodes(NODES)
    mock_manager.reset_profile_control_nodes.assert_called_once()


def test_update_profile_control_nodes(service, mock_manager):
    profile = M3Profile(profilename="p", power="dc")
    service.update_profile_control_nodes(NODES, profile)
    mock_manager.update_profile_control_nodes.assert_called_once_with([], profile)


def test_reset_control_nodes(service, mock_manager):
    service.reset_control_nodes(NODES)
    mock_manager.reset_control_nodes.assert_called_once()


def test_update_control_nodes(service, mock_manager):
    service.update_control_nodes(NODES, b"\xab", "cn.elf")
    mock_manager.update_control_nodes.assert_called_once_with([], b"\xab", "cn.elf")

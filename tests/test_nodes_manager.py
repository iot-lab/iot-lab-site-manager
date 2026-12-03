# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import MagicMock

import pytest

from app.managers.nodes_manager import NodesManager
from app.schemas.profile import M3Profile
from app.schemas.result import CommandResult


def make_wsn(addr, ret=0):
    d = MagicMock()
    d.network_address = addr
    result = CommandResult(addr, ret)
    for method in (
        "start_open_node",
        "stop_open_node",
        "reset_open_node",
        "debug_start_open_node",
        "debug_stop_open_node",
        "flash_idle_open_node",
        "reset_profile_control_node",
        "reset_control_node",
    ):
        getattr(d, method).return_value = result
    d.update_open_node.return_value = result
    d.update_profile_control_node.return_value = result
    d.update_control_node.return_value = result
    return d


@pytest.fixture
def manager():
    return NodesManager()


@pytest.fixture
def two_nodes():
    return [make_wsn("m3-1.site"), make_wsn("m3-2.site")]


def test_start_open_nodes(manager, two_nodes):
    result = manager.start_open_nodes(two_nodes)
    assert set(result.to_dict()[0]) == {"m3-1.site", "m3-2.site"}


def test_stop_open_nodes(manager, two_nodes):
    result = manager.stop_open_nodes(two_nodes)
    assert set(result.to_dict()[0]) == {"m3-1.site", "m3-2.site"}


def test_reset_open_nodes(manager, two_nodes):
    result = manager.reset_open_nodes(two_nodes)
    assert 0 in result.to_dict()


def test_debug_start_open_nodes(manager, two_nodes):
    result = manager.debug_start_open_nodes(two_nodes)
    assert 0 in result.to_dict()


def test_debug_stop_open_nodes(manager, two_nodes):
    result = manager.debug_stop_open_nodes(two_nodes)
    assert 0 in result.to_dict()


def test_flash_idle_open_nodes(manager, two_nodes):
    result = manager.flash_idle_open_nodes(two_nodes)
    assert 0 in result.to_dict()


def test_update_open_nodes(manager, two_nodes):
    result = manager.update_open_nodes(two_nodes, b"\x00\x01", "fw.elf")
    assert 0 in result.to_dict()
    for d in two_nodes:
        d.update_open_node.assert_called_once_with(b"\x00\x01", "fw.elf", False, 0)


def test_update_open_nodes_binary(manager, two_nodes):
    result = manager.update_open_nodes(
        two_nodes, b"\xff", "fw.bin", binary=True, offset=256
    )
    assert 0 in result.to_dict()
    for d in two_nodes:
        d.update_open_node.assert_called_once_with(b"\xff", "fw.bin", True, 256)


def test_reset_profile_control_nodes(manager, two_nodes):
    result = manager.reset_profile_control_nodes(two_nodes)
    assert 0 in result.to_dict()


def test_update_profile_control_nodes(manager, two_nodes):
    profile = M3Profile(profilename="p", power="dc")
    result = manager.update_profile_control_nodes(two_nodes, profile)
    assert 0 in result.to_dict()
    for d in two_nodes:
        d.update_profile_control_node.assert_called_once_with(profile)


def test_reset_control_nodes(manager, two_nodes):
    result = manager.reset_control_nodes(two_nodes)
    assert 0 in result.to_dict()


def test_update_control_nodes(manager, two_nodes):
    result = manager.update_control_nodes(two_nodes, b"\xab\xcd", "cn.elf")
    assert 0 in result.to_dict()


def test_failed_node_returns_error(manager):
    bad = make_wsn("m3-bad", ret=1)
    result = manager.start_open_nodes([bad])
    assert 1 in result.to_dict()


def test_exception_in_worker(manager):
    d = MagicMock()
    d.network_address = "m3-err"
    d.start_open_node.side_effect = RuntimeError("kaboom")
    result = manager.start_open_nodes([d])
    assert 1 in result.to_dict()

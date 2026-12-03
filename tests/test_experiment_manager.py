# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import MagicMock

import pytest

from app.managers.experiment_manager import ExperimentManager
from app.schemas.experiment import ExperimentSite
from app.schemas.result import CommandResult


def make_driver(addr, ret=0):
    d = MagicMock()
    d.network_address = addr
    d.start_experiment.return_value = CommandResult(addr, ret)
    d.stop_experiment.return_value = CommandResult(addr, ret)
    return d


@pytest.fixture
def manager():
    return ExperimentManager()


@pytest.fixture
def exp_site():
    return ExperimentSite(
        owner="user1",
        nodes=["m3-1.site", "m3-2.site"],
        duration=10,
    )


def test_start_experiment(manager, exp_site):
    resources = [make_driver("m3-1.site"), make_driver("m3-2.site")]
    result = manager.start_experiment(resources, 42, exp_site, {})
    assert set(result.to_dict()[0]) == {"m3-1.site", "m3-2.site"}


def test_stop_experiment(manager, exp_site):
    resources = [make_driver("m3-1.site"), make_driver("m3-2.site")]
    result = manager.stop_experiment(resources, 42, exp_site)
    assert set(result.to_dict()[0]) == {"m3-1.site", "m3-2.site"}


def test_missing_node_filled_as_failure(manager, exp_site):
    # Only one resource returns; the other node should be marked failed
    resources = [make_driver("m3-1.site")]
    result = manager.start_experiment(resources, 42, exp_site, {})
    d = result.to_dict()
    assert "m3-1.site" in d[0]
    assert "m3-2.site" in d[1]


def test_failed_driver_reported(manager, exp_site):
    resources = [make_driver("m3-1.site", ret=1), make_driver("m3-2.site", ret=0)]
    result = manager.start_experiment(resources, 42, exp_site, {})
    d = result.to_dict()
    assert "m3-2.site" in d[0]
    assert "m3-1.site" in d[1]


def test_shutdown_does_not_raise(manager):
    manager.shutdown()


def test_collect_logs_exception_from_future(manager, exp_site):
    d = make_driver("m3-1.site")
    d.start_experiment.side_effect = RuntimeError("driver crash")
    result = manager.start_experiment([d], 42, exp_site, {})
    assert "m3-1.site" in result.to_dict().get(1, {})


def test_pool_timeout_reports_and_logs_late_nodes(manager, exp_site, caplog):
    import logging
    import threading
    from unittest.mock import patch

    release = threading.Event()
    slow = make_driver("m3-2.site")
    slow.start_experiment.side_effect = lambda *a: release.wait(5) and None
    resources = [make_driver("m3-1.site"), slow]
    with (
        patch("app.managers.experiment_manager._POOL_TIMEOUT", 0.2),
        caplog.at_level(logging.ERROR, logger="app.managers.experiment_manager"),
    ):
        result = manager.start_experiment(resources, 42, exp_site, {})
    release.set()
    assert set(result.to_dict()[1]) == {"m3-2.site"}
    assert "1 node(s) did not answer" in caplog.text
    assert "m3-2.site" in caplog.text

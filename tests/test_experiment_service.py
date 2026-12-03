# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import MagicMock, patch

import pytest

from app.core.config import Settings
from app.managers.experiment_manager import ExperimentManager
from app.managers.firewall_manager import FirewallManager
from app.managers.linux_distribution_manager import LinuxDistributionManager
from app.managers.script_run_manager import ScriptRunManager
from app.schemas.experiment import ExperimentSite, SiteAssociations
from app.schemas.result import CommandResult, CommandsResult
from app.services.driver_registry import DriverRegistry
from app.services.experiment_dao import ExperimentDao
from app.services.experiment_service import ExperimentService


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
def exp_site():
    return ExperimentSite(
        owner="user1",
        nodes=["m3-1.grenoble.iot-lab.info", "m3-2.grenoble.iot-lab.info"],
        duration=10,
    )


@pytest.fixture
def mock_dao(exp_site):
    dao = MagicMock(spec=ExperimentDao)
    dao.get_experiment_site.return_value = exp_site
    return dao


@pytest.fixture
def mock_registry():
    r = MagicMock(spec=DriverRegistry)
    r.get_drivers_for.return_value = []
    return r


@pytest.fixture
def mock_exp_manager():
    m = MagicMock(spec=ExperimentManager)
    m.start_experiment.return_value = CommandsResult(
        [CommandResult("m3-1.grenoble.iot-lab.info", 0)]
    )
    m.stop_experiment.return_value = CommandsResult(
        [CommandResult("m3-1.grenoble.iot-lab.info", 0)]
    )
    return m


@pytest.fixture
def service(settings, mock_dao, mock_registry, mock_exp_manager):
    return ExperimentService(
        settings=settings,
        experiment_manager=mock_exp_manager,
        firewall_manager=MagicMock(spec=FirewallManager),
        linux_distribution_manager=MagicMock(spec=LinuxDistributionManager),
        script_run_manager=MagicMock(spec=ScriptRunManager),
        driver_registry=mock_registry,
        experiment_dao=mock_dao,
    )


def _site_json(exp_site):
    return exp_site.model_dump_json().encode()


def test_start_experiment_success(service, exp_site, mock_exp_manager, mock_dao):
    result = service.start_experiment(42, _site_json(exp_site), {})
    mock_dao.save_experiment_site.assert_called_once()
    mock_dao.create_user_exp_dir.assert_called_once_with(42, "user1")
    mock_exp_manager.start_experiment.assert_called_once()
    assert 0 in result.to_dict()


def test_start_experiment_bad_json_returns_failure(service):
    result = service.start_experiment(42, b"not-json", {})
    assert 1 in result.to_dict()


def test_stop_experiment_success(service, mock_exp_manager, mock_dao):
    with patch("app.services.experiment_service.time.sleep"):
        result = service.stop_experiment(42)
    mock_dao.get_experiment_site.assert_called_once_with(42)
    mock_exp_manager.stop_experiment.assert_called_once()
    mock_dao.delete_experiment_site_files.assert_called_once_with(42)
    assert 0 in result.to_dict()


def test_stop_experiment_dao_raises(service, mock_dao):
    mock_dao.get_experiment_site.side_effect = FileNotFoundError("not found")
    with pytest.raises(FileNotFoundError):
        service.stop_experiment(99)
    # delete should still be attempted in finally
    mock_dao.delete_experiment_site_files.assert_called_once_with(99)


def test_stop_experiment_error_after_load_reports_failed_nodes(
    service, mock_exp_manager, mock_dao, exp_site
):
    mock_exp_manager.stop_experiment.side_effect = RuntimeError("gateway down")
    with patch("app.services.experiment_service.time.sleep"):
        result = service.stop_experiment(42)
    assert result.to_dict() == {1: {n: "" for n in exp_site.nodes}}
    mock_dao.delete_experiment_site_files.assert_called_once_with(42)


def test_run_experiment_script_success(service, exp_site):
    assoc = SiteAssociations()
    result = service.run_experiment_script(
        42, "user1", assoc.model_dump_json().encode(), {}
    )
    assert 0 in result.to_dict()
    assert "grenoble.iot-lab.info" in result.to_dict()[0]


def test_run_experiment_script_bad_json(service):
    result = service.run_experiment_script(42, "user1", b"bad", {})
    assert 1 in result.to_dict()


def test_kill_experiment_script(service):
    result = service.kill_experiment_script(42)
    assert 0 in result.to_dict()


def test_kill_experiment_script_exception(service):
    service._script_run_manager.teardown.side_effect = RuntimeError("fail")
    result = service.kill_experiment_script(42)
    assert 1 in result.to_dict()


def test_get_status_experiment_script(service):
    service._script_run_manager.get_status.return_value = "running"
    result = service.get_status_experiment_script(42)
    d = result.to_dict()
    assert 0 in d
    output = list(d[0].values())[0]
    assert output == "running"


def test_get_status_exception(service):
    service._script_run_manager.get_status.side_effect = RuntimeError("fail")
    result = service.get_status_experiment_script(42)
    assert 1 in result.to_dict()


def test_extract_script_files_no_associations():
    files = ExperimentService._extract_script_files(None, {"script.sh": b"#!/bin/sh"})
    assert files == {}


def test_extract_script_files_matches_by_name():
    assoc = SiteAssociations.model_validate(
        {"script": [{"scriptname": "run.sh", "sites": ["grenoble"]}]}
    )
    files = ExperimentService._extract_script_files(assoc, {"run.sh": b"#!/bin/sh"})
    assert "script" in files
    assert files["script"] == ("run.sh", b"#!/bin/sh")


def test_extract_script_files_double_dash_prefix():
    assoc = SiteAssociations.model_validate(
        {"script": [{"scriptname": "run.sh", "sites": ["grenoble"]}]}
    )
    # Uploaded field name uses "--" separator prefix
    files = ExperimentService._extract_script_files(
        assoc, {"exp42--run.sh": b"#!/bin/sh"}
    )
    assert "script" in files


def test_start_experiment_with_firmware(service, exp_site, mock_exp_manager):
    from app.schemas.experiment import FirmwareAssociation

    exp_site.firmwareassociations = [
        FirmwareAssociation(
            firmwarename="fw.elf",
            nodes=["m3-1.grenoble.iot-lab.info"],
        )
    ]
    result = service.start_experiment(42, _site_json(exp_site), {"fw.elf": b"\x7fELF"})
    assert 0 in result.to_dict()
    _, _, _, exp_files = mock_exp_manager.start_experiment.call_args[0]
    assert ("firmware", "fw.elf") in exp_files


def test_start_experiment_with_profiles(service, exp_site, mock_exp_manager):
    """Profiles present in exp_site are packed into exp_files."""
    from app.schemas.profile import M3Profile

    exp_site.profiles = {"p1": M3Profile(profilename="p1", power="dc")}
    result = service.start_experiment(42, _site_json(exp_site), {})
    assert 0 in result.to_dict()
    _, _, _, exp_files = mock_exp_manager.start_experiment.call_args[0]
    assert ("profile", "p1") in exp_files


def test_start_experiment_exception_with_saved_site(service, mock_dao, exp_site):
    """When start fails and the site was already persisted, returns failed(nodes)."""
    mock_dao.save_experiment_site.side_effect = RuntimeError("disk full")
    mock_dao.get_experiment_site.return_value = exp_site
    result = service.start_experiment(42, _site_json(exp_site), {})
    assert 1 in result.to_dict()
    assert "m3-1.grenoble.iot-lab.info" in result.to_dict()[1]


def test_start_experiment_double_exception_returns_unknown(service, mock_dao, exp_site):
    """When start fails AND get_experiment_site also fails, returns unknown failure."""
    mock_dao.save_experiment_site.side_effect = RuntimeError("disk full")
    mock_dao.get_experiment_site.side_effect = FileNotFoundError("gone")
    result = service.start_experiment(42, _site_json(exp_site), {})
    assert 1 in result.to_dict()
    assert "unknown" in result.to_dict()[1]


def test_start_experiment_with_script_runs_setup(service, exp_site, mock_dao):
    """Site associations with a script trigger script_run_manager.setup."""
    from app.schemas.experiment import ScriptAssociation, SiteAssociations

    exp_site.siteassociations = SiteAssociations(
        script=[ScriptAssociation(scriptname="run.sh", sites=["grenoble"])]
    )
    firmware_files = {"run.sh": b"#!/bin/sh"}
    mock_dao.save_experiment_site.return_value = None
    service.start_experiment(42, _site_json(exp_site), firmware_files)
    service._script_run_manager.setup.assert_called_once()


def test_start_experiment_without_frontend_skips_script(service, exp_site, mock_dao):
    """No frontend (local testbed): the experiment starts, its script is not run"""
    from app.schemas.experiment import ScriptAssociation, SiteAssociations

    exp_site.siteassociations = SiteAssociations(
        script=[ScriptAssociation(scriptname="run.sh", sites=["grenoble"])]
    )
    service._script_run_manager.enabled = False
    mock_dao.save_experiment_site.return_value = None
    service.start_experiment(42, _site_json(exp_site), {"run.sh": b"#!/bin/sh"})
    service._script_run_manager.setup.assert_not_called()


def test_stop_experiment_delete_fails_silently(service, mock_dao):
    """delete_experiment_site_files failure is logged but does not re-raise."""
    mock_dao.delete_experiment_site_files.side_effect = OSError("permission denied")
    with patch("app.services.experiment_service.time.sleep"):
        result = service.stop_experiment(42)
    assert 0 in result.to_dict()


# ---------------------------------------------------------------------------
# Logs: phases, duration, context
# ---------------------------------------------------------------------------


def _messages(caplog, name="app.services.experiment_service"):
    return [r.getMessage() for r in caplog.records if r.name == name]


def test_start_logs_phases_and_total(service, exp_site, caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="app.services.experiment_service"):
        service.start_experiment(42, _site_json(exp_site), {})
    messages = _messages(caplog)
    for phase in (
        "experiment directories",
        "Linux distribution setup",
        "firewall setup",
        "nodes start",
    ):
        assert any(m.startswith(f"{phase} done in ") for m in messages), phase
    assert any(
        m.startswith("Start experiment 42 done in ") and m.endswith("1 ok, 0 failed")
        for m in messages
    )


def test_stop_logs_phases_and_failed_phase(service, mock_exp_manager, caplog):
    import logging

    service._firewall_manager.teardown.side_effect = RuntimeError("ssh down")
    with (
        patch("app.services.experiment_service.time.sleep"),
        caplog.at_level(logging.INFO, logger="app.services.experiment_service"),
    ):
        result = service.stop_experiment(42)
    messages = _messages(caplog)
    assert any(m.startswith("nodes stop done in ") for m in messages)
    assert any(m.startswith("firewall teardown failed after ") for m in messages)
    assert 1 in result.to_dict()


def test_total_close_to_the_oar_timeout_is_a_warning(service, exp_site, caplog):
    import logging

    clock = iter([0.0] + [400.0] * 50)
    with (
        patch("app.services.experiment_service.time.monotonic", lambda: next(clock)),
        caplog.at_level(logging.INFO, logger="app.services.experiment_service"),
    ):
        service.start_experiment(42, _site_json(exp_site), {})
    (total,) = [
        r
        for r in caplog.records
        if r.getMessage().startswith("Start experiment 42 done")
    ]
    assert total.levelno == logging.WARNING
    assert "(OAR timeout 480s)" in total.getMessage()


def test_drivers_run_in_the_experiment_context(service, exp_site, mock_exp_manager):
    from app.core.log_context import current_context

    seen = {}
    mock_exp_manager.start_experiment.side_effect = lambda *a: (
        seen.setdefault("ctx", current_context())
        and CommandsResult([CommandResult("m3-1.grenoble.iot-lab.info", 0)])
    )
    service.start_experiment(42, _site_json(exp_site), {})
    assert seen["ctx"] == "exp=42 user=user1"


# ---------------------------------------------------------------------------
# Concurrency: the stops of experiments ending together
# ---------------------------------------------------------------------------


def test_stop_sleeps_outside_the_lock(service):
    """The 5 s wait of a stop does not hold the distribution lock: the stops
    of other experiments go on meanwhile."""
    held = []

    def sleep(_seconds):
        held.append(service._distribution_lock.locked())

    with patch("app.services.experiment_service.time.sleep", side_effect=sleep):
        service.stop_experiment(42)
    assert held == [False]


def test_stops_run_concurrently(service):
    """Two stops sleep at the same time instead of one after the other."""
    import threading

    sleeping = threading.Barrier(2, timeout=5)

    with patch(
        "app.services.experiment_service.time.sleep",
        side_effect=lambda _seconds: sleeping.wait(),
    ):
        threads = [
            threading.Thread(target=service.stop_experiment, args=(exp_id,))
            for exp_id in (42, 43)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
    assert not sleeping.broken
    assert service._firewall_manager.teardown.call_count == 2
    assert service._linux_distribution_manager.teardown.call_count == 2


def test_firewall_not_serialized_by_the_service(service, exp_site):
    """Two starts reach the firewall manager at the same time: it puts their
    rules in one script on the frontend (FirewallManager)."""
    import threading

    together = threading.Barrier(2, timeout=5)
    service._firewall_manager.setup.side_effect = lambda *_args: together.wait()
    threads = [
        threading.Thread(
            target=service.start_experiment, args=(exp_id, _site_json(exp_site), {})
        )
        for exp_id in (42, 43)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert not together.broken
    assert service._firewall_manager.setup.call_count == 2


def test_stop_without_linux_nodes_does_not_wait(service):
    service._linux_distribution_manager.concerns.return_value = False
    with patch("app.services.experiment_service.time.sleep") as sleep:
        service.stop_experiment(42)
    sleep.assert_not_called()
    service._linux_distribution_manager.teardown.assert_called_once()


def test_stop_with_linux_nodes_waits(service):
    service._linux_distribution_manager.concerns.return_value = True
    with patch("app.services.experiment_service.time.sleep") as sleep:
        service.stop_experiment(42)
    sleep.assert_called_once_with(5)

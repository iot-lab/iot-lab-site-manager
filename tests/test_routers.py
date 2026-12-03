# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.deps import get_driver_registry, get_experiment_service, get_nodes_service
from app.schemas.experiment import ExperimentSite, SiteAssociations
from app.schemas.result import CommandResult, CommandsResult


def _ok_result(*addrs):
    return CommandsResult([CommandResult(a, 0) for a in addrs])


@pytest.fixture(scope="module")
def app():
    get_settings.cache_clear()
    get_driver_registry.cache_clear()
    get_experiment_service.cache_clear()
    get_nodes_service.cache_clear()
    from app.main import app as _app

    return _app


@pytest.fixture
def mock_exp_svc():
    svc = MagicMock()
    svc.start_experiment.return_value = _ok_result("m3-1.site")
    svc.stop_experiment.return_value = _ok_result("m3-1.site")
    svc.run_experiment_script.return_value = _ok_result("frontend")
    svc.kill_experiment_script.return_value = _ok_result("frontend")
    svc.get_status_experiment_script.return_value = _ok_result("frontend")
    return svc


@pytest.fixture
def mock_nodes_svc():
    svc = MagicMock()
    for method in (
        "start_open_nodes",
        "stop_open_nodes",
        "reset_open_nodes",
        "debug_start_open_nodes",
        "debug_stop_open_nodes",
        "flash_idle_open_nodes",
        "reset_control_nodes",
        "reset_profile_control_nodes",
        "update_open_nodes",
        "update_control_nodes",
        "update_profile_control_nodes",
    ):
        getattr(svc, method).return_value = _ok_result("m3-1.site")
    return svc


@pytest.fixture
def mock_registry():
    r = MagicMock()
    r.load = MagicMock()
    return r


@pytest.fixture
def client(app, mock_exp_svc, mock_nodes_svc, mock_registry):
    app.dependency_overrides[get_experiment_service] = lambda: mock_exp_svc
    app.dependency_overrides[get_nodes_service] = lambda: mock_nodes_svc
    app.dependency_overrides[get_driver_registry] = lambda: mock_registry
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    app.dependency_overrides.clear()


# --- /health ---


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


# --- experiments router ---


def test_start_experiment(client, mock_exp_svc):
    exp_site = ExperimentSite(owner="u1", nodes=["m3-1.site"], duration=10)
    resp = client.post(
        "/experiments/42",
        files=[
            (
                "files",
                ("exp.json", exp_site.model_dump_json().encode(), "application/json"),
            )
        ],
    )
    assert resp.status_code == 200
    mock_exp_svc.start_experiment.assert_called_once()
    assert "0" in resp.json()


def test_start_experiment_with_firmware(client, mock_exp_svc):
    exp_site = ExperimentSite(owner="u1", nodes=["m3-1.site"], duration=10)
    resp = client.post(
        "/experiments/42",
        files=[
            (
                "files",
                ("exp.json", exp_site.model_dump_json().encode(), "application/json"),
            ),
            ("files", ("fw.elf", b"\x7fELF", "application/octet-stream")),
        ],
    )
    assert resp.status_code == 200
    _, fw_files = mock_exp_svc.start_experiment.call_args[0][1:]
    assert "fw.elf" in fw_files


def test_start_experiment_json_chosen_by_content_type(client, mock_exp_svc):
    """A script config named *.json must not replace the experiment JSON."""
    exp_site = ExperimentSite(owner="u1", nodes=["m3-1.site"], duration=10)
    exp_json = exp_site.model_dump_json().encode()
    resp = client.post(
        "/experiments/42",
        files=[
            ("files", ("42grenoble.json", exp_json, "application/json")),
            ("files", ("config.json", b"KEY=1", "application/octet-stream")),
        ],
    )
    assert resp.status_code == 200
    exp_data, files = mock_exp_svc.start_experiment.call_args[0][1:]
    assert ExperimentSite.model_validate_json(exp_data).owner == "u1"
    assert files == {"config.json": b"KEY=1"}


def test_start_experiment_json_falls_back_to_extension(client, mock_exp_svc):
    exp_site = ExperimentSite(owner="u1", nodes=["m3-1.site"], duration=10)
    resp = client.post(
        "/experiments/42",
        files=[
            ("files", ("fw.elf", b"\x7fELF", "application/octet-stream")),
            (
                "files",
                ("exp.json", exp_site.model_dump_json().encode(), "text/plain"),
            ),
        ],
    )
    assert resp.status_code == 200
    exp_data, files = mock_exp_svc.start_experiment.call_args[0][1:]
    assert ExperimentSite.model_validate_json(exp_data).owner == "u1"
    assert files == {"fw.elf": b"\x7fELF"}


def test_start_experiment_missing_json(client):
    resp = client.post(
        "/experiments/42",
        files=[("files", ("fw.elf", b"\x7fELF", "application/octet-stream"))],
    )
    assert resp.status_code == 400


def test_stop_experiment(client, mock_exp_svc):
    resp = client.delete("/experiments/42")
    assert resp.status_code == 200
    mock_exp_svc.stop_experiment.assert_called_once_with(42)


def test_stop_experiment_service_raises(client, mock_exp_svc):
    mock_exp_svc.stop_experiment.side_effect = RuntimeError("boom")
    resp = client.delete("/experiments/99")
    assert resp.status_code == 500


def test_kill_experiment_script(client, mock_exp_svc):
    resp = client.put("/experiments/42")
    assert resp.status_code == 200
    mock_exp_svc.kill_experiment_script.assert_called_once_with(42)


def test_get_experiment_script_status(client, mock_exp_svc):
    resp = client.get("/experiments/42")
    assert resp.status_code == 200
    mock_exp_svc.get_status_experiment_script.assert_called_once_with(42)


def test_run_experiment_script(client, mock_exp_svc):
    assoc = SiteAssociations()
    resp = client.post(
        "/experiments/42/script",
        files=[
            (
                "files",
                ("assoc.json", assoc.model_dump_json().encode(), "application/json"),
            )
        ],
    )
    assert resp.status_code == 200
    mock_exp_svc.run_experiment_script.assert_called_once()


def test_run_experiment_script_legacy_query_flag(client, mock_exp_svc):
    """Java contract: POST /experiments/{id}?run runs a script, not a start."""
    assoc = SiteAssociations()
    resp = client.post(
        "/experiments/42?run",
        files=[
            (
                "files",
                ("assoc.json", assoc.model_dump_json().encode(), "application/json"),
            )
        ],
    )
    assert resp.status_code == 200
    mock_exp_svc.run_experiment_script.assert_called_once()
    mock_exp_svc.start_experiment.assert_not_called()


def test_run_experiment_script_legacy_user_path(client, mock_exp_svc):
    assoc = SiteAssociations()
    resp = client.post(
        "/experiments/42/script/jdoe?run",
        files=[
            (
                "files",
                ("assoc.json", assoc.model_dump_json().encode(), "application/json"),
            )
        ],
    )
    assert resp.status_code == 200
    args = mock_exp_svc.run_experiment_script.call_args[0]
    assert args[0] == 42
    assert args[1] == "jdoe"


def test_run_experiment_script_missing_json(client):
    resp = client.post(
        "/experiments/42/script",
        files=[("files", ("script.sh", b"#!/bin/sh", "application/octet-stream"))],
    )
    assert resp.status_code == 400


# --- nodes router ---


@pytest.mark.parametrize(
    "cmd",
    [
        "start",
        "stop",
        "reset",
        "debug-start",
        "debug-stop",
        "update-idle",
        "cn-reset",
        "profile-reset",
    ],
)
def test_node_commands(client, cmd):
    """Java contract: the command is the first query parameter name."""
    resp = client.post(f"/nodes?{cmd}", json=["m3-1.site"])
    assert resp.status_code == 200
    assert "0" in resp.json()


@pytest.mark.parametrize("cmd", ["start", "cn-reset"])
def test_node_commands_cmd_param_style(client, cmd):
    resp = client.post(f"/nodes?cmd={cmd}", json=["m3-1.site"])
    assert resp.status_code == 200
    assert "0" in resp.json()


def test_node_unknown_command(client):
    """Java contract: unknown command raises an internal server error."""
    resp = client.post("/nodes?bogus", json=["m3-1.site"])
    assert resp.status_code == 500


def test_node_command_missing_query(client):
    resp = client.post("/nodes", json=["m3-1.site"])
    assert resp.status_code == 500


def test_update_open_nodes(client, mock_nodes_svc):
    resp = client.post(
        "/nodes?update",
        files=[
            (
                "files",
                ("nodes.json", json.dumps(["m3-1.site"]).encode(), "application/json"),
            ),
            ("files", ("fw.elf", b"\x7fELF", "application/octet-stream")),
        ],
    )
    assert resp.status_code == 200
    mock_nodes_svc.update_open_nodes.assert_called_once()


def test_update_open_nodes_missing_json(client):
    resp = client.post(
        "/nodes?update",
        files=[("files", ("fw.elf", b"\x7fELF", "application/octet-stream"))],
    )
    assert resp.status_code == 400


def test_update_open_nodes_binary_flag(client, mock_nodes_svc):
    resp = client.post(
        "/nodes?update&binary=true&offset=256",
        files=[
            (
                "files",
                ("nodes.json", json.dumps(["m3-1.site"]).encode(), "application/json"),
            ),
            ("files", ("fw.bin", b"\xff\xff", "application/octet-stream")),
        ],
    )
    assert resp.status_code == 200
    mock_nodes_svc.update_open_nodes.assert_called_once_with(
        ["m3-1.site"], b"\xff\xff", "fw.bin", True, 256
    )


def test_update_open_nodes_bad_offset_defaults_to_zero(client, mock_nodes_svc):
    resp = client.post(
        "/nodes?update&binary=true&offset=oops",
        files=[
            (
                "files",
                ("nodes.json", json.dumps(["m3-1.site"]).encode(), "application/json"),
            ),
            ("files", ("fw.bin", b"\xff\xff", "application/octet-stream")),
        ],
    )
    assert resp.status_code == 200
    mock_nodes_svc.update_open_nodes.assert_called_once_with(
        ["m3-1.site"], b"\xff\xff", "fw.bin", True, 0
    )


def test_cn_update(client, mock_nodes_svc):
    resp = client.post(
        "/nodes?cn-update",
        files=[
            (
                "files",
                ("nodes.json", json.dumps(["m3-1.site"]).encode(), "application/json"),
            ),
            ("files", ("cn.elf", b"\x7fELF", "application/octet-stream")),
        ],
    )
    assert resp.status_code == 200
    mock_nodes_svc.update_control_nodes.assert_called_once()


def test_cn_update_missing_json(client):
    resp = client.post(
        "/nodes?cn-update",
        files=[("files", ("cn.elf", b"\x7fELF", "application/octet-stream"))],
    )
    assert resp.status_code == 400


def test_update_profile(client, mock_nodes_svc):
    """Java contract: POST /nodes?profile with {"update": ..., "nodes": ...}."""
    resp = client.post(
        "/nodes?profile",
        json={
            "update": {"profilename": "p1", "power": "dc"},
            "nodes": ["m3-1.site"],
        },
    )
    assert resp.status_code == 200
    nodes, profile = mock_nodes_svc.update_profile_control_nodes.call_args[0]
    assert nodes == ["m3-1.site"]
    assert profile.profilename == "p1"


def test_update_profile_bad_payload(client):
    resp = client.post("/nodes?profile", json={"nodes": ["m3-1.site"]})
    assert resp.status_code == 500


def test_update_nodes_properties(client, mock_registry):
    resp = client.put("/nodes")
    assert resp.status_code == 200
    mock_registry.load.assert_called_once()


def test_update_nodes_properties_failure_is_a_failed_site(client, mock_registry):
    mock_registry.load.return_value = False
    resp = client.put("/nodes")
    assert resp.status_code == 200
    assert list(resp.json()) == ["1"]

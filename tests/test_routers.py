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
    resp = client.post(f"/nodes?cmd={cmd}", json=["m3-1.site"])
    assert resp.status_code == 200
    assert "0" in resp.json()


def test_node_unknown_command(client):
    resp = client.post("/nodes?cmd=bogus", json=["m3-1.site"])
    assert resp.status_code == 400


def test_update_open_nodes(client, mock_nodes_svc):
    resp = client.post(
        "/nodes/update",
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
        "/nodes/update",
        files=[("files", ("fw.elf", b"\x7fELF", "application/octet-stream"))],
    )
    assert resp.status_code == 400


def test_update_open_nodes_binary_flag(client, mock_nodes_svc):
    resp = client.post(
        "/nodes/update?binary=true&offset=256",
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


def test_cn_update(client, mock_nodes_svc):
    resp = client.post(
        "/nodes/cn-update",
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
        "/nodes/cn-update",
        files=[("files", ("cn.elf", b"\x7fELF", "application/octet-stream"))],
    )
    assert resp.status_code == 400


def test_update_nodes_properties(client, mock_registry):
    resp = client.put("/nodes")
    assert resp.status_code == 200
    mock_registry.load.assert_called_once()

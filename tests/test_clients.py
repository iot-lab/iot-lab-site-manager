# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import MagicMock, patch

import pytest

from app.clients import ssh_client
from app.clients.rest_client import RestClient
from app.clients.ssh_client import CONNECT_TIMEOUT, SshClient

# --- RestClient ---


def _mock_response(json_data, status=200):
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = json_data
    resp.raise_for_status = MagicMock()
    return resp


@pytest.fixture
def rest():
    client = RestClient("http://192.168.1.1:8080/")
    client._client = MagicMock()
    return client


def test_rest_get(rest):
    rest._client.get.return_value = _mock_response({"ret": 0})
    result = rest.get("status")
    assert result == {"ret": 0}
    rest._client.get.assert_called_once_with("http://192.168.1.1:8080/status")


def test_rest_put(rest):
    rest._client.put.return_value = _mock_response({"ret": 0})
    result = rest.put("open/start")
    assert result == {"ret": 0}


def test_rest_post_json(rest):
    rest._client.post.return_value = _mock_response({"ret": 0})
    result = rest.post_json("exp/update", '{"profilename":"p"}')
    assert result == {"ret": 0}
    _, kwargs = rest._client.post.call_args
    assert kwargs["headers"]["Content-Type"] == "application/json"


def test_rest_post_multipart(rest):
    rest._client.post.return_value = _mock_response({"ret": 0})
    files = {"firmware": ("fw.elf", b"\x7fELF")}
    result = rest.post_multipart("open/flash", files, {"binary": "true"})
    assert result == {"ret": 0}
    rest._client.post.assert_called_once()


def test_rest_delete(rest):
    rest._client.delete.return_value = _mock_response({"ret": 0})
    result = rest.delete("exp/stop")
    assert result == {"ret": 0}


def test_rest_url_strips_slash():
    c = RestClient("http://host:8080")
    c._client = MagicMock()
    c._client.get.return_value = _mock_response({"ret": 0})
    c.get("/status")
    c._client.get.assert_called_once_with("http://host:8080/status")


def test_rest_reuses_one_client_and_closes():
    """The underlying httpx.Client must be created once and closeable."""
    with patch("app.clients.rest_client.httpx.Client") as MockClient:
        c = RestClient("http://host:8080")
        MockClient.assert_called_once()
        instance = MockClient.return_value
        instance.get.return_value = _mock_response({"ret": 0})
        c.get("status")
        c.get("status")
        assert instance.get.call_count == 2
        c.close()
        instance.close.assert_called_once()


def test_rest_clients_share_one_ssl_context():
    """One SSL context for all the drivers, not one CA bundle per node."""
    with patch("app.clients.rest_client.httpx.Client") as MockClient:
        RestClient("http://host1:8080")
        RestClient("http://host2:8080")
    contexts = [call.kwargs["verify"] for call in MockClient.call_args_list]
    assert contexts[0] is contexts[1]


# --- SshClient ---


@pytest.fixture
def ssh():
    ssh_client._KEYS.clear()
    return SshClient("root", "/root/.ssh/id_rsa", port=2222)


def _mock_ssh_connect(mock_paramiko, stdout_lines=None, stderr_lines=None, exit_code=0):
    client_instance = MagicMock()
    mock_paramiko.SSHClient.return_value = client_instance

    stdout = MagicMock()
    stdout.readlines.return_value = [ln + "\n" for ln in (stdout_lines or [])]
    stdout.channel.recv_exit_status.return_value = exit_code

    stderr = MagicMock()
    stderr.readlines.return_value = [ln + "\n" for ln in (stderr_lines or [])]

    client_instance.exec_command.return_value = (MagicMock(), stdout, stderr)
    return client_instance


def test_ssh_exec_returns_output(ssh):
    with patch("app.clients.ssh_client.paramiko") as mock_para:
        client_inst = _mock_ssh_connect(mock_para, stdout_lines=["hello"])
        result = ssh.exec_ssh("myhost", "echo hello")
    assert "hello" in result
    client_inst.connect.assert_called_once_with(
        hostname="myhost",
        port=2222,
        username="root",
        pkey=mock_para.PKey.from_path.return_value,
        look_for_keys=False,
        allow_agent=False,
        timeout=CONNECT_TIMEOUT,
        banner_timeout=CONNECT_TIMEOUT,
        auth_timeout=CONNECT_TIMEOUT,
    )
    client_inst.close.assert_called_once()


def test_ssh_key_read_once(ssh):
    with patch("app.clients.ssh_client.paramiko") as mock_para:
        _mock_ssh_connect(mock_para, stdout_lines=["ok"])
        ssh.exec_ssh("host1", "true")
        ssh.exec_ssh("host2", "true")
        SshClient("root", "/root/.ssh/id_rsa", port=2222).exec_ssh("host3", "true")
    mock_para.PKey.from_path.assert_called_once_with("/root/.ssh/id_rsa")


def test_ssh_exec_logs_on_nonzero(ssh, caplog):
    import logging

    with patch("app.clients.ssh_client.paramiko") as mock_para:
        _mock_ssh_connect(mock_para, stderr_lines=["error"], exit_code=1)
        with caplog.at_level(logging.WARNING, logger="app.clients.ssh_client"):
            ssh.exec_ssh("myhost", "bad-cmd")
    message = caplog.records[0].getMessage()
    assert caplog.records[0].levelno == logging.WARNING
    assert "failed on myhost (exit 1): bad-cmd" in message
    assert "err: error" in message


def test_ssh_session_reuses_one_connection(ssh):
    """Several commands in one session must share a single SSH connection."""
    with patch("app.clients.ssh_client.paramiko") as mock_para:
        client_inst = _mock_ssh_connect(mock_para, stdout_lines=["ok"])
        with ssh.session("myhost") as session:
            session.exec("cmd1")
            session.exec("cmd2")
    client_inst.connect.assert_called_once()
    assert client_inst.exec_command.call_count == 2
    client_inst.close.assert_called_once()


def test_ssh_exec_sftp(ssh):
    import os
    import tempfile

    with tempfile.NamedTemporaryFile(delete=False) as f:
        f.write(b"content")
        local_path = f.name

    try:
        with patch("app.clients.ssh_client.paramiko") as mock_para:
            client_inst = MagicMock()
            mock_para.SSHClient.return_value = client_inst
            mock_para.AutoAddPolicy.return_value = MagicMock()
            sftp = MagicMock()
            client_inst.open_sftp.return_value = sftp

            ssh.exec_sftp("myhost", "/tmp", local_path, "dest_file", 0o755)

        sftp.chdir.assert_called_once_with("/tmp")
        sftp.put.assert_called_once_with(local_path, "dest_file")
        sftp.chmod.assert_called_once_with("dest_file", 0o755)
        sftp.close.assert_called_once()
        client_inst.close.assert_called_once()
    finally:
        os.unlink(local_path)


# ---------------------------------------------------------------------------
# log_gateway_error
# ---------------------------------------------------------------------------


def _status_error(code, url="http://172.16.10.4:8080/open/stop"):
    import httpx

    request = httpx.Request("PUT", url)
    response = httpx.Response(code, request=request)
    return httpx.HTTPStatusError("boom", request=request, response=response)


def test_log_gateway_error_http_status_is_one_warning_line(caplog):
    import logging

    from app.clients.rest_client import log_gateway_error

    logger = logging.getLogger("test.gateway")
    with caplog.at_level(logging.WARNING, logger="test.gateway"):
        log_gateway_error(logger, "PUT open/stop", "rpi-pico-4", _status_error(404))
    assert len(caplog.records) == 1
    record = caplog.records[0]
    assert record.levelno == logging.WARNING
    assert "gateway answered 404" in record.getMessage()
    assert "rpi-pico-4" in record.getMessage()
    assert record.exc_info is None


def test_log_gateway_error_transport_error_is_one_warning_line(caplog):
    import logging

    import httpx

    from app.clients.rest_client import log_gateway_error

    logger = logging.getLogger("test.gateway")
    with caplog.at_level(logging.WARNING, logger="test.gateway"):
        log_gateway_error(
            logger, "start_experiment", "m3-2", httpx.ConnectError("No route to host")
        )
    assert len(caplog.records) == 1
    assert "No route to host" in caplog.records[0].getMessage()
    assert "ConnectError" in caplog.records[0].getMessage()
    assert caplog.records[0].exc_info is None


def test_log_gateway_error_unexpected_keeps_traceback(caplog):
    import logging

    from app.clients.rest_client import log_gateway_error

    logger = logging.getLogger("test.gateway")
    try:
        raise ValueError("bad json")
    except ValueError as exc:
        with caplog.at_level(logging.ERROR, logger="test.gateway"):
            log_gateway_error(logger, "start_experiment", "m3-2", exc)
    assert caplog.records[0].exc_info is not None


# --- Logs ---


def test_rest_slow_call_is_a_warning(rest, caplog):
    import logging

    rest._client.get.return_value = _mock_response({"ret": 0})
    clock = iter([0.0, 23.5])
    with (
        patch("app.clients.rest_client.time.monotonic", lambda: next(clock)),
        caplog.at_level(logging.DEBUG, logger="app.clients.rest_client"),
    ):
        rest.get("status")
    (record,) = caplog.records
    assert record.levelno == logging.WARNING
    assert record.getMessage() == (
        "Slow gateway: GET http://192.168.1.1:8080/status answered 200 in 23.5s"
    )


def test_ssh_connection_failure_is_logged(ssh, caplog):
    import logging

    with patch("app.clients.ssh_client.paramiko") as mock_para:
        client = mock_para.SSHClient.return_value
        client.connect.side_effect = OSError("No route to host")
        with caplog.at_level(logging.ERROR, logger="app.clients.ssh_client"):
            with pytest.raises(OSError):
                ssh.exec_ssh("192.168.1.10", "true")
    assert caplog.records[0].getMessage() == (
        "SSH connection to root@192.168.1.10:2222 failed: No route to host (OSError)"
    )
    client.close.assert_called_once()


def test_ssh_kept_session_reused_until_closed(ssh):
    with patch("app.clients.ssh_client.paramiko") as mock_para:
        client_inst = _mock_ssh_connect(mock_para, stdout_lines=["ok"])
        client_inst.get_transport.return_value.is_active.return_value = True
        with ssh.kept_session("frontend") as session:
            session.run("true")
        with ssh.kept_session("frontend") as session:
            session.run("true")
        # one connection for both
        client_inst.connect.assert_called_once()
        client_inst.close.assert_not_called()
        # closed by the server: opened again
        client_inst.get_transport.return_value.is_active.return_value = False
        with ssh.kept_session("frontend"):
            pass
        assert client_inst.connect.call_count == 2
        ssh.close()
        client_inst.close.assert_called()


def test_ssh_kept_session_closed_after_an_error(ssh):
    with patch("app.clients.ssh_client.paramiko") as mock_para:
        client_inst = _mock_ssh_connect(mock_para)
        client_inst.get_transport.return_value.is_active.return_value = True
        with pytest.raises(RuntimeError):
            with ssh.kept_session("frontend"):
                raise RuntimeError("broken")
        client_inst.close.assert_called_once()
        with ssh.kept_session("frontend"):
            pass
        assert client_inst.connect.call_count == 2


def test_ssh_run_script_on_stdin(ssh):
    with patch("app.clients.ssh_client.paramiko") as mock_para:
        client_inst = _mock_ssh_connect(mock_para, stdout_lines=["done"])
        stdin = client_inst.exec_command.return_value[0]
        with ssh.session("frontend") as session:
            status, out = session.run_script("echo done\n")
    client_inst.exec_command.assert_called_once_with("sh -s")
    stdin.write.assert_called_once_with("echo done\n")
    stdin.channel.shutdown_write.assert_called_once()
    assert status == 0 and "done" in out

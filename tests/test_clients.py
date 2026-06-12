from unittest.mock import MagicMock, patch

import pytest

from app.clients.rest_client import RestClient
from app.clients.ssh_client import SshClient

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


# --- SshClient ---


@pytest.fixture
def ssh():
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
        hostname="myhost", port=2222, username="root", key_filename="/root/.ssh/id_rsa"
    )
    client_inst.close.assert_called_once()


def test_ssh_exec_logs_on_nonzero(ssh, caplog):
    import logging

    with patch("app.clients.ssh_client.paramiko") as mock_para:
        _mock_ssh_connect(mock_para, stderr_lines=["error"], exit_code=1)
        with caplog.at_level(logging.INFO, logger="app.clients.ssh_client"):
            ssh.exec_ssh("myhost", "bad-cmd")
    assert any("SSH error" in r.message for r in caplog.records)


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

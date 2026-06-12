import logging

import paramiko

logger = logging.getLogger(__name__)


class SshClient:
    """Paramiko-based SSH/SFTP client (replaces JSch SshClient.java)."""

    def __init__(self, user: str, private_key_path: str, port: int = 2222) -> None:
        self.user = user
        self.private_key_path = private_key_path
        self.port = port

    def _connect(self, host: str) -> paramiko.SSHClient:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(
            hostname=host,
            port=self.port,
            username=self.user,
            key_filename=self.private_key_path,
        )
        return client

    def exec_ssh(self, host: str, cmd: str) -> str:
        """Execute a command via SSH, return combined stdout+stderr as string."""
        client = self._connect(host)
        try:
            _, stdout, stderr = client.exec_command(cmd)
            out_lines = [f"input: {ln.rstrip()}" for ln in stdout.readlines()]
            err_lines = [f"err: {ln.rstrip()}" for ln in stderr.readlines()]
            result = err_lines + out_lines
            exit_status = stdout.channel.recv_exit_status()
            if exit_status != 0:
                logger.info("SSH error (%s): %s", cmd, result)
            return str(result)
        finally:
            client.close()

    def exec_sftp(
        self,
        host: str,
        remote_dir: str,
        local_path: str,
        remote_name: str,
        mode: int = 0o644,
    ) -> None:
        """Upload a local file to remote_dir/remote_name with given chmod mode."""
        client = self._connect(host)
        try:
            sftp = client.open_sftp()
            sftp.chdir(remote_dir)
            sftp.put(local_path, remote_name)
            sftp.chmod(remote_name, mode)
            sftp.close()
        finally:
            client.close()

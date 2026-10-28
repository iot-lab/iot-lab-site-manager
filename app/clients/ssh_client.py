import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager

import paramiko

logger = logging.getLogger(__name__)

# Seconds to establish the TCP connection and the SSH session: a host
# filtered by a firewall otherwise blocks the caller for the kernel TCP
# timeout (about 130s), a large part of the OAR prologue (480s)
CONNECT_TIMEOUT = 15

# Private keys by path, read once: paramiko reads and checks the key at
# each connection given a key_filename (30 ms for RSA 2048, the GIL held),
# most of the CPU of the site manager under load
_KEYS: dict[str, paramiko.PKey] = {}


def _private_key(path: str) -> paramiko.PKey:
    key = _KEYS.get(path)
    if key is None:
        key = paramiko.PKey.from_path(path)
        _KEYS[path] = key
    return key


class SshSession:
    """An open SSH connection on which several commands or uploads run."""

    def __init__(self, client: paramiko.SSHClient, host: str = "") -> None:
        self._client = client
        self._host = host

    def exec(self, cmd: str) -> str:
        """Execute a command, return combined stdout+stderr as string."""
        return self.run(cmd)[1]

    def run(self, cmd: str) -> tuple[int, str]:
        """Execute a command, return its exit status and combined
        stdout+stderr as string."""
        started = time.monotonic()
        _, stdout, stderr = self._client.exec_command(cmd)
        out_lines = [f"input: {ln.rstrip()}" for ln in stdout.readlines()]
        err_lines = [f"err: {ln.rstrip()}" for ln in stderr.readlines()]
        result = err_lines + out_lines
        exit_status = stdout.channel.recv_exit_status()
        logger.debug(
            "SSH %s: %s: exit %d in %.1fs",
            self._host,
            cmd,
            exit_status,
            time.monotonic() - started,
        )
        if exit_status != 0:
            # The callers go on (like the Java service did): this line is
            # the only trace of a failed firewall, distribution or script
            # command, so it names the host, the exit status and stderr.
            logger.warning(
                "SSH command failed on %s (exit %d): %s: %s",
                self._host,
                exit_status,
                cmd,
                err_lines or out_lines,
            )
        return exit_status, str(result)

    def run_output(self, cmd: str) -> tuple[int, str, str]:
        """Execute a command, return its exit status, stdout and stderr
        (stdout is a result of the command, not a log)."""
        started = time.monotonic()
        _, stdout, stderr = self._client.exec_command(cmd)
        out = stdout.read().decode(errors="replace")
        err = stderr.read().decode(errors="replace")
        exit_status = stdout.channel.recv_exit_status()
        logger.debug(
            "SSH %s: %s: exit %d in %.1fs",
            self._host,
            cmd,
            exit_status,
            time.monotonic() - started,
        )
        return exit_status, out, err

    def sftp(
        self,
        remote_dir: str,
        local_path: str,
        remote_name: str,
        mode: int = 0o644,
    ) -> None:
        """Upload a local file to remote_dir/remote_name with given chmod mode."""
        sftp = self._client.open_sftp()
        try:
            sftp.chdir(remote_dir)
            sftp.put(local_path, remote_name)
            sftp.chmod(remote_name, mode)
        finally:
            sftp.close()


class SshClient:
    """Paramiko-based SSH/SFTP client (replaces JSch SshClient.java)."""

    def __init__(self, user: str, private_key_path: str, port: int = 2222) -> None:
        self.user = user
        self.private_key_path = private_key_path
        self.port = port

    def _connect(self, host: str) -> paramiko.SSHClient:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            client.connect(
                hostname=host,
                port=self.port,
                username=self.user,
                pkey=_private_key(self.private_key_path),
                look_for_keys=False,
                allow_agent=False,
                timeout=CONNECT_TIMEOUT,
                banner_timeout=CONNECT_TIMEOUT,
                auth_timeout=CONNECT_TIMEOUT,
            )
        except Exception as exc:
            # The callers report a failed command: this line tells it never
            # ran (host down, refused key, wrong port)
            logger.error(
                "SSH connection to %s@%s:%d failed: %s (%s)",
                self.user,
                host,
                self.port,
                exc,
                type(exc).__name__,
            )
            client.close()
            raise
        return client

    @contextmanager
    def session(self, host: str) -> Iterator[SshSession]:
        """Open one connection for several commands or uploads."""
        client = self._connect(host)
        try:
            yield SshSession(client, host)
        finally:
            client.close()

    def exec_ssh(self, host: str, cmd: str) -> str:
        """Execute a single command via SSH."""
        with self.session(host) as session:
            return session.exec(cmd)

    def exec_ssh_status(self, host: str, cmd: str) -> tuple[int, str]:
        """Execute a single command via SSH, return its exit status too."""
        with self.session(host) as session:
            return session.run(cmd)

    def exec_ssh_output(self, host: str, cmd: str) -> tuple[int, str, str]:
        """Execute a single command via SSH, return its exit status, stdout
        and stderr."""
        with self.session(host) as session:
            return session.run_output(cmd)

    def exec_sftp(
        self,
        host: str,
        remote_dir: str,
        local_path: str,
        remote_name: str,
        mode: int = 0o644,
    ) -> None:
        """Upload a single file to remote_dir/remote_name."""
        with self.session(host) as session:
            session.sftp(remote_dir, local_path, remote_name, mode)

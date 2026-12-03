# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import os
import tempfile

from app.clients.ssh_client import SshClient
from app.core.config import Settings
from app.core.user_dirs import user_exp_path

logger = logging.getLogger(__name__)


class ScriptRunnerDisabledError(RuntimeError):
    """No frontend to run the user scripts on (local testbed)"""


class ScriptRunManager:
    """Manages user experiment scripts on the frontend SSH host."""

    def __init__(self, settings: Settings) -> None:
        self._host_ssh = settings.host_ssh
        self._user_ssh = settings.user_ssh
        # Users' homes as seen from the frontend, where run_script executes
        self._users_home = settings.users_home_path.rstrip("/") + "/"
        self._script_run_path = settings.script_run_path
        self._script_tools_path = settings.script_tools_path
        self._script_user_path = self._script_run_path + "script/"
        self._script_conf_path = self._script_run_path + "etc/"
        self._run_script = settings.script_tools_path + "run_script"
        self._ssh = SshClient("root", settings.ssh_private_key_path, settings.ssh_port)

    @property
    def enabled(self) -> bool:
        """False without frontend (local testbed): no user scripts"""
        return bool(self._host_ssh)

    def _create_dirs(self, session) -> None:
        session.exec(f"mkdir -p {self._script_user_path} {self._script_conf_path}")
        session.exec(f"chown -R senslabeh {self._script_run_path}")

    def _write_conf_file(
        self,
        exp_id: int,
        user_login: str,
        script_name: str,
        script_config_name: str,
    ) -> str:
        lines = [
            f"EXP_ID={exp_id}",
            f"USER={user_login}",
            "GROUP=senslab",
            f"SCRIPT_PATH={self._script_user_path}{exp_id}",
            f"SCRIPT_NAME={script_name}",
            "SCRIPT_LOGFILE="
            + os.path.join(
                user_exp_path(self._users_home, user_login, exp_id), "run_script.log"
            ),
        ]
        if script_config_name:
            lines.append(f"SCRIPT_CONFIG_PATH={self._script_user_path}{exp_id}-config")
            lines.append(f"SCRIPT_CONFIG_NAME={script_config_name}")
        else:
            lines.append("SCRIPT_CONFIG_PATH=")
            lines.append("SCRIPT_CONFIG_NAME=")

        fd, path = tempfile.mkstemp(suffix=f"_{exp_id}_script_conf")
        try:
            with os.fdopen(fd, "w") as f:
                f.write("\n".join(lines) + "\n")
        except Exception:
            os.close(fd)
            raise
        return path

    def setup(
        self,
        exp_id: int,
        user_login: str,
        script_files: dict[str, tuple[str, bytes]],
    ) -> None:
        """Upload and start a user experiment script.

        script_files keys: "script" and optionally "scriptconfig".
        Values: (filename, content).
        """
        if "script" not in script_files:
            return
        if not self.enabled:
            raise ScriptRunnerDisabledError(
                "no frontend: user scripts are not supported"
            )
        with self._ssh.session(self._host_ssh) as session:
            self._create_dirs(session)
            # cleanup if we have already run a script
            self._teardown(session, exp_id)

            script_name, script_data = script_files["script"]
            script_local = self._save_tmp(script_data)
            try:
                script_config_name = ""
                if "scriptconfig" in script_files:
                    cfg_name, cfg_data = script_files["scriptconfig"]
                    script_config_name = cfg_name
                    cfg_local = self._save_tmp(cfg_data)
                    try:
                        session.sftp(
                            self._script_user_path,
                            cfg_local,
                            f"{exp_id}-config",
                            0o400,
                        )
                        cfg_remote = f"{self._script_user_path}{exp_id}-config"
                        session.exec(f"chown {user_login}:senslab {cfg_remote}")
                    finally:
                        os.unlink(cfg_local)

                conf_local = self._write_conf_file(
                    exp_id, user_login, script_name, script_config_name
                )
                try:
                    session.sftp(
                        self._script_conf_path,
                        conf_local,
                        str(exp_id),
                        0o400,
                    )
                    session.exec(
                        f"chown {user_login}:senslab {self._script_conf_path}{exp_id}"
                    )
                finally:
                    os.unlink(conf_local)

                session.sftp(
                    self._script_user_path,
                    script_local,
                    str(exp_id),
                    0o500,
                )
                session.exec(
                    f"chown {user_login}:senslab {self._script_user_path}{exp_id}"
                )
                session.exec(
                    f"{self._run_script} start {exp_id} "
                    f"{self._script_conf_path}{exp_id}"
                )
            finally:
                os.unlink(script_local)

    def _teardown(self, session, exp_id: int) -> None:
        session.exec(f"{self._run_script} stop {exp_id}")
        session.exec(f"/bin/rm -f {self._script_user_path}{exp_id}")
        session.exec(f"/bin/rm -f {self._script_conf_path}{exp_id}")

    def teardown(self, exp_id: int) -> None:
        if not self.enabled:
            return
        with self._ssh.session(self._host_ssh) as session:
            self._teardown(session, exp_id)

    def get_status(self, exp_id: int) -> str:
        if not self.enabled:
            raise ScriptRunnerDisabledError(
                "no frontend: user scripts are not supported"
            )
        return self._ssh.exec_ssh(self._host_ssh, f"{self._run_script} status {exp_id}")

    @staticmethod
    def _save_tmp(data: bytes) -> str:
        fd, path = tempfile.mkstemp()
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
        except Exception:
            os.close(fd)
            raise
        return path

# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import shlex
from dataclasses import dataclass

from app.clients.ssh_client import SshClient

logger = logging.getLogger(__name__)

# Exit status of iotlab-user-image (iot-lab-install tools/user_image)
EXIT_OK = 0
EXIT_TOO_LARGE = 3


@dataclass(frozen=True)
class UserImagePull:
    """Result of a pull: the path of the unpacked image in the nfs container
    (start.py and stop.py), or why there is none."""

    status: int
    path: str | None
    message: str

    @property
    def too_large(self) -> bool:
        return self.status == EXIT_TOO_LARGE


class UserImageClient:
    """Pull of an open Linux image of a user on the site host
    (iotlab-user-image through iotlab-site-command, the forced command of
    the site manager key): ``user-image pull <user> <exp_id> <flavour>
    <reference>``. The site host checks the reference, the size, the
    platform and the base image, and prints the path of the unpacked image."""

    def __init__(self, host: str, user: str, private_key_path: str, port: int) -> None:
        self._host = host
        self._ssh = SshClient(user, private_key_path, port)

    def pull(
        self, user: str, exp_id: int, flavour: str, reference: str
    ) -> UserImagePull:
        cmd = shlex.join(["user-image", "pull", user, str(exp_id), flavour, reference])
        status, out, err = self._ssh.exec_ssh_output(self._host, cmd)
        lines = out.strip().splitlines()
        path = lines[-1].strip() if status == EXIT_OK and lines else None
        if status == EXIT_OK and not path:
            return UserImagePull(1, None, "no image path returned")
        # the last line of stderr says why there is no image
        err_lines = err.strip().splitlines()
        return UserImagePull(status, path, err_lines[-1] if err_lines else "")

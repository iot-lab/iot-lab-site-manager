# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import time

from app.clients.user_image_client import UserImageClient
from app.core.config import Settings
from app.drivers.base import LinuxNodeDriver, ResourceDriver
from app.drivers.poe_linux import NodeEventLog
from app.schemas.experiment import ExperimentSite

logger = logging.getLogger(__name__)

# Log of the user images in the log directory of the experiment of the user
USER_IMAGE_LOG = "user-image.log"


class UserImageManager:
    """Open Linux images of the users (imageassociations of the experiment).

    Before the setup of the Linux distribution, each image is pulled once
    per flavour on the site host. The nodes whose image is unpacked boot it:
    the returned path replaces their distribution path, for the start and
    the stop of the experiment (the stop removes it). The other nodes boot
    their default image: image too large, refused or failed pull, or a node
    that can't boot an image of the user. The user finds why in
    .iot-lab/<exp id>/log/user-image.log."""

    def __init__(self, settings: Settings) -> None:
        self._users_home = settings.users_home_path
        self._users_gid = settings.users_gid
        self._client = (
            UserImageClient(
                settings.host_power,
                settings.power_ssh_user,
                settings.ssh_private_key_path,
                settings.power_ssh_port,
            )
            if settings.host_power
            else None
        )

    def _user_log(self, exp_id: int, owner: str) -> NodeEventLog | None:
        if not self._users_home or not owner:
            return None
        return NodeEventLog(
            self._users_home, owner, exp_id, USER_IMAGE_LOG, self._users_gid
        )

    def setup(
        self, exp_id: int, exp_site: ExperimentSite, resources: list[ResourceDriver]
    ) -> dict[str, str]:
        """Pull the images of the experiment, return the image path of each
        node booting one, by network address."""
        groups: dict[tuple[str, str], list[str]] = {}
        user_log = None
        for r in resources:
            image = exp_site.get_image_name(r.network_address)
            if image is None or not isinstance(r, LinuxNodeDriver):
                continue
            user_log = user_log or self._user_log(exp_id, exp_site.owner)
            if r.user_image_flavour is None:
                logger.warning(
                    "%s can't boot a user image: default image", r.network_address
                )
                _write(
                    user_log,
                    f"{r.network_address}: can't boot {image}, default image",
                )
                continue
            groups.setdefault((r.user_image_flavour, image), []).append(
                r.network_address
            )

        paths: dict[str, str] = {}
        for (flavour, image), nodes in groups.items():
            path = self._pull(exp_id, exp_site.owner, flavour, image, nodes, user_log)
            if path is not None:
                paths.update(dict.fromkeys(nodes, path))
        return paths

    def _pull(
        self,
        exp_id: int,
        owner: str,
        flavour: str,
        image: str,
        nodes: list[str],
        user_log: NodeEventLog | None,
    ) -> str | None:
        if self._client is None:
            logger.error("No site host (HOST_POWER) to pull %s: default image", image)
            _write(user_log, f"{image}: no site host to pull it, default image")
            return None
        started = time.monotonic()
        try:
            result = self._client.pull(owner, exp_id, flavour, image)
        except Exception as exc:
            logger.exception("Pull of %s failed: default image: %r", image, exc)
            _write(user_log, f"{image}: pull failed ({exc!r}), default image")
            return None
        elapsed = time.monotonic() - started
        if result.path is not None:
            logger.info(
                "User image %s (%s) for %d node(s) in %.1fs: %s",
                image,
                flavour,
                len(nodes),
                elapsed,
                result.path,
            )
            _write(
                user_log, f"{image}: pulled in {elapsed:.0f}s for {', '.join(nodes)}"
            )
            return result.path
        reason = "too large" if result.too_large else f"refused (exit {result.status})"
        logger.warning(
            "User image %s (%s) %s in %.1fs, default image for %s: %s",
            image,
            flavour,
            reason,
            elapsed,
            nodes,
            result.message,
        )
        _write(user_log, f"{image}: {reason}, default image: {result.message}")
        return None


def _write(user_log: NodeEventLog | None, message: str) -> None:
    if user_log is not None:
        user_log.write(message)

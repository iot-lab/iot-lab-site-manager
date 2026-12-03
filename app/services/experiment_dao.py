# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import json
import logging
import os

from app.core.config import Settings
from app.core.user_dirs import open_dir, open_user_data_dir, user_exp_path
from app.schemas.experiment import ExperimentSite, SiteAssociations

logger = logging.getLogger(__name__)


class ExperimentDao:
    """Filesystem persistence for experiment site data (mirrors ExperimentDao.java)."""

    def __init__(self, settings: Settings) -> None:
        self._exp_home = settings.experiments_home_path
        self._users_home = settings.users_home_path
        self._firmwares_path = settings.firmwares_path
        self._users_gid = settings.users_gid

    def _exp_dir(self, exp_id: int) -> str:
        path = os.path.join(self._exp_home, str(exp_id))
        os.makedirs(path, exist_ok=True)
        return path

    def _user_exp_path(self, user_login: str, exp_id: int) -> str:
        return user_exp_path(self._users_home, user_login, exp_id)

    # ---- ExperimentSite persistence ----

    def save_experiment_site(self, exp_id: int, exp_site: ExperimentSite) -> None:
        path = os.path.join(self._exp_dir(exp_id), f"{exp_id}.json")
        with open(path, "w") as f:
            f.write(exp_site.model_dump_json())

    def get_experiment_site(self, exp_id: int) -> ExperimentSite:
        path = os.path.join(self._exp_dir(exp_id), f"{exp_id}.json")
        if not os.path.isfile(path):
            raise FileNotFoundError(f"Experiment site {exp_id} not found")
        with open(path) as f:
            return ExperimentSite.model_validate_json(f.read())

    def save_user_images(self, exp_id: int, image_paths: dict[str, str]) -> None:
        """Image path of the nodes booting an image of the user, for the stop"""
        path = os.path.join(self._exp_dir(exp_id), f"{exp_id}.images.json")
        with open(path, "w") as f:
            json.dump(image_paths, f)

    def get_user_images(self, exp_id: int) -> dict[str, str]:
        path = os.path.join(self._exp_dir(exp_id), f"{exp_id}.images.json")
        if not os.path.isfile(path):
            return {}
        with open(path) as f:
            return dict(json.load(f))

    def delete_experiment_site_files(self, exp_id: int) -> None:
        import shutil  # noqa: PLC0415

        path = os.path.join(self._exp_home, str(exp_id))
        if os.path.isdir(path):
            shutil.rmtree(path)

    # ---- User experiment directory ----

    def _set_perms(self, fd: int, label: str) -> None:
        """A directory the user (group senslab) can write into, as the Java
        createDir did: mode 770, users group."""
        try:
            os.fchmod(fd, 0o770)
            os.fchown(fd, -1, self._users_gid)
        except OSError as exc:
            logger.error("Cannot set permissions on %s: %s", label, exc)

    def create_user_exp_dir(self, exp_id: int, user_login: str) -> None:
        """~/.iot-lab/<exp id>, its data directories and the last link.

        Opened one directory at a time without following the links of the
        user (app/core/user_dirs.py); the real directory and its ~/.iot-lab
        link made if the home_users_sync cron hasn't yet. The experiment
        directory too is writable by the users group: run_script writes the
        script log in it as the user."""
        base = self._user_exp_path(user_login, exp_id)
        data_fd = open_user_data_dir(self._users_home, user_login, create=True)
        try:
            self._set_perms(data_fd, os.path.dirname(base))
            exp_fd = open_dir(data_fd, str(exp_id), create=True)
            try:
                self._set_perms(exp_fd, base)
                for sub in ("event", "sniffer", "consumption", "radio", "log"):
                    sub_fd = open_dir(exp_fd, sub, create=True)
                    try:
                        self._set_perms(sub_fd, os.path.join(base, sub))
                    finally:
                        os.close(sub_fd)
            finally:
                os.close(exp_fd)
            try:
                try:
                    os.unlink("last", dir_fd=data_fd)
                except FileNotFoundError:
                    pass
                os.symlink(str(exp_id), "last", dir_fd=data_fd)
            except OSError as exc:  # not needed to run the experiment
                logger.error(
                    "Could not create 'last' symlink for %s exp %d: %s",
                    user_login,
                    exp_id,
                    exc,
                )
        finally:
            os.close(data_fd)

    # ---- Firmware / profile bytes from multipart ----

    def get_firmware(self, firmwares_path: str, firmware_name: str) -> bytes:
        path = os.path.join(self._firmwares_path, firmware_name)
        with open(path, "rb") as f:
            return f.read()

    # ---- Script files ----

    def save_script_file(self, exp_id: int, filename: str, data: bytes) -> str:
        path = os.path.join(self._exp_dir(exp_id), filename)
        with open(path, "wb") as f:
            f.write(data)
        return path

    # ---- SiteAssociations from JSON bytes ----

    @staticmethod
    def parse_site_associations(data: bytes) -> SiteAssociations | None:
        try:
            return SiteAssociations.model_validate_json(data)
        except Exception:
            return None

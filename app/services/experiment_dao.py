import json
import logging
import os

from app.core.config import Settings
from app.core.user_dirs import USER_DATA_DIR, USER_DATA_REAL_DIR, user_exp_path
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

    def _create_dir(self, dirpath: str) -> None:
        """Create a directory the user (group senslab) can write into, as the
        Java createDir did: mode 770, users group."""
        os.makedirs(dirpath, exist_ok=True)
        try:
            os.chmod(dirpath, 0o770)
            os.chown(dirpath, -1, self._users_gid)
        except OSError as exc:
            logger.error("Cannot set permissions on %s: %s", dirpath, exc)

    def create_user_exp_dir(self, exp_id: int, user_login: str) -> None:
        home = os.path.join(self._users_home, user_login)
        data_dir = os.path.join(home, USER_DATA_DIR)
        base = self._user_exp_path(user_login, exp_id)
        # The real directory and its ~/.iot-lab link, as home_users_sync does
        # (a new user the cron hasn't set up yet): the experiment directory
        # is then written through the link. The experiment directory too:
        # run_script writes the script log in it as the user.
        self._create_dir(os.path.join(home, USER_DATA_REAL_DIR))
        if not os.path.lexists(data_dir):
            os.symlink(USER_DATA_REAL_DIR, data_dir)
        elif not os.path.islink(data_dir):
            logger.warning("%s is not a link to %s", data_dir, USER_DATA_REAL_DIR)
        self._create_dir(base)
        for sub in ("event", "sniffer", "consumption", "radio", "log"):
            self._create_dir(os.path.join(base, sub))
        last_link = os.path.join(data_dir, "last")
        try:
            if os.path.lexists(last_link):
                os.unlink(last_link)
            os.symlink(str(exp_id), last_link)
        except Exception as exc:  # noqa: BLE001 - not needed to run the experiment
            logger.error(
                "Could not create 'last' symlink for %s exp %d: %s",
                user_login,
                exp_id,
                exc,
            )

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

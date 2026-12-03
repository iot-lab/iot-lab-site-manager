# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from app.core.config import Settings
from app.core.log_context import log_context, short_name, submit
from app.drivers.base import PoweredDriver, ResourceDriver
from app.managers.experiment_manager import ExperimentManager
from app.managers.firewall_manager import FirewallManager
from app.managers.linux_distribution_manager import LinuxDistributionManager
from app.managers.script_run_manager import ScriptRunManager
from app.managers.user_image_manager import UserImageManager
from app.schemas.experiment import ExperimentSite, SiteAssociations
from app.schemas.result import CommandResult, CommandsResult
from app.services.driver_registry import DriverRegistry
from app.services.experiment_dao import ExperimentDao

logger = logging.getLogger(__name__)

# Timeout of the OAR server prologue and epilogue, which call the start and
# the stop of the experiments (through the testbed manager): a start or a
# stop taking longer gets the job in error or its nodes suspected
_OAR_SCRIPT_TIMEOUT = 480
_OAR_SCRIPT_WARNING = 0.8 * _OAR_SCRIPT_TIMEOUT


@contextmanager
def _phase(name: str) -> Iterator[None]:
    """Log the duration of a phase of a start or a stop, and its failure"""
    started = time.monotonic()
    try:
        yield
    except Exception:
        logger.error("%s failed after %.1fs", name, time.monotonic() - started)
        raise
    logger.info("%s done in %.1fs", name, time.monotonic() - started)


def _log_total(action: str, started: float, result: CommandsResult) -> None:
    """Final line of a start or a stop: duration and failed nodes, a warning
    when close to the OAR prologue and epilogue timeout"""
    elapsed = time.monotonic() - started
    level = logging.WARNING if elapsed > _OAR_SCRIPT_WARNING else logging.INFO
    logger.log(
        level,
        "%s done in %.1fs%s: %s",
        action,
        elapsed,
        f" (OAR timeout {_OAR_SCRIPT_TIMEOUT}s)" if level == logging.WARNING else "",
        result.summary(),
    )


class ExperimentService:
    def __init__(
        self,
        settings: Settings,
        experiment_manager: ExperimentManager,
        firewall_manager: FirewallManager,
        linux_distribution_manager: LinuxDistributionManager,
        script_run_manager: ScriptRunManager,
        driver_registry: DriverRegistry,
        experiment_dao: ExperimentDao,
        user_image_manager: UserImageManager | None = None,
    ) -> None:
        self._settings = settings
        self._user_image_manager = user_image_manager or UserImageManager(settings)
        self._experiment_manager = experiment_manager
        self._firewall_manager = firewall_manager
        self._linux_distribution_manager = linux_distribution_manager
        self._script_run_manager = script_run_manager
        self._registry = driver_registry
        self._dao = experiment_dao
        self._frontend = settings.frontend_ssh_name
        # Serialize the Linux distribution scripts of the NFS host across
        # concurrent start/stop requests (synchronized(this) in Java, with
        # the firewall: FirewallManager serializes its scripts itself)
        self._distribution_lock = threading.Lock()

    def shutdown(self) -> None:
        """Mirror ExperimentServiceImpl @Invalidate: stop the pool and
        restore the iptables service state."""
        self._experiment_manager.shutdown()
        self._firewall_manager.shutdown()

    def start_experiment(
        self,
        exp_id: int,
        exp_site_data: bytes,
        firmware_files: dict[str, bytes],
    ) -> CommandsResult:
        """Start an experiment given its JSON description and firmware bytes."""
        with log_context(exp=exp_id):
            return self._start_experiment(exp_id, exp_site_data, firmware_files)

    def _start_experiment(
        self,
        exp_id: int,
        exp_site_data: bytes,
        firmware_files: dict[str, bytes],
    ) -> CommandsResult:
        started = time.monotonic()
        try:
            exp_site = ExperimentSite.model_validate_json(exp_site_data)
            with log_context(user=exp_site.owner):
                return self._start_phases(exp_id, exp_site, firmware_files, started)
        except Exception:
            logger.exception("start_experiment failed for exp %d", exp_id)
            try:
                exp_site = self._dao.get_experiment_site(exp_id)
                return CommandsResult.failed(set(exp_site.nodes))
            except Exception:
                return CommandsResult([CommandResult("unknown", 1)])

    def _start_phases(
        self,
        exp_id: int,
        exp_site: ExperimentSite,
        firmware_files: dict[str, bytes],
        started: float,
    ) -> CommandsResult:
        with _phase("experiment directories"):
            self._dao.save_experiment_site(exp_id, exp_site)
            self._dao.create_user_exp_dir(exp_id, exp_site.owner)

        resources = self._registry.get_drivers_for(exp_site.nodes)
        logger.info(
            "Start experiment %d (%s): %d node(s), %d with a driver, "
            "%d file(s), %d profile(s)",
            exp_id,
            exp_site.owner,
            len(exp_site.nodes),
            len(resources),
            len(firmware_files),
            len(exp_site.profiles or {}),
        )

        # Build exp_files table: (type, name) → bytes
        exp_files: dict[tuple[str, str], bytes] = {}
        if exp_site.profiles:
            for profile in exp_site.profiles.values():
                exp_files[("profile", profile.profilename)] = (
                    profile.model_dump_json().encode()
                )
        if exp_site.firmwareassociations:
            for fa in exp_site.firmwareassociations:
                if fa.firmwarename in firmware_files:
                    exp_files[("firmware", fa.firmwarename)] = firmware_files[
                        fa.firmwarename
                    ]

        # Before the lock: a pull can take minutes
        image_paths: dict[str, str] = {}
        if exp_site.imageassociations:
            with _phase("user images"):
                image_paths = self._user_image_manager.setup(
                    exp_id, exp_site, resources
                )
                self._dao.save_user_images(exp_id, image_paths)

        with _phase("Linux distribution setup"), self._distribution_lock:
            self._linux_distribution_manager.setup(
                exp_id, exp_site.owner, resources, image_paths
            )
        with _phase("firewall setup"):
            self._firewall_manager.setup(exp_id, exp_site.owner, resources)

        with _phase("nodes start"):
            cmd_result = self._experiment_manager.start_experiment(
                resources, exp_id, exp_site, exp_files
            )

        # Script runner setup
        script_files = self._extract_script_files(
            exp_site.siteassociations, firmware_files
        )
        if script_files and not self._script_run_manager.enabled:
            logger.warning("No frontend: script of experiment %d not run", exp_id)
        elif script_files:
            with _phase("script setup"):
                self._script_run_manager.setup(exp_id, exp_site.owner, script_files)

        _log_total(f"Start experiment {exp_id}", started, cmd_result)
        return cmd_result

    def stop_experiment(self, exp_id: int) -> CommandsResult:
        """Stop an experiment on this site.

        Like the Java service, an error once the experiment description is
        known is reported as a failed result for every node so the testbed
        manager epilogue keeps going; only an unknown experiment raises.
        """
        with log_context(exp=exp_id):
            return self._stop_experiment(exp_id)

    def _stop_experiment(self, exp_id: int) -> CommandsResult:
        started = time.monotonic()
        exp_site: ExperimentSite | None = None
        try:
            exp_site = self._dao.get_experiment_site(exp_id)
            with log_context(user=exp_site.owner):
                return self._stop_phases(exp_id, exp_site, started)
        except Exception:
            logger.exception("stop_experiment failed for exp %d", exp_id)
            if exp_site is None:
                raise
            return CommandsResult.failed(set(exp_site.nodes))
        finally:
            try:
                self._dao.delete_experiment_site_files(exp_id)
            except Exception:
                logger.exception(
                    "Could not delete experiment site files for %d", exp_id
                )

    def _stop_phases(
        self, exp_id: int, exp_site: ExperimentSite, started: float
    ) -> CommandsResult:
        resources = self._registry.get_drivers_for(exp_site.nodes)
        logger.info(
            "Stop experiment %d (%s): %d node(s), %d with a driver",
            exp_id,
            exp_site.owner,
            len(exp_site.nodes),
            len(resources),
        )

        with _phase("script teardown"):
            self._script_run_manager.teardown(exp_id)
        with _phase("nodes stop"):
            cmd_result = self._experiment_manager.stop_experiment(
                resources, exp_id, exp_site
            )

        with _phase("firewall teardown"):
            self._firewall_manager.teardown(exp_id, exp_site.owner, resources)
        # Kept from Java (before the distribution teardown, reason unknown);
        # outside the locks it delays this experiment only, not the other
        # stops. Without Linux nodes the teardown does nothing: no wait, 5 s
        # of the 13 s of the stop of a small experiment (benchmarks of
        # 2026-10-27)
        if self._linux_distribution_manager.concerns(resources):
            time.sleep(5)
        with _phase("Linux distribution teardown"), self._distribution_lock:
            # the stop removes the images of the user
            self._linux_distribution_manager.teardown(
                exp_id, exp_site.owner, resources, self._dao.get_user_images(exp_id)
            )

        with _phase("idle boot of the nodes without gateway"):
            result = self._boot_idle_after_teardown(
                resources, cmd_result, exp_id, exp_site.owner
            )
        _log_total(f"Stop experiment {exp_id}", started, result)
        return result

    @staticmethod
    def _boot_idle_after_teardown(
        resources: list[ResourceDriver],
        cmd_result: CommandsResult,
        exp_id: int,
        owner: str,
    ) -> CommandsResult:
        """Boot the nodes powered by a PoE port (gw_type none) on their idle
        root filesystem, set up by the Linux distribution teardown.

        Waits for them to answer: the job is still finishing, so the OAR
        ping checker never sees them rebooting. A node that fails is
        reported failed."""
        powered = [r for r in resources if isinstance(r, PoweredDriver)]
        if not powered:
            return cmd_result
        with ThreadPoolExecutor(max_workers=len(powered)) as pool:
            futures = [
                submit(
                    pool,
                    r.boot_idle,
                    exp_id,
                    owner,
                    node=short_name(r.network_address),
                )
                for r in powered
            ]
            cycles = [f.result() for f in futures]
        failed = {c.network_address for c in cycles if c.ret != 0}
        if not failed:
            return cmd_result
        return CommandsResult(
            [r for r in cmd_result.results if r.network_address not in failed]
            + [c for c in cycles if c.ret != 0]
        )

    def run_experiment_script(
        self,
        exp_id: int,
        user_login: str,
        site_associations_data: bytes,
        script_files_data: dict[str, bytes],
    ) -> CommandsResult:
        try:
            site_associations = SiteAssociations.model_validate_json(
                site_associations_data
            )
            script_files = self._extract_script_files(
                site_associations, script_files_data
            )
            self._script_run_manager.setup(exp_id, user_login, script_files)
            return CommandsResult([CommandResult(self._frontend, 0)])
        except Exception:
            logger.exception("run_experiment_script failed for exp %d", exp_id)
            return CommandsResult([CommandResult(self._frontend, 1)])

    def kill_experiment_script(self, exp_id: int) -> CommandsResult:
        try:
            self._script_run_manager.teardown(exp_id)
            return CommandsResult([CommandResult(self._frontend, 0)])
        except Exception:
            logger.exception("kill_experiment_script failed for exp %d", exp_id)
            return CommandsResult([CommandResult(self._frontend, 1)])

    def get_status_experiment_script(self, exp_id: int) -> CommandsResult:
        try:
            status = self._script_run_manager.get_status(exp_id)
            return CommandsResult([CommandResult(self._frontend, 0, status)])
        except Exception:
            logger.exception("get_status_experiment_script failed for exp %d", exp_id)
            return CommandsResult([CommandResult(self._frontend, 1)])

    @staticmethod
    def _extract_script_files(
        site_associations: SiteAssociations | None,
        all_files: dict[str, bytes],
    ) -> dict[str, tuple[str, bytes]]:
        """Map "script"/"scriptconfig" keys to (filename, data) from the upload."""
        result: dict[str, tuple[str, bytes]] = {}
        if not site_associations:
            return result
        if site_associations.script:
            for sa in site_associations.script:
                name = sa.scriptname
                # Uploaded field name may be prefixed with "--" separator
                for key, data in all_files.items():
                    plain = key.split("--")[-1]
                    if plain == name:
                        result["script"] = (name, data)
                        break
        if site_associations.scriptconfig:
            for sca in site_associations.scriptconfig:
                name = sca.scriptconfigname
                for key, data in all_files.items():
                    plain = key.split("--")[-1]
                    if plain == name:
                        result["scriptconfig"] = (name, data)
                        break
        return result

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from app.core.config import Settings
from app.drivers.base import PoweredDriver, ResourceDriver
from app.managers.experiment_manager import ExperimentManager
from app.managers.firewall_manager import FirewallManager
from app.managers.linux_distribution_manager import LinuxDistributionManager
from app.managers.script_run_manager import ScriptRunManager
from app.schemas.experiment import ExperimentSite, SiteAssociations
from app.schemas.result import CommandResult, CommandsResult
from app.services.driver_registry import DriverRegistry
from app.services.experiment_dao import ExperimentDao

logger = logging.getLogger(__name__)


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
    ) -> None:
        self._settings = settings
        self._experiment_manager = experiment_manager
        self._firewall_manager = firewall_manager
        self._linux_distribution_manager = linux_distribution_manager
        self._script_run_manager = script_run_manager
        self._registry = driver_registry
        self._dao = experiment_dao
        self._frontend = settings.frontend_ssh_name
        # Serializes iptables and Linux distribution accesses across
        # concurrent start/stop requests (synchronized(this) in Java)
        self._shared_files_lock = threading.Lock()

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
        try:
            exp_site = ExperimentSite.model_validate_json(exp_site_data)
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

            with self._shared_files_lock:
                self._linux_distribution_manager.setup(
                    exp_id, exp_site.owner, resources
                )
                self._firewall_manager.setup(exp_id, exp_site.owner, resources)

            cmd_result = self._experiment_manager.start_experiment(
                resources, exp_id, exp_site, exp_files
            )

            # Script runner setup
            script_files = self._extract_script_files(
                exp_site.siteassociations, firmware_files
            )
            if script_files:
                self._script_run_manager.setup(exp_id, exp_site.owner, script_files)

            return cmd_result
        except Exception:
            logger.exception("start_experiment failed for exp %d", exp_id)
            try:
                exp_site = self._dao.get_experiment_site(exp_id)
                return CommandsResult.failed(set(exp_site.nodes))
            except Exception:
                return CommandsResult([CommandResult("unknown", 1)])

    def stop_experiment(self, exp_id: int) -> CommandsResult:
        """Stop an experiment on this site.

        Like the Java service, an error once the experiment description is
        known is reported as a failed result for every node so the testbed
        manager epilogue keeps going; only an unknown experiment raises.
        """
        exp_site: ExperimentSite | None = None
        try:
            exp_site = self._dao.get_experiment_site(exp_id)
            resources = self._registry.get_drivers_for(exp_site.nodes)

            self._script_run_manager.teardown(exp_id)
            cmd_result = self._experiment_manager.stop_experiment(
                resources, exp_id, exp_site
            )

            with self._shared_files_lock:
                self._firewall_manager.teardown(exp_id, exp_site.owner, resources)
                time.sleep(5)
                self._linux_distribution_manager.teardown(
                    exp_id, exp_site.owner, resources
                )

            return self._boot_idle_after_teardown(
                resources, cmd_result, exp_id, exp_site.owner
            )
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
            cycles = list(pool.map(lambda r: r.boot_idle(exp_id, owner), powered))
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

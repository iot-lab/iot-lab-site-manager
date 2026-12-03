# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

from functools import lru_cache

from app.core.config import get_settings
from app.managers.experiment_manager import ExperimentManager
from app.managers.firewall_manager import FirewallManager
from app.managers.linux_distribution_manager import LinuxDistributionManager
from app.managers.nodes_manager import NodesManager
from app.managers.script_run_manager import ScriptRunManager
from app.managers.user_image_manager import UserImageManager
from app.services.driver_registry import DriverRegistry
from app.services.experiment_dao import ExperimentDao
from app.services.experiment_service import ExperimentService
from app.services.nodes_service import NodesService


@lru_cache
def get_driver_registry() -> DriverRegistry:
    registry = DriverRegistry(get_settings())
    registry.load()
    return registry


@lru_cache
def get_experiment_service() -> ExperimentService:
    settings = get_settings()
    return ExperimentService(
        settings=settings,
        experiment_manager=ExperimentManager(),
        firewall_manager=FirewallManager(settings),
        linux_distribution_manager=LinuxDistributionManager(settings),
        script_run_manager=ScriptRunManager(settings),
        driver_registry=get_driver_registry(),
        experiment_dao=ExperimentDao(settings),
        user_image_manager=UserImageManager(settings),
    )


@lru_cache
def get_nodes_service() -> NodesService:
    return NodesService(NodesManager(), get_driver_registry())

# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging

from app.managers.nodes_manager import NodesManager
from app.schemas.profile import Profile
from app.schemas.result import CommandsResult
from app.services.driver_registry import DriverRegistry

logger = logging.getLogger(__name__)


class NodesService:
    def __init__(
        self, nodes_manager: NodesManager, driver_registry: DriverRegistry
    ) -> None:
        self._manager = nodes_manager
        self._registry = driver_registry

    def shutdown(self) -> None:
        self._manager.shutdown()

    @staticmethod
    def _merge(result: CommandsResult, network_addresses: list[str]) -> CommandsResult:
        """Report the nodes this site has no driver for as failed.

        The registry only knows the production resources of this site, so a
        node missing from it would otherwise silently vanish from the answer
        sent back to the testbed manager.
        """
        return CommandsResult.merge(result.results, set(network_addresses))

    @staticmethod
    def _with_powered(
        result: CommandsResult, powered: CommandsResult
    ) -> CommandsResult:
        """Results of the gateways and of the nodes powered by a PoE port"""
        return CommandsResult(result.results + powered.results)

    # start, stop and reset of the open nodes: through the gateway (REST
    # API) for the nodes behind one, through the power command of the site
    # host (PoE port of the switch) for the nodes without gateway (gw_type
    # none)
    def start_open_nodes(self, network_addresses: list[str]) -> CommandsResult:
        return self._merge(
            self._with_powered(
                self._manager.start_open_nodes(
                    self._registry.get_wsn_drivers_for(network_addresses)
                ),
                self._manager.power_on_nodes(
                    self._registry.get_powered_drivers_for(network_addresses)
                ),
            ),
            network_addresses,
        )

    def stop_open_nodes(self, network_addresses: list[str]) -> CommandsResult:
        return self._merge(
            self._with_powered(
                self._manager.stop_open_nodes(
                    self._registry.get_wsn_drivers_for(network_addresses)
                ),
                self._manager.power_off_nodes(
                    self._registry.get_powered_drivers_for(network_addresses)
                ),
            ),
            network_addresses,
        )

    def reset_open_nodes(self, network_addresses: list[str]) -> CommandsResult:
        return self._merge(
            self._with_powered(
                self._manager.reset_open_nodes(
                    self._registry.get_wsn_drivers_for(network_addresses)
                ),
                self._manager.power_cycle_nodes(
                    self._registry.get_powered_drivers_for(network_addresses)
                ),
            ),
            network_addresses,
        )

    def debug_start_open_nodes(self, network_addresses: list[str]) -> CommandsResult:
        return self._merge(
            self._manager.debug_start_open_nodes(
                self._registry.get_wsn_drivers_for(network_addresses)
            ),
            network_addresses,
        )

    def debug_stop_open_nodes(self, network_addresses: list[str]) -> CommandsResult:
        return self._merge(
            self._manager.debug_stop_open_nodes(
                self._registry.get_wsn_drivers_for(network_addresses)
            ),
            network_addresses,
        )

    def flash_idle_open_nodes(self, network_addresses: list[str]) -> CommandsResult:
        return self._merge(
            self._manager.flash_idle_open_nodes(
                self._registry.get_wsn_drivers_for(network_addresses)
            ),
            network_addresses,
        )

    def update_open_nodes(
        self,
        network_addresses: list[str],
        firmware: bytes,
        firmware_name: str,
        binary: bool = False,
        offset: int = 0,
    ) -> CommandsResult:
        return self._merge(
            self._manager.update_open_nodes(
                self._registry.get_wsn_drivers_for(network_addresses),
                firmware,
                firmware_name,
                binary,
                offset,
            ),
            network_addresses,
        )

    def reset_profile_control_nodes(
        self, network_addresses: list[str]
    ) -> CommandsResult:
        return self._merge(
            self._manager.reset_profile_control_nodes(
                self._registry.get_wsn_drivers_for(network_addresses)
            ),
            network_addresses,
        )

    def update_profile_control_nodes(
        self, network_addresses: list[str], profile: Profile
    ) -> CommandsResult:
        return self._merge(
            self._manager.update_profile_control_nodes(
                self._registry.get_wsn_drivers_for(network_addresses), profile
            ),
            network_addresses,
        )

    def reset_control_nodes(self, network_addresses: list[str]) -> CommandsResult:
        return self._merge(
            self._manager.reset_control_nodes(
                self._registry.get_wsn_drivers_for(network_addresses)
            ),
            network_addresses,
        )

    def update_control_nodes(
        self,
        network_addresses: list[str],
        firmware: bytes,
        firmware_name: str,
    ) -> CommandsResult:
        return self._merge(
            self._manager.update_control_nodes(
                self._registry.get_wsn_drivers_for(network_addresses),
                firmware,
                firmware_name,
            ),
            network_addresses,
        )

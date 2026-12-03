# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import socket

from app.clients.rest_client import RestClient, log_gateway_error
from app.drivers.base import (
    WALLTIME_ADDITIONAL_DELAY,
    WsnDriver,
    is_host_unreachable,
)
from app.schemas.experiment import ExperimentSite
from app.schemas.profile import Profile
from app.schemas.result import CommandResult

logger = logging.getLogger(__name__)

_REST_PORT = 8080


class CustomDriver(WsnDriver):
    """Driver for custom/unknown hardware nodes."""

    def __init__(
        self,
        network_address: str,
        radio_type: str = "",
        mobile: bool = False,
        camera: bool = False,
    ) -> None:
        self._network_address = network_address
        self._radio_type = radio_type
        self._mobile = mobile
        self._camera = camera
        self._gateway_ip = self._resolve(network_address)
        self._rest = RestClient(f"http://{self._gateway_ip}:{_REST_PORT}/")

    @staticmethod
    def _resolve(hostname: str) -> str:
        try:
            return socket.gethostbyname(hostname)
        except socket.gaierror:
            logger.error("DNS resolution error: %s", hostname)
            return hostname

    @property
    def network_address(self) -> str:
        return self._network_address

    @property
    def gateway_ip(self) -> str:
        return self._gateway_ip

    @property
    def is_mobile(self) -> bool:
        return self._mobile

    def get_firewall_ports(self) -> list[tuple[str, int]]:
        ip = self._gateway_ip
        ports = [
            (ip, 20000),  # serial port
            (ip, 30000),  # sniffer port
            (ip, 3333),  # gdb
            (ip, 4444),  # gdb
            (ip, 6666),  # gdb
        ]
        if self._camera:
            ports.append((ip, 40000))
        if self._network_address.startswith("rtl-sdr"):
            ports.append((ip, 50000))
        if self._network_address.startswith("lora-gw"):
            ports.append((ip, 1883))  # MQTT
        return ports

    def _put(self, path: str) -> CommandResult:
        try:
            ret = self._rest.put(path)
            return CommandResult(self._network_address, ret.get("ret", 1))
        except Exception as exc:
            log_gateway_error(logger, f"PUT {path}", self._network_address, exc)
            return CommandResult(self._network_address, 1)

    def start_experiment(
        self,
        exp_id: int,
        exp_site: ExperimentSite,
        exp_files: dict[tuple[str, str], bytes],
    ) -> CommandResult:
        try:
            timeout = exp_site.duration * 60 + WALLTIME_ADDITIONAL_DELAY
            params = {"timeout": str(timeout)}
            files: dict[str, tuple[str, bytes]] = {}
            firmware_name = exp_site.get_firmware_name(self._network_address)
            if firmware_name:
                data = exp_files.get(("firmware", firmware_name))
                if data:
                    files["firmware"] = (firmware_name, data)
            profile = exp_site.get_profile(self._network_address)
            if profile:
                data = exp_files.get(("profile", profile.profilename))
                if data:
                    files["profile"] = (profile.profilename, data)
            # experiment token only for the nodes streaming their measures
            token = exp_site.get_streaming_token(self._network_address)
            data = {"token": token} if token else None
            path = f"exp/start/{exp_id}/{exp_site.owner}"
            ret = self._rest.post_multipart(path, files, params, data)
            return CommandResult(self._network_address, ret.get("ret", 1))
        except Exception as exc:
            log_gateway_error(logger, "start_experiment", self._network_address, exc)
            return CommandResult(self._network_address, 1)

    def stop_experiment(self, exp_id: int, exp_site: ExperimentSite) -> CommandResult:
        try:
            ret = self._rest.delete("exp/stop")
            return CommandResult(self._network_address, ret.get("ret", 1))
        except Exception as exc:
            log_gateway_error(logger, "stop_experiment", self._network_address, exc)
            return CommandResult(self._network_address, 1)

    def start_open_node(self) -> CommandResult:
        return self._put("open/start")

    def stop_open_node(self) -> CommandResult:
        return self._put("open/stop")

    def reset_open_node(self) -> CommandResult:
        return self._put("open/reset")

    def debug_start_open_node(self) -> CommandResult:
        return self._put("open/debug/start")

    def debug_stop_open_node(self) -> CommandResult:
        return self._put("open/debug/stop")

    def update_open_node(
        self, firmware: bytes, firmware_name: str, binary: bool = False, offset: int = 0
    ) -> CommandResult:
        try:
            params: dict[str, str] = {}
            if binary:
                params["binary"] = "true"
                params["offset"] = str(offset)
            ret = self._rest.post_multipart(
                "open/flash", {"firmware": (firmware_name, firmware)}, params
            )
            return CommandResult(self._network_address, ret.get("ret", 1))
        except Exception as exc:
            log_gateway_error(logger, "update_open_node", self._network_address, exc)
            return CommandResult(self._network_address, 1)

    def flash_idle_open_node(self) -> CommandResult:
        return self._put("open/flash/idle")

    def reset_profile_control_node(self) -> CommandResult:
        try:
            ret = self._rest.post_json("exp/update", "")
            return CommandResult(self._network_address, ret.get("ret", 1))
        except Exception as exc:
            log_gateway_error(
                logger, "reset_profile_control_node", self._network_address, exc
            )
            return CommandResult(self._network_address, 1)

    def update_profile_control_node(self, profile: Profile) -> CommandResult:
        try:
            ret = self._rest.post_json("exp/update", profile.model_dump_json())
            return CommandResult(self._network_address, ret.get("ret", 1))
        except Exception as exc:
            log_gateway_error(
                logger, "update_profile_control_node", self._network_address, exc
            )
            return CommandResult(self._network_address, 1)

    def reset_control_node(self) -> CommandResult:
        return self._put("control/reset")

    def update_control_node(self, firmware: bytes, firmware_name: str) -> CommandResult:
        logger.debug("update_control_node not implemented for Custom")
        return CommandResult(self._network_address, 0)

    def get_status_gateway_node(self) -> CommandResult:
        try:
            ret = self._rest.get("status")
            return CommandResult(self._network_address, ret.get("ret", 1))
        except Exception as exc:
            if is_host_unreachable(exc):
                # The OAR ping checker detects unreachable hosts itself
                logger.warning("Host unreachable: %s", self._network_address)
                return CommandResult(self._network_address, 0)
            log_gateway_error(
                logger, "get_status_gateway_node", self._network_address, exc
            )
            return CommandResult(self._network_address, 1)

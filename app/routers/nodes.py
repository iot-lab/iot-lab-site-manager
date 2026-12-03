# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import json
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings, get_settings
from app.core.deps import get_driver_registry, get_nodes_service
from app.routers.multipart import split_json_part
from app.schemas.profile import Profile
from app.services.driver_registry import DriverRegistry
from app.services.nodes_service import NodesService

router = APIRouter(prefix="/nodes", tags=["nodes"])
logger = logging.getLogger(__name__)

# Open/control node commands accepted by the legacy Java API. The command is
# the name of the first query string parameter (e.g. POST /nodes?start).
_NODE_COMMANDS = {
    "start": "start_open_nodes",
    "stop": "stop_open_nodes",
    "reset": "reset_open_nodes",
    "debug-start": "debug_start_open_nodes",
    "debug-stop": "debug_stop_open_nodes",
    "update-idle": "flash_idle_open_nodes",
    "cn-reset": "reset_control_nodes",
    "profile-reset": "reset_profile_control_nodes",
}


def _cmd_response(cmd_result) -> dict:
    return cmd_result.to_dict()


async def _parse_nodes_and_firmware(
    request: Request,
) -> tuple[list[str], bytes, str]:
    """Parse a legacy multipart upload: JSON node list + firmware binary."""
    nodes_data, files = await split_json_part(request)
    node_addresses: list[str] = json.loads(nodes_data) if nodes_data else []
    firmware_data: bytes = b""
    firmware_name: str = "firmware"
    for fname, data in files.items():
        firmware_data = data
        firmware_name = fname or "firmware"
    return node_addresses, firmware_data, firmware_name


async def _update_open_nodes(request: Request, service: NodesService) -> dict:
    """POST /nodes?update : flash a firmware on open nodes."""
    node_addresses, firmware_data, firmware_name = await _parse_nodes_and_firmware(
        request
    )
    if not node_addresses:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="Missing node list JSON"
        )
    if not firmware_data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Missing firmware file")

    # Same parsing rules as the Java resource: Boolean.parseBoolean and a
    # zero fallback when the offset is absent or not a number
    binary = request.query_params.get("binary", "").lower() == "true"
    try:
        offset = int(request.query_params.get("offset", ""))
    except ValueError:
        offset = 0

    if binary:
        logger.info("Sending binary firmware format")
    else:
        logger.info("Sending non binary firmware format")
    result = await run_in_threadpool(
        service.update_open_nodes,
        node_addresses,
        firmware_data,
        firmware_name,
        binary,
        offset,
    )
    logger.info("Nodes update results: %s", result.summary())
    logger.debug("Nodes update results (all): %s", result.to_dict())
    return _cmd_response(result)


async def _update_control_nodes(request: Request, service: NodesService) -> dict:
    """POST /nodes?cn-update : flash a firmware on control nodes."""
    node_addresses, firmware_data, firmware_name = await _parse_nodes_and_firmware(
        request
    )
    if not node_addresses:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="Missing node list JSON"
        )

    result = await run_in_threadpool(
        service.update_control_nodes, node_addresses, firmware_data, firmware_name
    )
    logger.info("Admin nodes update results: %s", result.summary())
    logger.debug("Admin nodes update results (all): %s", result.to_dict())
    return _cmd_response(result)


async def _update_profile(request: Request, service: NodesService) -> dict:
    """POST /nodes?profile : body is {"update": {profile}, "nodes": [...]}."""
    try:
        body = await request.json()
        nodes = list(body["nodes"])
        profile = Profile.model_validate(body["update"])
    except Exception as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        ) from exc
    result = await run_in_threadpool(
        service.update_profile_control_nodes, nodes, profile
    )
    logger.info("Nodes profile update results: %s", result.summary())
    logger.debug("Nodes profile update results (all): %s", result.to_dict())
    return _cmd_response(result)


async def _send_node_command(request: Request, service: NodesService) -> dict:
    """POST /nodes?<cmd> : body is a JSON array of node addresses."""
    query_items = request.query_params.multi_items()
    if not query_items:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Unknown nodes command"
        )
    # Legacy contract: the command is the first query parameter name.
    # ?cmd=<command> is also accepted for convenience.
    name, value = query_items[0]
    cmd = value if name == "cmd" else name

    try:
        nodes = list(await request.json())
    except Exception as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        ) from exc

    method_name = _NODE_COMMANDS.get(cmd)
    if method_name is None:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Unknown nodes command"
        )
    logger.info("Nodes %s: %d node(s)", cmd, len(nodes))
    result = await run_in_threadpool(getattr(service, method_name), nodes)
    logger.info("Nodes %s results: %s", cmd, result.summary())
    logger.debug("Nodes %s results (all): %s", cmd, result.to_dict())
    return _cmd_response(result)


@router.post("", summary="Send node command (legacy query string contract)")
async def post_nodes(
    request: Request,
    service: Annotated[NodesService, Depends(get_nodes_service)],
) -> dict:
    """Dispatch on the query string like the Java Restlet resource.

    - POST /nodes?update : multipart node list + firmware for open nodes
    - POST /nodes?cn-update : multipart node list + firmware for control nodes
    - POST /nodes?profile : JSON {"update": {profile}, "nodes": [...]}
    - POST /nodes?<cmd> : JSON node list; cmd in start, stop, reset,
      debug-start, debug-stop, update-idle, cn-reset, profile-reset
    """
    params = request.query_params
    if "update" in params:
        return await _update_open_nodes(request, service)
    if "cn-update" in params:
        return await _update_control_nodes(request, service)
    if "profile" in params:
        return await _update_profile(request, service)
    return await _send_node_command(request, service)


@router.put("", summary="Reload node properties from OAR")
async def update_nodes_properties(
    settings: Annotated[Settings, Depends(get_settings)],
    registry: Annotated[DriverRegistry, Depends(get_driver_registry)],
) -> dict:
    """Trigger a reload of driver instances from the OAR resource API.

    A failed reload (OAR unreachable) keeps the current drivers and is
    answered as a failed site, so that the caller sees it.
    """
    loaded = await run_in_threadpool(registry.load)
    site_fqdn = f"{settings.site}.{settings.dns_domain}"
    if not loaded:
        logger.error("Nodes properties update failed: %s", site_fqdn)
        return {1: {site_fqdn: "Failed to load resources from OAR API"}}
    logger.info("Nodes properties update: %s", site_fqdn)
    return {0: {site_fqdn: ""}}

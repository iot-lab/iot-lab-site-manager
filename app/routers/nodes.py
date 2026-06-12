import logging
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status

from app.core.config import Settings, get_settings
from app.core.deps import get_driver_registry, get_nodes_service
from app.schemas.profile import Profile
from app.services.driver_registry import DriverRegistry
from app.services.nodes_service import NodesService

router = APIRouter(prefix="/nodes", tags=["nodes"])
logger = logging.getLogger(__name__)

_OPEN_NODE_CMDS = {
    "start",
    "stop",
    "reset",
    "debug-start",
    "debug-stop",
    "update-idle",
}
_CONTROL_NODE_CMDS = {"cn-reset", "profile-reset"}


def _cmd_response(cmd_result) -> dict:
    return cmd_result.to_dict()


@router.post("", summary="Send node command")
async def send_cmd_nodes(
    nodes: list[str],
    cmd: Annotated[str, Query()],
    service: Annotated[NodesService, Depends(get_nodes_service)],
) -> dict:
    """Send a node command.

    Accepted commands: start, stop, reset, debug-start, debug-stop,
    update-idle, cn-reset, profile-reset.
    """
    logger.info("Nodes %s: %s", cmd, nodes)
    if cmd == "start":
        result = service.start_open_nodes(nodes)
    elif cmd == "stop":
        result = service.stop_open_nodes(nodes)
    elif cmd == "reset":
        result = service.reset_open_nodes(nodes)
    elif cmd == "debug-start":
        result = service.debug_start_open_nodes(nodes)
    elif cmd == "debug-stop":
        result = service.debug_stop_open_nodes(nodes)
    elif cmd == "update-idle":
        result = service.flash_idle_open_nodes(nodes)
    elif cmd == "cn-reset":
        result = service.reset_control_nodes(nodes)
    elif cmd == "profile-reset":
        result = service.reset_profile_control_nodes(nodes)
    else:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail=f"Unknown command: {cmd}"
        )
    logger.info("Nodes %s results: %s", cmd, result.to_dict())
    return _cmd_response(result)


@router.post("/update", summary="Flash firmware on open nodes")
async def update_open_nodes(
    files: Annotated[list[UploadFile], File()],
    service: Annotated[NodesService, Depends(get_nodes_service)],
    binary: Annotated[bool, Query()] = False,
    offset: Annotated[int, Query()] = 0,
) -> dict:
    """Multipart upload: JSON array of node addresses + firmware binary."""
    node_addresses: list[str] = []
    firmware_data: bytes = b""
    firmware_name: str = "firmware"

    for upload in files:
        data = await upload.read()
        fname = upload.filename or upload.name or ""
        if fname.endswith(".json") or upload.content_type == "application/json":
            import json  # noqa: PLC0415

            node_addresses = json.loads(data)
        else:
            firmware_data = data
            firmware_name = fname or "firmware"

    if not node_addresses:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="Missing node list JSON"
        )
    if not firmware_data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Missing firmware file")

    if binary:
        logger.info("Sending binary firmware format")
    result = service.update_open_nodes(
        node_addresses, firmware_data, firmware_name, binary, offset
    )
    logger.info("Nodes update results: %s", result.to_dict())
    return _cmd_response(result)


@router.post("/cn-update", summary="Flash firmware on control nodes")
async def update_control_nodes(
    files: Annotated[list[UploadFile], File()],
    service: Annotated[NodesService, Depends(get_nodes_service)],
) -> dict:
    """Multipart upload: JSON array of node addresses + control-node firmware binary."""
    import json

    node_addresses: list[str] = []
    firmware_data: bytes = b""
    firmware_name: str = "firmware"

    for upload in files:
        data = await upload.read()
        fname = upload.filename or upload.name or ""
        if fname.endswith(".json") or upload.content_type == "application/json":
            node_addresses = json.loads(data)
        else:
            firmware_data = data
            firmware_name = fname or "firmware"

    if not node_addresses:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="Missing node list JSON"
        )

    result = service.update_control_nodes(node_addresses, firmware_data, firmware_name)
    logger.info("Admin nodes update results: %s", result.to_dict())
    return _cmd_response(result)


@router.post("/profile", summary="Update control node monitoring profile")
async def update_profile_control_nodes(
    nodes: list[str],
    profile: Profile,
    service: Annotated[NodesService, Depends(get_nodes_service)],
) -> dict:
    result = service.update_profile_control_nodes(nodes, profile)
    logger.info("Nodes profile update results: %s", result.to_dict())
    return _cmd_response(result)


@router.put("", summary="Reload node properties from OAR")
async def update_nodes_properties(
    settings: Annotated[Settings, Depends(get_settings)],
    registry: Annotated[DriverRegistry, Depends(get_driver_registry)],
) -> dict:
    """Trigger a reload of driver instances from the OAR resource API."""
    registry.load()
    site_fqdn = f"{settings.site}.{settings.dns_domain}"
    logger.info("Nodes properties update: %s", site_fqdn)
    return {0: {site_fqdn: ""}}

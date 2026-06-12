import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from starlette.concurrency import run_in_threadpool

from app.core.deps import get_experiment_service
from app.services.experiment_service import ExperimentService

router = APIRouter(prefix="/experiments", tags=["experiments"])
logger = logging.getLogger(__name__)


def _cmd_response(cmd_result) -> dict:
    return cmd_result.to_dict()


async def _parse_multipart(request: Request) -> tuple[bytes | None, dict[str, bytes]]:
    """Split a legacy multipart upload into (JSON file, other files by name)."""
    json_data: bytes | None = None
    other_files: dict[str, bytes] = {}

    form = await request.form()
    for _, value in form.multi_items():
        if isinstance(value, str):
            continue
        data = await value.read()
        filename = value.filename or ""
        if filename.endswith(".json") or value.content_type == "application/json":
            json_data = data
        else:
            other_files[filename] = data
    return json_data, other_files


async def _start_experiment(
    exp_id: int, request: Request, service: ExperimentService
) -> dict:
    exp_site_data, firmware_files = await _parse_multipart(request)
    if exp_site_data is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="Missing experiment JSON file"
        )

    logger.info("Start experiment %d", exp_id)
    result = await run_in_threadpool(
        service.start_experiment, exp_id, exp_site_data, firmware_files
    )
    logger.info("Start experiment %d results: %s", exp_id, result.to_dict())
    return _cmd_response(result)


async def _run_experiment_script(
    exp_id: int, user_login: str, request: Request, service: ExperimentService
) -> dict:
    site_assoc_data, script_files = await _parse_multipart(request)
    if site_assoc_data is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="Missing site associations JSON"
        )

    logger.info("Run script (%d, %s)", exp_id, user_login)
    result = await run_in_threadpool(
        service.run_experiment_script,
        exp_id,
        user_login,
        site_assoc_data,
        script_files,
    )
    logger.info("Run script results: %s", result.to_dict())
    return _cmd_response(result)


# The Java Restlet application attaches the same resource to all four paths
# and dispatches POST on the presence of the "run" query parameter:
# - POST /experiments/{id}[?run] and /experiments/{id}/{user}[?run]
# - POST /experiments/{id}/script[/{user}] (always a script run here)
@router.post("/{exp_id}/script", summary="Run experiment script")
@router.post("/{exp_id}/script/{user_login}", summary="Run experiment script as user")
async def post_experiment_script(
    exp_id: int,
    request: Request,
    service: Annotated[ExperimentService, Depends(get_experiment_service)],
    user_login: str = "",
) -> dict:
    return await _run_experiment_script(exp_id, user_login, request, service)


@router.post("/{exp_id}", summary="Start experiment or run script (?run)")
@router.post(
    "/{exp_id}/{user_login}", summary="Start experiment or run script (?run) as user"
)
async def post_experiment(
    exp_id: int,
    request: Request,
    service: Annotated[ExperimentService, Depends(get_experiment_service)],
    user_login: str = "",
) -> dict:
    """Start an experiment, or run a script when the legacy ?run flag is set.

    Multipart upload: one JSON file (ExperimentSite or SiteAssociations for
    ?run) + optional firmware or script files.
    """
    if "run" in request.query_params:
        return await _run_experiment_script(exp_id, user_login, request, service)
    return await _start_experiment(exp_id, request, service)


@router.delete("/{exp_id}", summary="Stop experiment")
async def stop_experiment(
    exp_id: int,
    service: Annotated[ExperimentService, Depends(get_experiment_service)],
) -> dict:
    logger.info("Stop experiment %d", exp_id)
    try:
        result = await run_in_threadpool(service.stop_experiment, exp_id)
    except Exception as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        ) from exc
    logger.info("Stop experiment %d results: %s", exp_id, result.to_dict())
    return _cmd_response(result)


@router.put("/{exp_id}", summary="Kill experiment script")
@router.put("/{exp_id}/script", summary="Kill experiment script")
async def kill_experiment_script(
    exp_id: int,
    service: Annotated[ExperimentService, Depends(get_experiment_service)],
) -> dict:
    logger.info("Kill script experiment %d", exp_id)
    result = await run_in_threadpool(service.kill_experiment_script, exp_id)
    logger.info("Kill script results: %s", result.to_dict())
    return _cmd_response(result)


@router.get("/{exp_id}", summary="Get experiment script status")
@router.get("/{exp_id}/script", summary="Get experiment script status")
async def get_experiment_script_status(
    exp_id: int,
    service: Annotated[ExperimentService, Depends(get_experiment_service)],
) -> dict:
    logger.info("Get status script experiment %d", exp_id)
    result = await run_in_threadpool(service.get_status_experiment_script, exp_id)
    logger.info("Get status script results: %s", result.to_dict())
    return _cmd_response(result)

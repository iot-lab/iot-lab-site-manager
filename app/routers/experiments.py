import logging
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from app.core.deps import get_experiment_service
from app.services.experiment_service import ExperimentService

router = APIRouter(prefix="/experiments", tags=["experiments"])
logger = logging.getLogger(__name__)


def _cmd_response(cmd_result) -> dict:
    return cmd_result.to_dict()


@router.post("/{exp_id}", summary="Start experiment")
async def start_experiment(
    exp_id: int,
    files: Annotated[list[UploadFile], File()],
    service: Annotated[ExperimentService, Depends(get_experiment_service)],
) -> dict:
    """Start an experiment.

    Multipart upload: one JSON file (ExperimentSite) + optional firmware files.
    """
    exp_site_data: bytes | None = None
    firmware_files: dict[str, bytes] = {}

    for upload in files:
        data = await upload.read()
        filename = upload.filename or upload.name or ""
        if filename.endswith(".json") or upload.content_type == "application/json":
            exp_site_data = data
        else:
            firmware_files[filename] = data

    if exp_site_data is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="Missing experiment JSON file"
        )

    logger.info("Start experiment %d", exp_id)
    result = service.start_experiment(exp_id, exp_site_data, firmware_files)
    logger.info("Start experiment %d results: %s", exp_id, result.to_dict())
    return _cmd_response(result)


@router.delete("/{exp_id}", summary="Stop experiment")
async def stop_experiment(
    exp_id: int,
    service: Annotated[ExperimentService, Depends(get_experiment_service)],
) -> dict:
    logger.info("Stop experiment %d", exp_id)
    try:
        result = service.stop_experiment(exp_id)
    except Exception as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        ) from exc
    logger.info("Stop experiment %d results: %s", exp_id, result.to_dict())
    return _cmd_response(result)


@router.post("/{exp_id}/script", summary="Run experiment script")
@router.post("/{exp_id}/script/{user_login}", summary="Run experiment script as user")
async def run_experiment_script(
    exp_id: int,
    files: Annotated[list[UploadFile], File()],
    service: Annotated[ExperimentService, Depends(get_experiment_service)],
    user_login: str = "",
) -> dict:
    site_assoc_data: bytes | None = None
    script_files: dict[str, bytes] = {}

    for upload in files:
        data = await upload.read()
        filename = upload.filename or upload.name or ""
        if upload.content_type == "application/json" or filename.endswith(".json"):
            site_assoc_data = data
        else:
            script_files[filename] = data

    if site_assoc_data is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="Missing site associations JSON"
        )

    logger.info("Run script (%d, %s)", exp_id, user_login)
    result = service.run_experiment_script(
        exp_id, user_login, site_assoc_data, script_files
    )
    logger.info("Run script results: %s", result.to_dict())
    return _cmd_response(result)


@router.put("/{exp_id}", summary="Kill experiment script")
@router.put("/{exp_id}/script", summary="Kill experiment script")
async def kill_experiment_script(
    exp_id: int,
    service: Annotated[ExperimentService, Depends(get_experiment_service)],
) -> dict:
    logger.info("Kill script experiment %d", exp_id)
    result = service.kill_experiment_script(exp_id)
    logger.info("Kill script results: %s", result.to_dict())
    return _cmd_response(result)


@router.get("/{exp_id}", summary="Get experiment script status")
@router.get("/{exp_id}/script", summary="Get experiment script status")
async def get_experiment_script_status(
    exp_id: int,
    service: Annotated[ExperimentService, Depends(get_experiment_service)],
) -> dict:
    logger.info("Get status script experiment %d", exp_id)
    result = service.get_status_experiment_script(exp_id)
    logger.info("Get status script results: %s", result.to_dict())
    return _cmd_response(result)

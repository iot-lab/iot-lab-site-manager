import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.access_log import AccessLogMiddleware
from app.core.config import get_settings
from app.core.deps import (
    get_driver_registry,
    get_experiment_service,
    get_nodes_service,
)
from app.core.logging import configure_logging
from app.managers.nodes_status_manager import NodesStatusManager

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Loading driver registry from OAR API")
    registry = get_driver_registry()
    nodes_status_manager = NodesStatusManager(get_settings(), registry)
    nodes_status_manager.start()
    yield
    nodes_status_manager.shutdown()
    get_experiment_service().shutdown()
    get_nodes_service().shutdown()


app = FastAPI(
    title="IoT-LAB Site Manager",
    version="2.0.0",
    root_path=settings.api_prefix,
    lifespan=lifespan,
)

app.add_middleware(AccessLogMiddleware)

from app.routers import experiments, nodes  # noqa: E402

app.include_router(experiments.router)
app.include_router(nodes.router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}

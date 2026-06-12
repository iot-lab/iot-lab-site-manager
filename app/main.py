import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.config import get_settings
from app.core.deps import get_driver_registry

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Loading driver registry from OAR API")
    get_driver_registry()
    yield


app = FastAPI(
    title="IoT-LAB Site Manager",
    version="2.0.0",
    root_path=settings.api_prefix,
    lifespan=lifespan,
)

from app.routers import experiments, nodes  # noqa: E402

app.include_router(experiments.router)
app.include_router(nodes.router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}

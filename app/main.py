# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from contextlib import asynccontextmanager

import anyio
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


def _log_settings() -> None:
    """Effective configuration at startup (no secrets): the first thing to
    check when a site manager misbehaves after a deployment"""
    s = get_settings()
    logger.info(
        "Site manager for %s: OAR API %s, frontend %s, NFS %s, power %s, log level %s",
        s.site,
        s.oar_api_url,
        f"{s.host_ssh}:{s.ssh_port} ({s.user_ssh})"
        if s.host_ssh
        else "none (no firewall, no user scripts)",
        s.host_nfs,
        f"{s.power_ssh_user}@{s.host_power}:{s.power_ssh_port}"
        if s.host_power
        else "none",
        s.log_level,
    )
    logger.info(
        "Boot of the nodes without gateway: timeout %ds%s, delay %ds%s",
        s.power_boot_timeout,
        f" ({s.power_boot_timeouts})" if s.power_boot_timeouts else "",
        s.power_boot_delay,
        f" ({s.power_boot_delays})" if s.power_boot_delays else "",
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    _log_settings()
    # the routes run the blocking start and stop in these threads
    anyio.to_thread.current_default_thread_limiter().total_tokens = (
        get_settings().request_threads
    )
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

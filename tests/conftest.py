# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import os

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("ENV_FILE", "tests/.env.test")


@pytest.fixture(scope="session")
def test_client():
    from app.core.config import get_settings
    from app.core.deps import (
        get_driver_registry,
        get_experiment_service,
        get_nodes_service,
    )
    from app.main import app

    # Clear lru_cache so test env vars are picked up
    get_settings.cache_clear()
    get_driver_registry.cache_clear()
    get_experiment_service.cache_clear()
    get_nodes_service.cache_clear()

    with TestClient(app, raise_server_exceptions=False) as client:
        yield client

# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tests for the context of the log lines (request, experiment, node)."""

import logging
from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.concurrency import run_in_threadpool

from app.core.access_log import AccessLogMiddleware
from app.core.log_context import (
    ContextFilter,
    current_context,
    log_context,
    short_name,
    submit,
)


def test_nested_contexts_and_reset():
    assert current_context() == ""
    with log_context(req="r1"):
        with log_context(exp=42, node=None, user=""):
            assert current_context() == "req=r1 exp=42"
        assert current_context() == "req=r1"
    assert current_context() == ""


def test_submit_carries_the_context_into_the_thread():
    with ThreadPoolExecutor(max_workers=2) as pool, log_context(exp=7):
        futures = [submit(pool, current_context, node=n) for n in ("m3-1", "m3-2")]
        contexts = [f.result() for f in futures]
    assert contexts == ["exp=7 node=m3-1", "exp=7 node=m3-2"]


def test_plain_pool_submit_has_no_context():
    """What submit() is for: a ThreadPoolExecutor doesn't copy the context"""
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(lambda: None).result()  # start the worker thread
        with log_context(exp=7):
            assert pool.submit(current_context).result() == ""


def test_filter_sets_ctx():
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "m", (), None)
    ContextFilter().filter(record)
    assert record.ctx == ""
    with log_context(exp=1):
        ContextFilter().filter(record)
    assert record.ctx == "[exp=1] "


def test_short_name():
    assert short_name("m3-12.grenoble.iot-lab.info") == "m3-12"


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(AccessLogMiddleware)

    @app.get("/context")
    async def context() -> dict:
        # FastAPI runs blocking work in run_in_threadpool, like the routes
        return {"ctx": await run_in_threadpool(current_context)}

    return app


class TestRequestId:
    def test_new_id_in_the_context_and_the_header(self):
        with TestClient(_app()) as client:
            resp = client.get("/context")
        request_id = resp.headers["x-request-id"]
        assert len(request_id) == 8
        assert resp.json()["ctx"] == f"req={request_id}"

    def test_id_of_the_client_is_kept(self):
        with TestClient(_app()) as client:
            resp = client.get("/context", headers={"X-Request-ID": "tm-4242.1"})
        assert resp.headers["x-request-id"] == "tm-4242.1"
        assert resp.json()["ctx"] == "req=tm-4242.1"

    def test_invalid_id_of_the_client_is_replaced(self):
        with TestClient(_app()) as client:
            resp = client.get("/context", headers={"X-Request-ID": "a b;c"})
        assert resp.headers["x-request-id"] != "a b;c"
        assert len(resp.headers["x-request-id"]) == 8

    def test_access_line_has_the_request_id(self, caplog):
        """The access line is logged inside the request context: the filter
        of the log handler, run at that moment, gives it the request id"""
        handler_contexts = []

        class Capture(logging.Handler):
            def emit(self, record):
                ContextFilter().filter(record)
                handler_contexts.append(record.ctx)

        access = logging.getLogger("app.access")
        capture = Capture()
        level = access.level
        access.setLevel(logging.INFO)
        access.addHandler(capture)
        try:
            with TestClient(_app()) as client:
                resp = client.get("/context")
        finally:
            access.removeHandler(capture)
            access.setLevel(level)
        assert handler_contexts == [f"[req={resp.headers['x-request-id']}] "]

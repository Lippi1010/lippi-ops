from __future__ import annotations

import importlib.util
import sys
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, RedirectResponse, Response

from lippi_ops.auth import SESSION_COOKIE_NAME


MODULE_DIR = Path(__file__).resolve().parent
router = APIRouter()


def ensure_pulse_module_path():
    module_dir = str(MODULE_DIR)
    if module_dir not in sys.path:
        sys.path.insert(0, module_dir)
    return module_dir


@contextmanager
def pulse_module_path():
    # Pulse contains legacy sibling imports used by background jobs and trap callbacks.
    # Keep this path available for the process lifetime, not just during web dispatch.
    ensure_pulse_module_path()
    try:
        yield
    finally:
        pass


@lru_cache(maxsize=1)
def _pulse_app():
    module_name = "lippi_ops_pulse_runtime"
    if module_name in sys.modules:
        return sys.modules[module_name].create_app()

    with pulse_module_path():
        spec = importlib.util.spec_from_file_location(module_name, MODULE_DIR / "app.py")
        if not spec or not spec.loader:
            raise RuntimeError("Unable to load internal Lippi Pulse app")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        return module.create_app()


def ensure_pulse_runtime_started():
    return _pulse_app()


@router.api_route("", methods=["GET"])
async def pulse_root_redirect():
    return RedirectResponse(url="/pulse/", status_code=307)


@router.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def dispatch_pulse(path: str, request: Request):
    normalized = path.strip("/")
    if normalized in {"login", "logout"}:
        return RedirectResponse(url="/login", status_code=302)
    if normalized in {"api/login", "api/logout"}:
        return JSONResponse({"error": "authentication is managed by Lippi Ops"}, status_code=410)

    body = await request.body()
    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in {"host", "content-length", "connection", "transfer-encoding", "cookie"}
    }
    flask_app = _pulse_app()
    ops_session_cookie = request.cookies.get(SESSION_COOKIE_NAME)
    result = await run_in_threadpool(
        _dispatch_with_flask,
        flask_app,
        normalized,
        request.method,
        request.url.query,
        body,
        headers,
        ops_session_cookie,
    )

    response = Response(
        content=result["body"],
        status_code=result["status_code"],
        media_type=result["mimetype"],
    )
    for key, values in result["headers"]:
        for value in values:
            response.raw_headers.append((key.lower().encode("latin-1"), value.encode("latin-1")))
    return response


def _dispatch_with_flask(flask_app, normalized, method, query_string, body, headers, ops_session_cookie):
    with pulse_module_path():
        with flask_app.test_client() as client:
            if ops_session_cookie:
                try:
                    client.set_cookie(SESSION_COOKIE_NAME, ops_session_cookie)
                except TypeError:
                    client.set_cookie("localhost", SESSION_COOKIE_NAME, ops_session_cookie)
            result = client.open(
                path="/" + normalized,
                method=method,
                query_string=query_string,
                data=body,
                headers=headers,
                environ_overrides={"SCRIPT_NAME": "/pulse"},
            )
    excluded_headers = {"content-length", "connection", "transfer-encoding"}
    response_headers = []
    for key in result.headers.keys():
        if key.lower() in excluded_headers:
            continue
        response_headers.append((key, result.headers.getlist(key)))
    return {
        "body": result.get_data(),
        "status_code": result.status_code,
        "mimetype": result.mimetype,
        "headers": response_headers,
    }

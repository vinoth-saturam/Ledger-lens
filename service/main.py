"""The application: `make api` (development) or `make app` (built front end included)."""

from __future__ import annotations

import threading
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import yaml
from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from service import (
    catalog,
    insights,
    insights_api,
    playground_api,
    readiness,
    security,
    studio_api,
)
from service.api import router
from service.config import Config, from_env
from service.db import make_engine, make_sessions
from service.graphstore import GraphStore
from service.runner import Runner
from service.warehouse import Warehouse
from usecase.model_guard import guarded_model

DRAFTS_PER_WINDOW = 20
MAILS_PER_WINDOW = 5
ASKS_PER_WINDOW = 40
PLAYGROUND_ASKS_PER_WINDOW = 30
CLIENT_HEADER = "x-requested-with"
CLIENT_VALUE = "shelfguard"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def create_app(config: Config | None = None) -> FastAPI:
    config = config or from_env()
    engine = make_engine(config.database_url)
    sessions = make_sessions(engine)
    warehouse = Warehouse(config.stores.warehouse_url)
    graphs = GraphStore(
        config.stores.neo4j_uri,
        config.stores.neo4j_user,
        config.stores.neo4j_password,
    )
    runner = Runner(config, sessions, warehouse, graphs)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        runner.recover()
        _prepare_stores(app, sessions)
        with sessions.begin() as db:
            datasets = catalog.sync_datasets(db, config)
            settings = readiness.app_config(db)
            if settings.active_dataset_id is None and datasets:
                names = {d.name: d.id for d in datasets}
                settings.active_dataset_id = names.get("out", datasets[0].id)
        stop = threading.Event()
        if config.background_runs:
            threading.Thread(
                target=_clock, args=(app, stop), name="schedule", daemon=True
            ).start()
        yield
        stop.set()
        runner.close()
        warehouse.close()
        graphs.close()
        engine.dispose()

    app = FastAPI(
        title="ShelfGuard",
        lifespan=lifespan,
        # The interactive docs page would load scripts from the internet.
        docs_url=None,
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.state.config = config
    app.state.engine = engine
    app.state.sessions = sessions
    app.state.runner = runner
    app.state.warehouse = warehouse
    app.state.graphs = graphs
    app.state.run_lock = threading.Lock()
    # retries and the daily spend cap wrap the adapter; tests hand in a fake
    app.state.make_model = lambda: guarded_model(daily_cap=True)
    app.state.drafts = security.Throttle(DRAFTS_PER_WINDOW, config.login_window_s)
    app.state.assistant = security.Throttle(ASKS_PER_WINDOW, config.login_window_s)
    app.state.playground = security.Throttle(
        PLAYGROUND_ASKS_PER_WINDOW, config.login_window_s
    )
    app.state.mails = security.Throttle(MAILS_PER_WINDOW, config.login_window_s)
    app.state.throttle = security.Throttle(config.login_attempts, config.login_window_s)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(config.allowed_hosts))

    @app.middleware("http")
    async def guard(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Refuse cross-site writes, and add the usual protective headers."""
        api = request.url.path.startswith("/api/")
        if api and request.method not in SAFE_METHODS:
            origin = request.headers.get("origin")
            own = f"{request.url.scheme}://{request.headers.get('host', '')}"
            if request.headers.get(CLIENT_HEADER) != CLIENT_VALUE or (
                origin is not None
                and origin != own
                and origin not in config.allowed_origins
            ):
                return JSONResponse({"detail": "Request refused"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if api:
            response.headers["Cache-Control"] = "no-store"
        return response

    app.include_router(router)
    app.include_router(studio_api.router)
    app.include_router(insights_api.router)
    app.include_router(playground_api.router)
    _serve_front_end(app, config)
    return app


def _prepare_stores(app: FastAPI, sessions: Any) -> None:
    """The statement's areas, the warehouse's log table and Neo4j's constraints and ontology.
    The warehouse and Neo4j are optional: a missing one is reported on the Studio, not raised."""
    with sessions.begin() as db:
        insights.seed_areas(db)
    warehouse: Warehouse = app.state.warehouse
    graphs: GraphStore = app.state.graphs
    if warehouse.configured:
        try:
            warehouse.init()
        except Exception:
            studio_api.logger.exception("the warehouse could not be prepared")
    if graphs.configured:
        try:
            graphs.init()
            graphs.sync_ontology(yaml.safe_load(insights.ONTOLOGY.read_text("utf-8")))
            with sessions.begin() as db:
                graphs.sync_areas(insights.graph_areas(db))
        except Exception:
            studio_api.logger.exception("Neo4j could not be prepared")


def _clock(app: FastAPI, stop: threading.Event) -> None:
    """Start scheduled live runs. Checks once a minute."""
    while not stop.wait(60):
        try:
            studio_api.run_due(app)
        except Exception:  # the next minute tries again
            studio_api.logger.exception("the scheduled run could not start")


def _serve_front_end(app: FastAPI, config: Config) -> None:
    """Serve the built front end, if there is one, from the same address as the API."""
    dist = config.frontend_dist
    if dist is None or not (dist / "index.html").is_file():
        return
    root = dist.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def front_end(path: str) -> Response:
        if path.startswith("api/"):
            return JSONResponse({"detail": "Not found"}, status_code=404)
        target = (root / path).resolve()
        if target.is_file() and target.is_relative_to(root):
            return FileResponse(target)
        return FileResponse(root / "index.html")

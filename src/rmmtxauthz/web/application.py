"""FastAPI entrypoint"""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from libadvian.tasks import TaskMaster
from libpvarki.logging import add_trace_and_audit, init_logging

from rmmtxauthz import __version__

from ..config import RMMTXSettings
from ..db.dbinit import init_db
from .description import router as descriptionsrouter
from .description import router_v2 as descriptionsrouterv2
from .health import hrouter
from .instructions import router as irouter
from .interop import interoprouter
from .mediamtx import mtxrouter
from .playback import playback_router, playback_session
from .usercrud import crudrouter
from .userdirect import userrouter
from .userproxy import userrouterproxy

LOGGER = logging.getLogger(__name__)


@asynccontextmanager
async def app_lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Manage lifespan stuff like DB initialization"""
    LOGGER.debug("DB startup")
    await asyncio.gather(
        init_db(),
    )
    async with playback_session() as session:
        app.state.playback = session
        yield None
    LOGGER.debug("Cleanup")
    await TaskMaster.singleton().stop_lingering_tasks()  # Make sure tasks get finished


def get_app_no_init() -> FastAPI:
    """Just get the app, do not init logging etc"""
    app = FastAPI(
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        title="RM<->MediaMTX integration API",
        lifespan=app_lifespan,
        version=__version__,
    )
    app.include_router(interoprouter, prefix="/api/v1/interop", tags=["interop"])
    app.include_router(crudrouter, prefix="/api/v1/users", tags=["users"])
    app.include_router(mtxrouter, prefix="/api/v1/mediamtx", tags=["mediamtx"])
    app.include_router(playback_router, prefix="/api/v1/playback", tags=["playback"])
    app.include_router(userrouter, prefix="/api/v1/direct", tags=["directuser"])
    app.include_router(irouter, prefix="/api/v1", tags=["instructions"])
    app.include_router(descriptionsrouter, prefix="/api/v1", tags=["instructions"])
    app.include_router(hrouter, prefix="/api/v1", tags=["health"])
    app.include_router(userrouterproxy, prefix="/api/v1/proxy", tags=["proxyuser"])

    app.include_router(descriptionsrouterv2, prefix="/api/v2", tags=["description"])
    return app


def redact_access_query(record: logging.LogRecord) -> bool:
    """Uvicorn logs the request target as the third access log argument."""
    args = record.args
    if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
        record.args = (*args[:2], args[2].partition("?")[0], *args[3:])
    return True


def get_app() -> FastAPI:
    """Returns the FastAPI application."""
    config = RMMTXSettings.singleton()
    loglevel = getattr(logging, config.log_level.upper(), 30)
    add_trace_and_audit()
    init_logging(loglevel)
    logging.getLogger("uvicorn.access").addFilter(redact_access_query)
    return get_app_no_init()

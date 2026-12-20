from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.version import __version__


@asynccontextmanager
async def lifespan(_app: FastAPI):
    from app.services.bootstrap import run_at_startup

    run_at_startup()
    yield


def create_app(*, bootstrap: bool = True) -> FastAPI:
    s = get_settings()
    s.assert_production_safe()
    app = FastAPI(
        lifespan=lifespan if bootstrap else None,
        title=s.app_name,
        version=__version__,
        openapi_url=f"{s.api_prefix}/openapi.json",
        docs_url=f"{s.api_prefix}/docs",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.include_router(api_router, prefix=s.api_prefix)
    return app


app = create_app()

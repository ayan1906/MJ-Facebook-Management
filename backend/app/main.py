import asyncio
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.health import router as health_router
from app.api.v1.router import api_v1_router
from app.core.config import get_settings
from app.services.comment_automation_service import comment_sync_monitor_loop
from app.services.messenger_automation_service import messenger_sync_monitor_loop
from app.services.token_health_service import token_health_monitor_loop

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Run lightweight periodic Page token health and comment sync monitors."""
    settings = get_settings()
    stop_event = asyncio.Event()
    tasks = []
    if settings.meta_health_monitor_enabled and settings.is_meta_oauth_configured:
        tasks.append(asyncio.create_task(token_health_monitor_loop(stop_event)))
    if settings.meta_comment_sync_enabled and settings.is_meta_oauth_configured:
        tasks.append(asyncio.create_task(comment_sync_monitor_loop(stop_event)))
    if settings.meta_messenger_sync_enabled and settings.is_meta_oauth_configured:
        tasks.append(asyncio.create_task(messenger_sync_monitor_loop(stop_event)))
    try:
        yield
    finally:
        stop_event.set()
        for task in tasks:
            task.cancel()
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()

    application = FastAPI(
        title=settings.app_name,
        debug=settings.debug,
        version="0.1.0",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(health_router)
    application.include_router(api_v1_router, prefix=settings.api_v1_prefix)
    return application


app = create_app()

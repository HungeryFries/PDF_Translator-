"""FastAPI application entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.api.routes import router
from config.settings import PROJECT_ROOT, ensure_runtime_dirs, get_settings
from utils.logging_setup import setup_logging

settings = get_settings()
ensure_runtime_dirs(settings)
logger = setup_logging(settings)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_runtime_dirs(settings)
    logger.info("%s started", settings.app.name)
    yield


app = FastAPI(title=settings.app.name, version="0.1.0", lifespan=lifespan)
app.include_router(router, prefix="/api")

frontend_dir = PROJECT_ROOT / "frontend"
static_dir = frontend_dir / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.get("/")
async def index() -> FileResponse:
    index_path = frontend_dir / "index.html"
    if not index_path.exists():
        raise FileNotFoundError(f"Frontend missing: {index_path}")
    return FileResponse(index_path)

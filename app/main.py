"""The service: one FastAPI app, a health check, each feature's routes, and the dashboard page."""
import logging
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException

from app.admin.router import router as admin_router
from app.archetypes.router import router as archetypes_router
from app.bets.router import router as bets_router
from app.config import settings
from app.gamelines.router import router as gamelines_router
from app.hits.router import router as hits_router
from app.injuries import watch as injury_watch
from app.injuries.router import router as injuries_router
from app.matchups.router import router as matchups_router
from app.picks.router import router as picks_router
from app.players.router import router as players_router
from app.projections.router import router as projections_router
from app.table.router import router as table_router

# Logs go to stderr (the lab collects them from there), never to a log file.
logging.basicConfig(level=settings.log_level, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)

PAGE = Path(__file__).parent / "static" / "index.html"
PICKS = PAGE.with_name("picks.html")
ADMIN = PAGE.with_name("admin.html")


@asynccontextmanager
async def lifespan(app):
    if settings.data_dir.resolve() == settings.live_dir.resolve():  # inside its container it is /srv/data
        raise RuntimeError(f"{settings.data_dir} is the live store. Copy it with `uv run python -m app.store data`, "
                           "then start with DATA_DIR=data")
    with injury_watch.running() if settings.news_check else nullcontext():
        yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.include_router(players_router)
app.include_router(picks_router)
app.include_router(admin_router)
app.include_router(table_router)
app.include_router(projections_router)
app.include_router(hits_router)
app.include_router(matchups_router)
app.include_router(bets_router)
app.include_router(injuries_router)
app.include_router(gamelines_router)
app.include_router(archetypes_router)


# The dashboard reads failures as {"error": "..."}, so every error answers in that shape.
@app.exception_handler(HTTPException)
def http_error(request: Request, exc: HTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
def bad_input(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "bad input", "detail": exc.errors()}, status_code=422)


@app.exception_handler(Exception)
def crash(request: Request, exc: Exception):
    log.exception("%s %s failed", request.method, request.url.path)
    return JSONResponse({"error": str(exc)}, status_code=500)


@app.get("/", include_in_schema=False)
def page():
    """The mobile dashboard: one HTML file, no build step, talking to the /api routes."""
    return FileResponse(PAGE)


@app.get("/picks", include_in_schema=False)
def picks_page():
    """The daily page: upcoming lines and the model's picks. Everything else is on the dashboard."""
    return FileResponse(PICKS)


@app.get("/admin", include_in_schema=False)
def admin_page():
    """Everything behind the picks: results, lines and credits, games, players and the model."""
    return FileResponse(ADMIN)


@app.get("/shared.{kind}", include_in_schema=False)
def shared(kind: Literal["css", "js"]):
    """The look and the update button that /picks and /admin have in common. Always asked for again, so a
    release never leaves a phone with a new page and old code."""
    return FileResponse(PAGE.with_name(f"shared.{kind}"), headers={"Cache-Control": "no-cache"})


@app.get("/health")
def health():
    """For uptime checks (e.g. Uptime Kuma): answers while the service is up."""
    return {"status": "ok"}

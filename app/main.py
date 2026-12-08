"""Application FastAPI — Portail Client ESN."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg.types.json import Jsonb

from . import config
from .db import close_pool, get_db, open_pool
from .routers import admin, assets, auth, clients, contracts, dashboard, faq, ingestion, requests, users
from .worker import worker_loop

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
log = logging.getLogger("esn.app")

STATIC_DIR = config.BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    open_pool()
    stop_event = asyncio.Event()
    task = asyncio.create_task(worker_loop(stop_event))
    log.info("%s v%s démarré", config.APP_NAME, config.APP_VERSION)
    try:
        yield
    finally:
        stop_event.set()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        close_pool()


app = FastAPI(
    title=config.APP_NAME,
    version=config.APP_VERSION,
    description=(
        "API REST du portail client ESN : parc informatique, abonnements et contrats, "
        "formulaires onboarding / offboarding / demandes spécifiques, RBAC multi-tenant, "
        "clés d'API d'ingestion, webhooks et journal d'audit."
    ),
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

API = "/api/v1"

app.include_router(auth.router, prefix=API)
app.include_router(clients.router, prefix=API)
app.include_router(dashboard.router, prefix=API)
app.include_router(assets.router, prefix=API)
app.include_router(users.router, prefix=API)
app.include_router(contracts.router, prefix=API)
app.include_router(requests.router, prefix=API)
app.include_router(faq.router, prefix=API)
app.include_router(admin.router, prefix=API)
app.include_router(ingestion.router, prefix=API)
app.include_router(ingestion.integration_router, prefix=API)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/api/health", tags=["Supervision"], summary="État de santé API + base")
def health(conn=Depends(get_db)):
    with conn.cursor() as cur:
        cur.execute("SELECT version() AS v, now() AS t")
        row = cur.fetchone()
    return {"status": "ok", "version": config.APP_VERSION, "database": "ok",
            "postgres": row["v"].split(" on ")[0], "time": row["t"]}


@app.get(f"{API}/portal-settings", include_in_schema=False)
def public_portal_settings(conn=Depends(get_db)):
    """Branding public (nom affiché + logo) utilisé par l'écran de connexion."""
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT key, value FROM portal_settings")
            return {row["key"]: row["value"] for row in cur.fetchall()}
    except Exception:
        return {}


@app.post(f"{API}/dev/webhook-sink", include_in_schema=False)
async def webhook_sink(request: Request, conn=Depends(get_db)):
    """Simulateur de PSA : reçoit les webhooks sortants du portail."""
    try:
        payload = await request.json()
    except Exception:
        payload = {"raw": (await request.body()).decode("utf-8", "replace")}
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO webhook_received (signature, payload) VALUES (%s,%s)",
            (request.headers.get("x-esn-signature"), Jsonb(payload)),
        )
    return {"ok": True, "received": True}


@app.exception_handler(Exception)
async def unhandled_exception(request: Request, exc: Exception):
    log.exception("Erreur non gérée sur %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Erreur interne du serveur."})


# ---------------------------------------------------------------------------
# Frontend SPA
# ---------------------------------------------------------------------------
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    icon = STATIC_DIR / "favicon.svg"
    if icon.exists():
        return FileResponse(icon, media_type="image/svg+xml")
    return JSONResponse(status_code=204, content=None)

"""FastAPI application entrypoint for babari backend."""

from __future__ import annotations

import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, text

from config import settings
from database import Base, SessionLocal, engine
from frontend_static import mount_frontend
from routers.agent import router as agent_router
from routers.approvals import router as approvals_router
from routers.auth import router as auth_router
from routers.dashboard import router as dashboard_router
from routers.ingest import router as ingest_router
from routers.orders import router as orders_router
from routers.simulate import router as simulate_router
from seed import seed_demo_data


logger = logging.getLogger("uvicorn.error")
FRONTEND_DIST = BACKEND_DIR.parent / "frontend" / "dist"


def _ensure_lightweight_migrations() -> None:
    """Add newly introduced columns to existing SQLite tables without data loss."""
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())
    if "users" in table_names:
        user_cols = {col["name"] for col in inspector.get_columns("users")}
        with engine.begin() as conn:
            if "business_type" not in user_cols:
                conn.execute(
                    text(
                        "ALTER TABLE users ADD COLUMN business_type VARCHAR(80) NOT NULL DEFAULT 'Kopi & Minuman'"
                    )
                )
            if "qris_image_url" not in user_cols:
                conn.execute(
                    text("ALTER TABLE users ADD COLUMN qris_image_url TEXT")
                )
    if "orders" in table_names:
        order_cols = {col["name"] for col in inspector.get_columns("orders")}
        with engine.begin() as conn:
            if "payment_status" not in order_cols:
                conn.execute(
                    text(
                        "ALTER TABLE orders ADD COLUMN payment_status VARCHAR(24) NOT NULL DEFAULT 'LUNAS'"
                    )
                )
            if "payment_ref" not in order_cols:
                conn.execute(
                    text("ALTER TABLE orders ADD COLUMN payment_ref VARCHAR(64)")
                )
            if "cash_received" not in order_cols:
                conn.execute(
                    text("ALTER TABLE orders ADD COLUMN cash_received FLOAT")
                )
            if "change_amount" not in order_cols:
                conn.execute(
                    text("ALTER TABLE orders ADD COLUMN change_amount FLOAT")
                )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize SQLite tables, apply lightweight migrations, and seed demo data on startup."""
    if settings.is_production and settings.database_url.startswith("sqlite"):
        logger.warning(
            "DATABASE_URL belum diisi: data disimpan di SQLite dan bisa hilang saat server restart."
        )
    Base.metadata.create_all(bind=engine)
    _ensure_lightweight_migrations()
    db = SessionLocal()
    try:
        seed_demo_data(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="babari API",
    description="Autonomous Profit & Cashflow Agent Backend for UMKM",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Stop browsers from guessing file types or framing the app on another site."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


app.include_router(auth_router)
app.include_router(dashboard_router)
app.include_router(orders_router)
app.include_router(simulate_router)
app.include_router(ingest_router)
app.include_router(agent_router)
app.include_router(approvals_router)


@app.get("/api/health", tags=["Health"])
def health_check() -> dict[str, str]:
    """Health check endpoint."""
    return {"status": "ok"}


# Last, because the web app answers every path the API did not claim.
if not mount_frontend(app, FRONTEND_DIST):
    @app.get("/", tags=["Health"])
    def root() -> dict[str, str]:
        """Root service info endpoint."""
        return {
            "service": "babari API",
            "tagline": "Connecting Value. Creating More.",
            "status": "running",
        }

"""
main.py — FastAPI application factory with lifespan, CORS, and route registration.

Run with:
    uvicorn backend.main:app --reload --port 8000

Demo mode: No real Lightning node required.
Set ANTHROPIC_API_KEY env var for live AI matching.
"""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from backend.database import init_db
from backend.routers.auth import router as auth_router
from backend.routers.tasks import router as task_router
from backend.routers.payments import match_router, pay_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    print("✓ Database initialised")
    print("✓ Lightning: DEMO MODE (no real node required)")
    yield


app = FastAPI(
    title="⚡ FreelanceBTC",
    description="AI-powered freelancer marketplace with Bitcoin Lightning micropayments",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
)

# CORS — allow frontend dev server
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API routes
app.include_router(auth_router)
app.include_router(task_router)
app.include_router(match_router)
app.include_router(pay_router)

# Serve frontend SPA
FRONTEND_DIR = Path(__file__).parent.parent / "frontend"

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str = ""):
        index = FRONTEND_DIR / "index.html"
        if index.exists():
            return FileResponse(str(index))
        return {"message": "FreelanceBTC API running. See /api/docs"}

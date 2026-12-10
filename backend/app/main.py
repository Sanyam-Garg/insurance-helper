from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.config import get_settings
from app.db.session import AsyncSessionLocal
from app.ingestion.worker import worker_loop
from app.routers.chat import router as chat_router
from app.routers.policies import router as policies_router
from app.schemas import HealthResponse

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    stop_event = asyncio.Event()
    worker_task = asyncio.create_task(worker_loop(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        await worker_task


app = FastAPI(title="Insurance Policy Helper API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(policies_router)
app.include_router(chat_router)


@app.exception_handler(OSError)
@app.exception_handler(OperationalError)
async def db_connection_error_handler(_request: Request, _exc: Exception):
    return JSONResponse(
        status_code=503,
        content={"detail": "Database is not reachable. Start Postgres with `make db-up && make migrate`."},
    )


@app.get("/api/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    db_ok = False
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
            db_ok = True
    except Exception:
        db_ok = False

    ollama_ok = False
    models: list[str] = []
    missing: list[str] = []
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(f"{settings.ollama_base_url}/api/tags")
            if resp.status_code == 200:
                ollama_ok = True
                models = [m.get("name", "") for m in resp.json().get("models", [])]
                required = [settings.ollama_chat_model, settings.ollama_embed_model]
                for req in required:
                    if not any(m == req or m.startswith(f"{req}:") for m in models):
                        missing.append(req)
    except Exception:
        ollama_ok = False

    return HealthResponse(
        status="ok" if db_ok else "degraded",
        database_ok=db_ok,
        ollama_ok=ollama_ok,
        ollama_models=models,
        missing_models=missing,
    )

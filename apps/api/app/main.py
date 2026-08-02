"""FastAPI uygulama giriş noktası."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.db.session import get_engine

settings = get_settings()

app = FastAPI(
    title="theneedledrop API",
    version="0.1.0",
    docs_url="/docs",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.api_v1_prefix)


@app.get("/health", tags=["meta"])
async def health() -> dict[str, str]:
    """Yük dengeleyici ve manuel kontrol için sağlık durumu.

    DB yapılandırılmamışsa 'memory' döner — bu bir hata değil, Faz 1'de anahtarsız
    çalışma desteklenen bir mod.
    """
    engine = get_engine()
    if engine is None:
        return {"status": "ok", "env": settings.app_env, "db": "memory"}

    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception:
        return {"status": "degraded", "env": settings.app_env, "db": "down"}

    return {"status": "ok", "env": settings.app_env, "db": "ok"}

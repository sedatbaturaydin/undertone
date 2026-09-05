"""FastAPI uygulama giriş noktası."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.i18n import parse_accept_language, translate
from app.db.session import get_engine
from app.services.metadata.worker import build_worker

logger = logging.getLogger(__name__)

settings = get_settings()


def _configure_logging() -> None:
    """Uygulama logger'larına handler bağlar.

    Uvicorn yalnızca KENDİ logger'larını (`uvicorn.*`) yapılandırıyor; kök logger
    handler'sız kaldığı için `app.*` altındaki her `logger.info` sessizce
    düşüyordu. Canlı bulgu (2026-08-16): üretim tamamlandı satırı ve içindeki tüm
    teşhis verisi (allocations, final_source_distribution, coverage_swaps,
    tagged_candidate_ratio, budget/quota tükenmesi) hiçbir yere yazılmıyordu —
    yani gözlemlenebilirlik diye eklenen her şey ölüydü.

    `force` YOK ve kök logger'a yalnızca handler yoksa dokunuyoruz: uvicorn'un
    kendi biçimlendirmesi bozulmasın, testler kendi caplog kurulumlarını
    sürdürebilsin.
    """
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        root.addHandler(handler)
    root.setLevel(logging.INFO if settings.app_env != "development" else logging.DEBUG)
    # Kütüphane gürültüsü teşhis satırlarını boğmasın.
    for noisy in ("httpx", "httpcore", "sqlalchemy.engine", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


_configure_logging()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Metadata zenginleştirme işçisini uygulama ömrü boyunca çalıştırır.

    İşçi `BackgroundTasks` yerine burada yaşıyor: FastAPI 0.106'dan beri `yield`'li
    dependency'ler background task'lardan önce kapatılıyor, yani arka plan işi istek
    session'ını kullanamıyor (2B bulgusu). Yapılandırma uygun değilse `build_worker`
    `None` döner ve hiçbir görev başlamaz.
    """
    worker = build_worker(settings)
    if worker is None:
        yield
        return

    stop = asyncio.Event()
    task = asyncio.create_task(worker.run_forever(stop=stop))
    logger.info("Metadata zenginleştirme işçisi başladı")
    try:
        yield
    finally:
        stop.set()
        task.cancel()
        # Kapanışta iptali bekliyoruz: beklemezsek görev yarım bir session ile ölür.
        with contextlib.suppress(asyncio.CancelledError):
            await task
        logger.info("Metadata zenginleştirme işçisi durdu")


app = FastAPI(
    title="Undertone API",
    version="0.1.0",
    docs_url="/docs",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.api_v1_prefix)


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    """`AppError`ın anahtarını isteğin diline çevirir (spec: yerellestirme §7).

    Dilin okunduğu TEK yer bu: rotalar ve yardımcılar anahtar fırlatıyor, çeviri
    burada yapılıyor. Alternatif her fırlatma yerine bir `locale` parametresi
    taşımaktı; bir yeri unutmak sessizce Türkçe bırakırdı.

    Gövde şekli FastAPI'nin kendi `HTTPException` yanıtıyla AYNI (`{"detail":
    ...}`): istemci tarafında ayrıştırma değişmiyor.
    """
    locale = parse_accept_language(request.headers.get("accept-language"))
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": translate(locale, exc.msg, **exc.params)},
    )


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

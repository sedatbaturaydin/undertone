"""Üretim anında JIT zenginleştirme (spec 2026-08-15 §4.4).

"Bağlan → hemen üret" akışında worker'a yetişme şansı tanımadan üretim yapılırsa
prompt'un dokunabileceği etiket yok. Bu modül eksikleri best-effort tamamlar:
bütçesi sabit, hatası yutulur, üretimi asla düşürmez.
"""

from __future__ import annotations

import asyncio
import logging

from app.repositories.protocols import ArtistMetadataRepository
from app.services.metadata.enrichment import enrich_via_spotify
from app.services.metadata.models import ArtistRef
from app.services.metadata.protocols import SpotifyLookupProvider

logger = logging.getLogger(__name__)

# 6.0: 50 sanatçı = 2 SPARQL batch'i (~2-4 sn) + toplu yazım (~0.5 sn). 4.0'lık ilk
# değer, satır-başına-commit yazımlar yüzünden canlıda hep zaman aşımına uğruyordu
# (ölçüm 2026-08-15); yazımlar toplulaştı, pay yine de ölçüme göre güncellendi.
JIT_BUDGET_SECONDS = 6.0
# Profil ~70-150 sanatçı taşıyabilir; affinity sıralı ilk 50 aday havuzunu domine eden
# sanatçıları kapsar, kalanı worker bitirir.
JIT_MAX_ARTISTS = 50


async def jit_enrich(
    refs: list[ArtistRef],
    artists: ArtistMetadataRepository,
    *,
    lookup: SpotifyLookupProvider | None,
) -> set[str]:
    """Çözülen provider_artist_id kümesi. Her hata yolu boş küme + log (zaman aşımı
    INFO, beklenmeyen hata WARNING)."""
    trimmed = refs[:JIT_MAX_ARTISTS]
    if lookup is None or not trimmed:
        return set()
    try:
        return await asyncio.wait_for(
            enrich_via_spotify(lookup, artists, trimmed), timeout=JIT_BUDGET_SECONDS
        )
    except TimeoutError:
        # Zaman aşımında yarım yazım olabilir (kimlik yazılmış, metadata yazılmamış);
        # zararsız — save_* idempotent, worker aynı sanatçıyı sonra tamamlar.
        logger.info("JIT zenginleştirme zaman bütçesini aştı: %s sanatçı", len(trimmed))
        return set()
    except Exception as exc:  # üretim asla düşmemeli (spec §4.4)
        # Repo/beklenmeyen hata (ör. geçici DB hatası): `asyncio.CancelledError`
        # BaseException olduğundan buraya düşmez, iptal normal şekilde yükselir.
        logger.warning("JIT zenginleştirme beklenmedik hatayla düştü: %s", exc)
        return set()

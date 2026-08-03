"""Metadata zenginleştirmesinin API modelleri.

`GET /api/v1/listening` yanıtına eklenen iki alan burada. Repository sınırındaki tipler
`app.services.metadata.models` içindeki domain dataclass'ları; bunlar yalnızca dışa
dönük şekiller.
"""

from __future__ import annotations

from pydantic import BaseModel


class EnrichmentStatus(BaseModel):
    """Kullanıcının sanatçılarının zenginleştirme durumu.

    `total` snapshot'lardaki farklı sanatçı sayısı; `enriched` metadata'sı yazılmış
    olanlar. `pending` ve `failed` kuyruktan geliyor. Toplamları `total`'a eşit olmak
    zorunda değil: bir sanatçı hem zenginleşmiş hem de yeniden kuyruğa alınmış olabilir.
    """

    total: int = 0
    enriched: int = 0
    pending: int = 0
    failed: int = 0


class TasteTag(BaseModel):
    """Gösterim amaçlı zevk etiketi; `[0, 1]` aralığında normalize edilmiş.

    Faz 4'ün `user_taste_vector`'ü **değil** (bkz. `services/metadata/collect.py`).
    """

    value: str
    weight: float

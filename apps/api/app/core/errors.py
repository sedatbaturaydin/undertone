"""Çevrilebilir uygulama hatası (spec: 2026-09-05-yerellestirme §7).

`HTTPException` yerine bunu fırlatan her yer METİN değil ANAHTAR taşıyor; çeviri
`app/main.py`teki tek istisna işleyicisinde, `Accept-Language` okunduktan sonra
yapılıyor.

**Neden `HTTPException`dan türüyor:** işleyici bir sebeple devre dışı kalsa bile
(başka bir ASGI kabuğu, doğrudan çağrılan bir yardımcı) FastAPI'nin kendi
işleyicisi devreye giriyor ve `detail` olarak ANAHTARI döndürüyor. Yani en kötü
durumda kullanıcı `playlist.notFound` görüyor: çevrilmemiş ama kararlı ve
aranabilir bir değer, sessiz bir 500 değil.

402 (kredi yetersiz) bilinçle `HTTPException` olarak KALIYOR: gövdesi prose
değil, kod ve sayı taşıyor (`code`, `free_balance`, `next_refresh_at`) ve arayüz
cümleyi kendisi kuruyor. Çevrilecek bir metni yok.
"""

from __future__ import annotations

from fastapi import HTTPException

from app.core.i18n import Msg


class AppError(HTTPException):
    def __init__(self, status_code: int, msg: Msg, **params: object) -> None:
        # `detail` anahtarın kendisi: işleyicisiz yolda bile bir şey yazıyor.
        super().__init__(status_code=status_code, detail=str(msg))
        self.msg = msg
        self.params = params

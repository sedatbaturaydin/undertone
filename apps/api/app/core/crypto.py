"""Sağlayıcı token'larının şifrelenmesi.

Refresh ve access token'lar veritabanına düz metin yazılmaz (docs/TECH_STACK.md §7.3).
Fernet seçildi çünkü `cryptography` PyJWT'nin ES256 doğrulaması için zaten kurulu —
yeni bağımlılık gerekmiyor — ve authenticated, versiyonlu bir token formatı veriyor.

Anahtar yoksa `build_token_cipher` None döner ve çağıran endpoint 503 ile yanıtlar:
şifrelenemeyen bir token'ı düz saklamaktansa akışı reddetmek tercih edildi.
"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings


class TokenDecryptionError(RuntimeError):
    """Şifreli token çözülemedi — anahtar değişmiş veya veri bozulmuş olabilir."""


class TokenCipher:
    def __init__(self, key: str) -> None:
        self._fernet = Fernet(key.encode())

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode()).decode()
        except InvalidToken as exc:
            # Mesaja ciphertext konmuyor: hata metinleri loglara düşüyor ve orada
            # token parçası görünmemeli.
            raise TokenDecryptionError("Şifreli token çözülemedi") from exc


def build_token_cipher(settings: Settings) -> TokenCipher | None:
    if not settings.token_encryption_key:
        return None
    return TokenCipher(settings.token_encryption_key)

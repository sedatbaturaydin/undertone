"""Token şifreleme testleri.

Refresh token'ın veritabanına düz metin yazılmaması bir güvenlik gereği
(docs/TECH_STACK.md §7.3), o yüzden round-trip ve anahtarsız davranış ayrı ayrı
doğrulanıyor.
"""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet

from app.core.config import Settings
from app.core.crypto import TokenDecryptionError, build_token_cipher

TEST_KEY = Fernet.generate_key().decode()


def _settings(key: str | None) -> Settings:
    return Settings(_env_file=None, token_encryption_key=key)  # type: ignore[call-arg]


def test_encrypt_decrypt_round_trip() -> None:
    cipher = build_token_cipher(_settings(TEST_KEY))
    assert cipher is not None

    ciphertext = cipher.encrypt("AQD-refresh-token")

    assert ciphertext != "AQD-refresh-token"
    assert cipher.decrypt(ciphertext) == "AQD-refresh-token"


def test_same_plaintext_encrypts_differently() -> None:
    """Fernet her şifrelemede yeni IV kullanır; aynı çıktı, eşleşme sızdırırdı."""
    cipher = build_token_cipher(_settings(TEST_KEY))
    assert cipher is not None

    assert cipher.encrypt("aynı") != cipher.encrypt("aynı")


def test_no_key_returns_none() -> None:
    assert build_token_cipher(_settings(None)) is None


def test_corrupted_ciphertext_raises() -> None:
    cipher = build_token_cipher(_settings(TEST_KEY))
    assert cipher is not None

    with pytest.raises(TokenDecryptionError):
        cipher.decrypt("bozuk-veri")


def test_wrong_key_raises() -> None:
    """Anahtar rotasyonu yok; anahtar değişirse eski token'lar sessizce geçmemeli."""
    first = build_token_cipher(_settings(TEST_KEY))
    second = build_token_cipher(_settings(Fernet.generate_key().decode()))
    assert first is not None and second is not None

    with pytest.raises(TokenDecryptionError):
        second.decrypt(first.encrypt("gizli"))

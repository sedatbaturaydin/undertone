"""Sunucu tarafı çeviri (spec: 2026-09-05-yerellestirme §7).

Mobil arayüz 2026-09-05'te iki dile açıldı ama sunucunun döndürdüğü metinler
Türkçe kalmıştı. Kullanıcıya gerçekten ulaşan iki yer var ve ikisi de burada
çözülüyor:

1. `AppError`ın `detail`i (arayüz bunu bilmediği durum kodlarında ve sonuç
   ekranının teşhis satırında gösteriyor),
2. **Spotify'a yazılan playlist açıklaması** — kullanıcının kendi Spotify
   hesabında görünüyor, yani uygulamadan DIŞARI çıkan tek metin.

**Metin değil ANAHTAR fırlatılıyor.** Rotalar ve yardımcılar `AppError(status,
Msg.X)` yazıyor; çeviri tek bir istisna işleyicisinde, `Accept-Language`
okunduktan sonra yapılıyor (bkz. `app/main.py`). Alternatif her fırlatma yerine
bir `locale` parametresi taşımaktı: yardımcı imzalarını kirletir ve bir yeri
unutmak sessizce Türkçe bırakırdı.

**Kimlik doğrulama hataları (401/503) BİLİNÇLİ olarak çevrilmiyor**
(`AuthError`, `AuthUnavailableError`): "Token 'sub' claim'i içermiyor" gibi
metinler geliştiriciye bakıyor, arayüz onları hiç göstermiyor (401 oturumu
yeniliyor ya da girişe atıyor). Çevirmek gürültü olurdu.

Sözlük eksikliği testle korunuyor (`tests/test_i18n.py`): her `Msg` üyesi iki
dilde de var ve aynı biçimlendirme alanlarını taşıyor. Mobil taraftaki
`en: typeof tr` güvencesinin Python karşılığı bu.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

Locale = Literal["tr", "en"]

SUPPORTED: tuple[Locale, ...] = ("tr", "en")

#: Ürün Türkçe yazıldı; başlıksız ya da tanınmayan bir istek Türkçe alıyor.
DEFAULT_LOCALE: Locale = "tr"


class Msg(StrEnum):
    """Kullanıcıya görünen sunucu metinlerinin anahtarları."""

    # --- Spotify bağlantısı ---
    SPOTIFY_NOT_CONFIGURED = "spotify.notConfigured"
    SPOTIFY_NO_CIPHER = "spotify.noCipher"
    SPOTIFY_BAD_REDIRECT = "spotify.badRedirect"
    SPOTIFY_BAD_CODE = "spotify.badCode"
    SPOTIFY_NO_REFRESH_TOKEN = "spotify.noRefreshToken"
    SPOTIFY_NOT_CONNECTED = "spotify.notConnected"
    SPOTIFY_RECONNECT = "spotify.reconnect"
    SPOTIFY_UNAVAILABLE = "spotify.unavailable"
    SPOTIFY_LISTENING_FETCH_FAILED = "spotify.listeningFetchFailed"

    # --- Üretim ---
    GENERATION_RATE_LIMITED = "generation.rateLimited"
    GENERATION_NEEDS_SPOTIFY = "generation.needsSpotify"
    GENERATION_NO_LISTENING_DATA = "generation.noListeningData"
    GENERATION_FAILED = "generation.failed"
    GENERATION_NOT_FOUND = "generation.notFound"
    GENERATION_IDEMPOTENCY_GONE = "generation.idempotencyGone"
    GENERATION_IDEMPOTENCY_CONFLICT = "generation.idempotencyConflict"

    # --- Playlist ve geri bildirim ---
    PLAYLIST_NOT_FOUND = "playlist.notFound"
    TRACK_NOT_FOUND = "track.notFound"
    EXPORT_NO_MATCHES = "export.noMatches"
    EXPORT_FORBIDDEN = "export.forbidden"

    # --- Hesap ---
    ACCOUNT_DELETE_PARTIAL = "account.deletePartial"

    # --- Uygulamadan DIŞARI çıkan metinler ---
    #: Spotify'a yazılan playlist açıklaması; `prompt` alanını doldurur.
    SPOTIFY_PLAYLIST_DESCRIPTION = "spotify.playlistDescription"
    #: Saklanan açıklama boşsa (eski kayıtlar) Spotify'a yazılan metin.
    SPOTIFY_PLAYLIST_FALLBACK = "spotify.playlistFallback"


_TR: dict[Msg, str] = {
    Msg.SPOTIFY_NOT_CONFIGURED: "Spotify entegrasyonu yapılandırılmamış",
    Msg.SPOTIFY_NO_CIPHER: "Token şifreleme anahtarı yapılandırılmamış",
    Msg.SPOTIFY_BAD_REDIRECT: "Tanınmayan redirect_uri",
    Msg.SPOTIFY_BAD_CODE: "Spotify yetkilendirme kodu geçersiz veya süresi dolmuş",
    Msg.SPOTIFY_NO_REFRESH_TOKEN: "Spotify refresh token döndürmedi",
    Msg.SPOTIFY_NOT_CONNECTED: "Spotify hesabı bağlı değil",
    Msg.SPOTIFY_RECONNECT: "Spotify bağlantısı yeniden kurulmalı",
    Msg.SPOTIFY_UNAVAILABLE: "Spotify şu anda yanıt vermiyor",
    Msg.SPOTIFY_LISTENING_FETCH_FAILED: "Spotify'dan dinleme verisi alınamadı",
    Msg.GENERATION_RATE_LIMITED: (
        "Çok sık üretim isteği: bir dakika içinde en fazla 5 playlist üretebilirsin"
    ),
    Msg.GENERATION_NEEDS_SPOTIFY: "Playlist üretmek için Spotify hesabını bağlaman gerekiyor",
    Msg.GENERATION_NO_LISTENING_DATA: "Dinleme verisi yok: önce Spotify verilerini senkronla",
    Msg.GENERATION_FAILED: "Playlist üretilemedi, tekrar dener misin?",
    Msg.GENERATION_NOT_FOUND: "Üretim bulunamadı",
    Msg.GENERATION_IDEMPOTENCY_GONE: (
        "Bu Idempotency-Key'in bağlı olduğu üretim artık mevcut değil (silinmiş); "
        "yeni bir istek için farklı bir Idempotency-Key kullan"
    ),
    Msg.GENERATION_IDEMPOTENCY_CONFLICT: (
        "Bu Idempotency-Key zaten başka bir üretim için kullanılmış; "
        "yeni bir istek için farklı bir anahtar kullan"
    ),
    Msg.PLAYLIST_NOT_FOUND: "Playlist bulunamadı",
    Msg.TRACK_NOT_FOUND: "Parça bulunamadı",
    Msg.EXPORT_NO_MATCHES: "Playlist'teki hiçbir parça Spotify katalogunda bulunamadı",
    Msg.EXPORT_FORBIDDEN: (
        "Spotify bu işleme izin vermiyor; uygulamanın API erişimi kısıtlanmış olabilir"
    ),
    Msg.ACCOUNT_DELETE_PARTIAL: "Uygulama verisi silindi ancak auth kaydı silinemedi",
    Msg.SPOTIFY_PLAYLIST_DESCRIPTION: '"{prompt}" isteğinden üretildi.',
    Msg.SPOTIFY_PLAYLIST_FALLBACK: "Undertone tarafından üretildi.",
}

_EN: dict[Msg, str] = {
    Msg.SPOTIFY_NOT_CONFIGURED: "The Spotify integration is not configured",
    Msg.SPOTIFY_NO_CIPHER: "The token encryption key is not configured",
    Msg.SPOTIFY_BAD_REDIRECT: "Unrecognised redirect_uri",
    Msg.SPOTIFY_BAD_CODE: "The Spotify authorization code is invalid or expired",
    Msg.SPOTIFY_NO_REFRESH_TOKEN: "Spotify did not return a refresh token",
    Msg.SPOTIFY_NOT_CONNECTED: "No Spotify account is connected",
    Msg.SPOTIFY_RECONNECT: "The Spotify connection needs to be set up again",
    Msg.SPOTIFY_UNAVAILABLE: "Spotify is not responding right now",
    Msg.SPOTIFY_LISTENING_FETCH_FAILED: "Could not fetch listening data from Spotify",
    Msg.GENERATION_RATE_LIMITED: (
        "Too many requests: you can generate at most 5 playlists per minute"
    ),
    Msg.GENERATION_NEEDS_SPOTIFY: "Connect your Spotify account to generate playlists",
    Msg.GENERATION_NO_LISTENING_DATA: "No listening data yet: sync your Spotify data first",
    Msg.GENERATION_FAILED: "Could not generate the playlist, want to try again?",
    Msg.GENERATION_NOT_FOUND: "Generation not found",
    Msg.GENERATION_IDEMPOTENCY_GONE: (
        "The generation behind this Idempotency-Key no longer exists (it was deleted); "
        "use a different Idempotency-Key for a new request"
    ),
    Msg.GENERATION_IDEMPOTENCY_CONFLICT: (
        "This Idempotency-Key is already bound to another generation; "
        "use a different key for a new request"
    ),
    Msg.PLAYLIST_NOT_FOUND: "Playlist not found",
    Msg.TRACK_NOT_FOUND: "Track not found",
    Msg.EXPORT_NO_MATCHES: (
        "None of the tracks in this playlist were found in the Spotify catalogue"
    ),
    Msg.EXPORT_FORBIDDEN: (
        "Spotify does not allow this; the app's API access may be restricted"
    ),
    Msg.ACCOUNT_DELETE_PARTIAL: "Application data was deleted but the auth record was not",
    Msg.SPOTIFY_PLAYLIST_DESCRIPTION: 'Generated from your request: "{prompt}".',
    Msg.SPOTIFY_PLAYLIST_FALLBACK: "Generated by Undertone.",
}

CATALOG: dict[Locale, dict[Msg, str]] = {"tr": _TR, "en": _EN}


def translate(locale: Locale, msg: Msg, **params: object) -> str:
    """Anahtarı verilen dilde metne çevirir.

    Eksik anahtar Türkçe'ye düşüyor, `KeyError` fırlatmıyor: bir çeviri boşluğu
    yüzünden isteği 500'e çevirmek, kullanıcıya yanlış dilde bir cümle
    göstermekten kötü. Boşluğun kendisi `tests/test_i18n.py` ile kapalı.
    """
    template = CATALOG[locale].get(msg) or _TR[msg]
    return template.format(**params) if params else template


def parse_accept_language(header: str | None) -> Locale:
    """`Accept-Language` başlığından desteklenen bir dil seçer.

    Tam RFC 9110 ayrıştırması değil, ihtiyacımız olan kadarı: virgülle ayrılmış
    etiketler, `q` ağırlığına göre sıralı, birincil alt etiket üzerinden eşleşme
    (`en-US` → `en`). `q=0` açıkça reddetme demek, atlanıyor.

    Mobil istemci tek bir değer gönderiyor ("tr" ya da "en"); tarayıcı ise tam
    liste gönderiyor ve web modunda uygulama da bir tarayıcıda çalışıyor, yani
    liste hâli gerçek bir girdi.
    """
    if not header:
        return DEFAULT_LOCALE

    ranked: list[tuple[float, int, str]] = []
    for index, part in enumerate(header.split(",")):
        tag, _, params = (piece.strip() for piece in part.partition(";"))
        if not tag:
            continue
        quality = 1.0
        if params.startswith("q="):
            try:
                quality = float(params[2:])
            except ValueError:
                # Bozuk q: etiketi atmak yerine ağırlıksız kabul et. İstemcinin
                # biçim hatası, dil tercihini görmezden gelmeyi haklı kılmıyor.
                quality = 1.0
        if quality <= 0:
            continue
        # `index`: eşit ağırlıkta başlıktaki sıra korunmalı ve `sorted` kararlı
        # olsa da negatif ağırlıkla sıralarken sıranın kendisi de anahtara girmeli.
        ranked.append((-quality, index, tag.lower()))

    for _, _, tag in sorted(ranked):
        if tag == "*":
            return DEFAULT_LOCALE
        primary = tag.split("-")[0]
        if primary in SUPPORTED:
            # `primary`nin `Locale` olduğunu kontrol ettik; cast yerine döngüde
            # doğrudan dönmek tip daraltmasını da veriyor.
            return "tr" if primary == "tr" else "en"

    return DEFAULT_LOCALE

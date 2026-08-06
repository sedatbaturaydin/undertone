"""Playlist export request/response modelleri.

`skipped` listesi kalıcı değil: sebepler geçici ve yeniden türetilebilir, kolona
yazılsaydı geçersiz kılma sorunu doğardı (spec §4).
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class PlaylistExportRequest(BaseModel):
    """`public` **gizlilik garantisi değil.**

    Spotify Web API'sinde bu alan erişim denetimini değil yalnızca "kullanıcının
    profilinde yayınlansın mı" tercihini temsil ediyor ve canlı denemede `false`
    gönderildiği halde playlist herkese açık oluştu (create yanıtı `false` dedi, geri
    okumada `true` çıktı; sonradan `PUT` ile düzeltmek de işe yaramadı). Bağlantıyı
    bilen herkes playlist'i açabiliyor ve bunu API'den değiştirmenin yolu yok —
    kullanıcı Spotify uygulamasından "Gizli yap" demeli.

    Alan yine de gönderiliyor: belgelenmiş niyet bu ve Spotify davranışı düzelirse
    doğru tarafta kalıyoruz. Mobil, export sonrası kullanıcıyı bu konuda uyarıyor.
    """

    public: bool = False


class ExportedTrack(BaseModel):
    position: int
    track_name: str
    artist_name: str
    provider_track_id: str


class SkippedTrack(BaseModel):
    position: int
    track_name: str
    artist_name: str
    # "no_match" | "low_confidence" | "deadline" | "provider_error"
    reason: str
    # Ulaşılan en iyi puan; `low_confidence` dışında genelde boş.
    best_score: float | None = None


class PlaylistExportResult(BaseModel):
    provider_playlist_id: str
    provider_playlist_url: str
    # Yeni mi açıldı, mevcut mu güncellendi. Mobil mesajı buna göre yazıyor.
    created: bool
    exported: list[ExportedTrack] = Field(default_factory=list)
    skipped: list[SkippedTrack] = Field(default_factory=list)
